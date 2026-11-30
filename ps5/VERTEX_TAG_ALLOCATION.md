# Closed-pipeline barycentric tag allocation

This change extends the safe-failure behavior described in [GRAPHICS_AUDIT.md](GRAPHICS_AUDIT.md) and is part of Belladonna 1.0. It does not establish PS5 rendering/CTS results.

## Supported case

A final graphics pipeline compiled without imported pipeline libraries or fast linking may place its two barycentric vertex-order tags in locations unused by **both** its final VS/TES producer and fragment shader. For example, application I/O at location 31 previously failed fixed-interface validation; it can now compile when two complete locations elsewhere are free.

`radv_graphics_can_relocate_vertex_tags` authorizes only that closed compilation context. `radv_generate_graphics_pipeline_state` places this permission in `radv_graphics_state_key.ps5_relocate_vertex_tags`; the compiler additionally requires both selected stage NIRs. An ordinary fragment shader never selects a producer tag stage, including when all 32 application locations are used.

The allocator reserves the union of complete application variable spans. It strips only the outer per-vertex array dimension, counts inner arrays/matrices/64-bit spans with Mesa's existing type helper, and reserves an entire location even when the application uses only a scalar/component. It prefers 30/31 when both are free; otherwise it chooses the first two available locations in ascending order. Allocation does not mutate NIR, and a failure leaves the allocation output unchanged. The compiler reports `VK_ERROR_UNKNOWN` with a driver-limitation diagnostic before inserting tag variables when fewer than two whole locations are available.

The selected pair is explicitly passed through producer export, fragment vertex-order correction, and fragment barycentric-coordinate lowering. Application variables keep their identity and locations during tag insertion. Subsequent paired `nir_opt_varyings` may legally compact the linked interface, just as before.

## Fixed interface and binary boundaries

- Pipeline libraries and all pipelines importing libraries keep locations 30/31, including LTO imports in this initial implementation. Fast-linked binaries are not rewritten.
- All shader object paths, including linked shader object groups and GS rasterization-copy variants, use `radv_shader_object_gfx_state`, which zeroes the full graphics key and leaves relocation disabled.
- A producer or fragment shader compiled alone uses the existing fixed interface even if relocation permission were supplied without its peer. Existing overlap and missing-final-position failures remain in force.
- The permission is part of the entire graphics-state key hashed by `radv_graphics_pipeline_hash`. The pipeline-binary key path calls the same state generator and hash. No allocation metadata is added to independently reusable shader binaries.
- Existing imported binaries remain bound to the driver's build/cache identity. A new committed build identifier is required; do not reuse the build-ID override of a driver built without this change for this changed compiler.

There is no component packing, no native GS/mesh barycentric support expansion, no reduction of advertised varying limits, and no full-interface spilling. A shader with no two free whole locations still fails safely, even when compatible spare components might theoretically be packable. The flat and explicit-per-vertex tag modes cannot simply be mixed into arbitrary free components of an application slot.

## Validation

`ps5/tests/test_vertex_tags.py` generates a native harness from the production vertex-order lowering unit, production barycentric-coordinate lowering unit, allocation/selection policy helpers, and production `radv_nir_lower_io`. It links against real Mesa NIR/compiler/util libraries built with `b_ndebug=false`; its include paths also require generated `amdgfxregs.h` from the AMD/PS5 build. The barycentric pass uses a small adapter for the two graphics-state fields it reads; this is not an ABI-layout test of the complete driver structure.

Cases cover fixed-policy rejection versus relocated acceptance of the same location-31 pair; asymmetric producer/consumer occupancy; scalar components; nested per-vertex arrays; matrices; double vectors; one/no free locations; allocation failure preserving its output; both VS and TES producers; unchanged application variables; live per-vertex and barycentric-coordinate loads; whole-interface ordinary FS controls; fixed independent-stage selection; required final-position failures; and the production IO-lowering sequence with varying optimization both enabled and disabled. Debug NIR validation runs on both stages after insertion and after lowering/linking. The expanded harness passed on Linux Clang 18 with assertions-enabled native NIR/compiler/util archives and ASan/UBSan on the harness; the core archives were not sanitizer-instrumented.

`ps5/tests/test_graphics_compile_errors.py` executes the five production caller call/guard/cleanup regions with compile failure injection, plus split-GS temporary cleanup. It verifies propagation, no shader creation/cache insertion on failure, and owned-temporary release. These are extracted regions, not complete Vulkan entry-point integration.

The five caller-region tests passed locally with ASan/UBSan. Execution receipts are kept outside this repository; the native fixture hash is `2801c915c1c0b74b3d0035bbee0f395e548bfdca062d11ff5f531f933b77f5be`. Native NIR execution, full PS5 cross-compilation, and console rendering are separate validation levels; no console rendering or FPS claim follows from host tests.


### Complete public Vulkan integration

The optional [host Vulkan suite](tests/host_vulkan/README.md) also exercises the
complete native Linux PS5 host-model ICD, including SPIR-V ingestion, pipeline
compilation, application-cache reuse/reload and three instance/device lifecycles.
It uses no extracted compiler helpers. The commit
"Allocate free vertex tag locations for closed graphics pipelines"
plus the host portability patch completed 36 pipeline calls: ordinary full scalar-location
interfaces and valid per-vertex interfaces at locations 30/31 succeeded;
exhausted barycentric interfaces failed cleanly and subsequent valid creations
succeeded. A baseline built from the commit
"Stop PS5 command emission after allocation failure"
with the same portability patch rejected the location-30/31 case. The same finalized C harness and six validated SPIR-V
modules were used for both runs, with disk shader caching disabled.

This adds public API and compiler integration evidence for monolithic VS/FS
pipelines. TES and independent/library behavior retain the narrower evidence
above. No GPU packets were submitted, so rendering and console behavior remain
unverified. The host model's portability helpers preserve the PS5 cache-flush
body and x86 PAUSE instruction; the CPU-only host uses a CPU fence and a portable
spin hint instead of requiring x86 CLFLUSHOPT support.
