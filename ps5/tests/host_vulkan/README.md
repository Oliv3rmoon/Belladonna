# Public Vulkan host compiler integration

This optional Linux test runs the complete Belladonna host-model ICD through
public Vulkan entrypoints. It is separate from the small adapter-based tests.
It creates no command buffers and submits no GPU work. The PS5 host model does
not execute command packets, so this cannot verify rendering, FPS, GPU cache
coherence or console recovery.

## Prerequisites and execution

Build the native shared RADV ICD with `-Dvulkan-drivers=amd -Dradv-winsys=ps5`
and `-Ddefault_library=shared`. Keep assertions enabled (`-Db_ndebug=false`).
The usual Mesa build dependencies and native mesa-clc generator are required.
Use the build's `src/amd/vulkan/radeon_devenv_icd.<architecture>.json` manifest.
Do not point this harness at an installed hardware driver or a PS5 archive.

With the native compiler and mesa-clc on PATH, a complete configuration from the
repository root is:

```sh
CC=clang-18 CXX=clang++-18 meson setup build-host \
  --buildtype=debugoptimized -Ddefault_library=shared -Db_ndebug=false \
  -Dvulkan-drivers=amd -Dgallium-drivers= -Dplatforms= -Dradv-winsys=ps5 \
  -Dllvm=disabled -Damd-use-llvm=false -Dvideo-codecs= \
  -Dglx=disabled -Degl=disabled -Dgbm=disabled -Dopengl=false \
  -Dgles1=disabled -Dgles2=disabled -Dvalgrind=disabled -Dlibunwind=disabled \
  -Dzstd=disabled -Dzlib=enabled -Dexpat=disabled -Dxmlconfig=disabled \
  -Dshader-cache=enabled -Dbuild-tests=false -Dvulkan-layers= -Dtools= \
  -Dmesa-clc=system -Dradv-build-id=host-compiler-test
ninja -C build-host src/amd/vulkan/libvulkan_radeon.so
```

The runner requires Python 3, clang-18, Vulkan development headers/loader,
glslangValidator and spirv-val on PATH. From this directory:

```sh
python3 generate_shaders.py
python3 run_host.py --icd /absolute/build/src/amd/vulkan/radeon_devenv_icd.aarch64.json --label candidate
```

Each label must be new: the runner refuses to overwrite a previous receipt.
It selects only the supplied ICD, disables the Mesa disk shader cache and uses
an isolated cache directory. Tool invocations have a 120-second timeout; use
`--timeout SECONDS` to change it. Logs, command arguments and input hashes are
saved under `results-LABEL/`. No packages or drivers are installed by the test.

## Assertions

The generated SPIR-V is validated before execution. Runtime driver identity,
feature support and advertised interface limits are recorded and checked.
Three instance/device lifecycles each create the following pipelines with a new
cache, warm cache and serialized/reloaded cache:

- `ordinary32`: all 32 scalar varying locations are occupied, with no internal
  vertex-order tags needed. Creation succeeds.
- `relocate3031`: per-vertex barycentric inputs use locations 30 and 31. A closed
  pipeline selects other free locations and succeeds.
- `full_barycentric`: all 32 scalar varying locations are occupied and tags are
  needed. Creation returns `VK_ERROR_UNKNOWN` and a null handle cleanly.
- A valid ordinary pipeline succeeds again after each expected failure.

Every successful pipeline, module, cache, layout, render pass, device and
instance is destroyed. This is 36 pipeline calls in a complete run. Fresh
application-cache creation is checked for absence of a cache-hit indication;
warm/reloaded feedback is logged. Component budgets include builtins, so the
full-interface cases use scalar arrays rather than 32 vec4 outputs plus
Position. See https://docs.vulkan.org/spec/latest/chapters/interfaces.html.

## Baseline control

Build the commit "Stop PS5 command emission after allocation failure"
with the same host portability patch. The normal test must fail at `relocate3031`: that driver
rejects the reserved-location collision. To run its complete expected matrix:

```sh
python3 run_host.py --icd /absolute/baseline/build/src/amd/vulkan/radeon_devenv_icd.aarch64.json --label baseline --expect-fixed-abi
```

The candidate and baseline are expected to reject an exhausted barycentric
interface. This test establishes compiler acceptance and error/lifecycle
behavior; it does not establish that the resulting shader renders correctly.

## Recorded validation

The November 7, 2026 evidence used the commit
"Allocate free vertex tag locations for closed graphics pipelines"
plus the host portability patch as the candidate, and the baseline above with
the identical patch. Both complete expected
matrices passed; baseline against candidate expectations failed at the relocated
interface. Assertions were enabled in both complete ICD builds. The candidate
ICD SHA-256 was 256eba3362d66ecbdc805e96e0a034bf4d5485c5032fd401b30fafcff5534ac1.
Evidence receipts and raw logs are kept outside this source tree.


## Callback allocation failures

Add `--allocation-failures` to test failure at each of the three pipeline-object
allocation positions in a batch, with and without early return on failure.
The test enables the required pipelineCreationCacheControl feature, verifies
OUT_OF_HOST_MEMORY and each output handle, destroys successful pipelines with
the same callbacks, and checks exact callback allocation/free balance. A final
successful batch and the original 36-call lifecycle suite check recovery.
Both the baseline and candidate pass this matrix; it is regression coverage,
not evidence of a newly fixed defect. The test explicitly checks the current
one-callback-allocation-per-pipeline boundary. Internal malloc/calloc and device
memory allocations are outside this callback coverage.

## Internal shader allocation failures and recovery

`shader_oom_api.c` exercises the full driver through public graphics/compute
pipeline and shader-object APIs. `fail_shader_calloc.c` is a Linux/glibc-only,
process-local fault injector for this single-threaded harness. It does not add
fault-injection code to the production driver. It fails only a selected call
site in `libvulkan_radeon.so`, and each case asserts that injection actually
occurred. Never install the preload globally or use it on a console.

Disassemble `radv_shader_create_uncached` in the exact native ICD and identify
the return address immediately after the shader object or visible shader-code
`calloc` call. Supply that hex PC together with the library's full SHA-256; the
runner rejects an ICD whose hash differs. Addresses are build-specific and
must be reverified after any rebuild. For example:

```sh
python3 run_host.py --icd /absolute/build/src/amd/vulkan/radeon_devenv_icd.aarch64.json \
  --label code-oom --shader-oom-pc VERIFIED_RETURN_PC \
  --shader-oom-icd-sha256 VERIFIED_FULL_LIBRARY_SHA256
```

Repeat for both allocation sites, with and without `--uncached-shaders`. Each
run checks 29 injected failures followed by successful retries on the same
logical device: 16 graphics cases (first/second stage, eight cycles), eight
compute cases, and five shader-object cases (individual vertex, fragment and
compute shaders, plus either stage of a linked vertex/fragment pair). Failures
must return an out-of-memory result and null handles. Pipeline retries reuse
the failed call's explicit cache. The ordinary 36-call integration suite then
runs, including cache serialization/reload and three device lifecycles.

The pre-fix native ICD (SHA-256
`256eba3362d66ecbdc805e96e0a034bf4d5485c5032fd401b30fafcff5534ac1`)
reproduced a double-free abort at shader-code return PC `1dc440`. The patched
ICD (`b84da79d79c553b65e84a8d7ace723d15f2833c51460b1a513e5005076c8b769`)
passed all four runs using code PC `1dc3e4` and object PC `1dc1d0`: 116 injected
failures/recoveries plus 144 ordinary pipeline calls. Raw logs, disassembly,
source verification, target/native builds and receipts are kept outside this
source tree.
The target build and host model do not execute PS5 GPU work. These tests do not
prove hardware recovery, FPS, image quality, all possible allocation failures,
or absence of every internal memory leak. RTLD/invisible-VRAM and GS/tessellation
fallback-specific allocation failures are outside this public API matrix.

## Linked shader-object allocation cleanup

Use `--shader-object-allocation-failures` to exercise public
`vkCreateShadersEXT` allocation callbacks. The matrix covers unlinked VS/FS,
a linked VS/FS group, and that linked group together with an independent compute
shader. It fails every object-allocation position, checks returned/null handles,
destroys all returned objects with their original callbacks, and requires exact
callback allocation/free balance. Each of 40 batches has a subsequent successful
same-device retry; 28 batches deliberately fail allocation. The ordinary pipeline
integration suite then runs. Successful independent shaders must remain returned
when another shader/group fails.

On a native ICD built from the pre-fix commit
"Recover cleanly from shader allocation failures",
failing the second linked object allocation
returns two null handles but leaves one callback-owned object allocated
(`allocations=1 frees=0 live=1`). The app has no handle with which to release it.
The linked creation helper now tracks successful ownership transfers and unwinds
both unpublished objects and remaining shader/binary/NIR temporaries on failure.
The full matrix passes on the patched ICD. Callback balances prove the tested
callback-owned object cleanup; they do not account for every internal heap or
GPU allocation.

The API guarantees every output is null or a valid handle even on failure,
allowing the app to destroy any returned objects; see the
[Khronos vkCreateShadersEXT reference](https://docs.vulkan.org/refpages/latest/refpages/source/vkCreateShadersEXT.html).
The all-or-nothing linked-group behavior tested here is Belladonna's existing
implementation policy, not an extra requirement attributed to that reference.

## Captured shader-statistics allocation recovery

Use `--shader-debug-oom` together with `--shader-oom-pc` and
`--shader-oom-icd-sha256` to test the disassembly-verified statistics `calloc`
inside `radv_parse_binary_debug_info`. The harness queries and enables
`VK_KHR_pipeline_executable_properties` and its feature, then requests captured
statistics on valid graphics and compute pipelines. It checks 24 forced failures
and successful same-device/cache retries (16 graphics stage positions and eight
compute cases). Each recovered pipeline must return readable executable
statistics. The ordinary 36-call cache/lifecycle matrix runs afterward.

Repeat with `--uncached-shaders` to exercise both cache deserialization and
direct shader creation. A host ICD built from the earlier commit
"Release unpublished linked shaders after object allocation failure"
crashes with SIGSEGV after the verified allocation fails; the working fix returns an allocation error and
releases the partially created shader. The smaller adapter test additionally
checks all debug-decoder allocations, cached SPIR-V/NIR/argument copies and RTLD
resource cleanup. The RTLD adapter is not a real libelf/GPU execution test.
None of these checks establishes PS5 performance or a reported game's root cause.
