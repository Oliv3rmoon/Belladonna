# Graphics correctness audit — next candidate, 2026-11-07

This audit describes source and host-test evidence. It does not establish console rendering correctness, a CTS pass, or an FPS improvement. This work is part of Belladonna 1.0.

## Fixed and reproduced: geometry output sizes and upload offsets

`radv_cmd_buffer.c` now keeps upload alignment/addition in 64 bits until the result is known to fit the 32-bit upload offset. Previously a nearly full upload BO could wrap `offset + size` or alignment and reuse live storage without resizing.

The geometry-as-compute upload helper now accepts a 64-bit byte count and rejects requests that cannot be rounded and represented by the upload allocator. Previously the 64-bit direct-draw vertex output calculation was narrowed to `unsigned` at the call: a 4 GiB output request became a four-byte sentinel allocation. Direct geometry draw sizing also checks vertex decomposition, primitive counts, output strides, and generated index counts before calling libpoly's 32-bit sizing helpers. Count/index buffer products remain wide until checked.

`cl/radv_gs_compute.cl` checks the primitive amplification bound with division before computing output byte counts. Merely using 64-bit products was insufficient: 2^30 point vertices, 2^31 instances, and eight generated indices per primitive wrapped the vertex, count and index allocations to zero. The original setup then scheduled nonzero dispatches into these zero-sized outputs. The corrected setup follows its existing overflow behavior: no work is dispatched and output pointers refer to the read-only sink.

Tests:

- `python3 ps5/tests/test_graphics_upload.py` compiles the production allocation/validation helpers and real Mesa math/primitive helpers, with ASan and UBSan. It covers normal uploads, zero-size sentinel uploads, 4 GiB and rounding overflow, implicit and explicit alignment overflow, allocator failure, and valid/oversized direct geometry draws.
- `python3 ps5/tests/test_gs_setup.py` compiles the production OpenCL setup function as C with the actual poly and ABI headers and a bounded mock heap. It covers the 64-bit wrap reproducer, a normal draw, heap exhaustion and indirect-count masking.
- Both tests passed on macOS and Linux/Clang 18. Each reproducer fails against the source before this work (the commit "Prepare Belladonna 1.0 with robust submission and device-loss diagnostics"). The tests simulate allocation and execute CPU arithmetic; they do not execute shaders on the console.

## Prevented: fragment barycentric tags colliding with application varyings

The emulation in `nir/radv_nir_lower_fs_vertex_order.c` still uses user varying locations 30 and 31 for its tags. Those locations are legal application IO. Previously an application variable at location 30 could suppress creation of both tags, be interpreted as a driver tag, or lead to a missing-variable assertion. This candidate prevents that corruption by reporting a precise stage/location diagnostic and returning `VK_ERROR_UNKNOWN` for the driver implementation limitation before rewriting either interface. It does not label valid SPIR-V invalid and does not implement full support for these overlapping interfaces.

`radv_nir_vertex_tags_overlap` uses Mesa's actual GLSL type slot counting, including arrays, matrices and 64-bit types. It removes the outer per-vertex IO array before counting locations, so the three vertices of a fragment input are not mistaken for three application locations. Both the selected producer output and fragment input interface are checked. The stage-selection policy is explicit: ordinary non-barycentric fragment shaders in complete pipelines do not request tags; independent producers reserve the tag interface when the device's barycentric feature is enabled because their future fragment peer is unknown. An independent producer with overlapping output locations therefore fails even if it might later be paired with an ordinary fragment shader. Resolving that limitation needs coordinated interface allocation.

Barycentric lowering now receives an explicit emulation-selection boolean; it no longer infers driver-tag presence merely from an application variable occupying location 30. A required producer's tag-export pass must also succeed. If no usable final position write is available, compilation returns the same explicit driver error instead of leaving the fragment shader expecting missing tags.

`radv_graphics_shaders_compile` now returns a `VkResult`. Its pipeline caller skips shader creation and pipeline-cache insertion on failure and frees intermediate binaries. All four shader-object call paths propagate the error and clean stage NIR. The pipeline's existing state finish/destructor releases imported NIR and retained serialized copies. The collision/export checks run before assembly/debug-string allocation. Any additional NIR owned by the geometry-as-compute split is freed explicitly on failure.

Validation and limits:

- `test_vertex_tags.py` generates a standalone test from the production NIR helpers, production stage-selection policy, production interface validator and `test_vertex_tags.c`. It links with a configured native Mesa NIR/compiler/util build. It uses real NIR shaders and GLSL type layout, including locations 30/31, scalar component placement, arrays spanning the boundary, nested per-vertex arrays, matrices, double vectors, VS/TES/FS interfaces, feature selection, an ordinary 32-location FS, and tag-export success/failure.
- The real-NIR harness passed on native Linux/Clang 18. Its new test code runs under ASan/UBSan; the prebuilt Mesa core archives are not sanitizer-instrumented. This tests helper/policy behavior, not end-to-end Vulkan pipeline-library or shader-object creation.
- `python3 ps5/tests/test_graphics_compile_errors.py` executes the production call/guard/cleanup regions for the five compile callers with a failing compiler adapter, and the split-GS error cleanup. It observes that failure is propagated, shader creation/cache insertion is skipped, and owned temporaries are freed. It passed with ASan/UBSan on macOS and Linux/Clang 18. It does not execute the complete Vulkan entrypoints or actual disk-cache operations.
- Source ownership review supplements those tests: imported stage NIR is freed by `radv_graphics_pipeline_state_finish`; shader-object variants are owned by their outer destructor; moved split-GS NIR is distinct from the rasterization-copy NIR. A full PS5 cross-build and console rendering checks are separate validation steps.
- `radv_device_get_cache_uuid` hashes `RADV_BUILD_ID_OVERRIDE` when configured, otherwise the executable build identifier. The same identity also contributes to shader binary compatibility. A candidate built from uncommitted edits must use a new override; an unchanged commit-only override would permit older compiled shader entries to survive.

Full varying support remains unfinished. Choosing unused locations works only when matching interfaces are available. Independently compiled libraries/shader objects need matching allocation metadata or a recompile path, while a fully occupied interface needs an actual packing/spill strategy. Swapping tag constants into unrelated builtins is not sufficient: RADV's generic masks, export selection, FS input controls, unlinked IO mapping and common AMD location mapping must agree. The driver continues to expose its existing features and limits; an explicit failure for overlapping tag interfaces is prevention, not conformance for those interfaces.

## Other remaining graphics boundaries

The current vertex-order tag exporter supports VS and TES. The compilation path explicitly excludes native GS and mesh producer stages; a clean collision error does not close that capability gap. The geometry-as-compute rasterization copy needs separate coverage because it is represented as a vertex shader. Any extension-wide correctness claim needs native GS, emulated GS, mesh, pipeline library and shader-object tests.

For performance claims, capture comparable console scenes and report median/p95 CPU frame time, GPU time and presentation cadence with the same title, resolution and settings. Arithmetic guards remove unsafe execution; no measured FPS gain is attributed to them.
