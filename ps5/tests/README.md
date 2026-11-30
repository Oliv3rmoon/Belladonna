# PS5 driver reliability regressions

Run from any directory on macOS or Linux with Python 3 and a C compiler (GCC or Clang;
`CC=gcc` where Clang's sanitizer runtimes are not installed):

```sh
bash ps5/tests/run-tests.sh
```

`CC` selects a compiler. The VideoOut harness also requires compiler support for
AddressSanitizer and UndefinedBehaviorSanitizer. No console or GPU is required.

These checks compile the current production function bodies with deterministic
platform adapters. They exercise CPU bookkeeping and error handling; they do not
simulate GPU execution, prove cache coherence, or establish game compatibility.
The separate clock smoke test compiles Mesa's real monotonic condition-variable
implementation and its C11 support, and verifies a real timed wait.

| Check | Coverage |
| --- | --- |
| `check-sync.py` | A submission completing during a marker poll, 32-bit sequence rollover, stale markers, pending-signal deadlines, host signals, and secondary command-buffer failures |
| `test_submit_kick.py` | Worker startup success, mutex/condition/thread allocation failures, detach failure, synchronous suspend-point failure, and rejected submissions; each scenario submits twice |
| `test_videoout.py` | Failed GPU waits never reach scanout; flip/status/vblank errors propagate after three attempts, and transient refusals of each recover; present IDs wait for displayed flips, retain history across image reuse, and obey one finite deadline; all 15 registered buffers can queue safely |
| `test_videoout_creation.py` | Old-swapchain retirement on every replacement attempt, including early validation, native registration, allocation and image failures; queued/held ownership remains valid through destruction |
| `test_queue_loss.py` | Sticky device loss, real concurrent loss notification, wait-any/mixed stall detection, progress resets, host-only/short-timeout controls, and the `RADV_PS5_STALL_TIMEOUT_MS` parser, clamps and longer/shorter thresholds |
| `test_submission.py` | 27 cases: actual Mesa dynarray allocation failures, all stream statuses, tessellation failures, multipart copying, overflow limits, and loss arriving during submission |
| `test_cs_dump.py` | Bounded dump output, split/trace metadata, all dump modes, and invalid-storage guards |
| `test_gpu_clock.py` | A timed-out GPU timestamp retains its packet/result storage; late results are drained before a fresh sample; transient native refusals are resubmitted and persistent ones latch loss; normal, host-model, and initialization controls |
| `test_graphics_upload.py` | Upload offset/alignment overflow, geometry output sizes above 4 GiB, direct draw count/index sizing, and valid-size/OOM controls |
| `test_gs_setup.py` | Production GPU geometry setup arithmetic with real ABI headers, including 64-bit amplified-size wrap, bounded heap exhaustion, and valid draw/count-mask controls |
| `test_query_bounds.py` | Full query-pool creation/destruction with size overflow, availability-tail overflow, poisoned metadata, initialization/allocation/map failures, and bounded acceleration-structure copy recording |
| `test_shader_debug_alloc.py` | Transactional shader-debug decoding: four legacy and two RTLD-adapter allocation failures, three cached debug-tail allocation failures, partial-resource cleanup, truncated debug tails, and cache extent/key/section validation with valid legacy/RTLD controls |
| `test_pipeline_cache_records.py` | Malformed record extents rejected before allocation, valid pipeline cache reads and shader reference cleanup |
| `test_allocator.py`, also with `--host` | Allocation rounding/narrowing, capture/replay alignment, sparse bounds, primary-map preservation, randomized bitmap/reference checks, concurrent ownership, and search-work measurement |
| `test-timeout-clock.c` | A real monotonic deadline blocks for its expected interval instead of immediately expiring against wall-clock time |

For negative controls, `check-sync.py --source-root PATH` selects an older source
tree, `test_videoout.py --source PATH` selects an older VideoOut source file, and
`test_submit_kick.py --source PATH` selects an older platform source file.
The harnesses use only the functions under test from that input. Their adapters
and expected behavior remain fixed.

For the November 7, 2026 fixes, the pre-fix driver is commit
`0c94e5a22c71e64f8e6d688b443f6b6d9d60222e`. The completion-race, pending-wait,
secondary-error, and VideoOut failure tests reproduce failures there. Normal
presentation and retirement controls pass both before and after the changes.

The subsequent work uses the commit
"Prepare Belladonna 1.0 with robust submission and device-loss diagnostics"
as its baseline. Each new harness accepts an alternate source or source root;
see its `--help` for the negative-control command. Both GCC and Clang are useful host checks:
Clang's undefined-behavior sanitizer also exposed null-pointer arithmetic in the
shared empty-dynarray iterator, now guarded before evaluating its end pointer.

Console acceptance still requires a matching driver/application build. Exercise
repeated save loads, shader compilation, transfers/readbacks, swapchain recreation,
and application shutdown. Retest the reported games with matched versions and
settings, retain matching symbols, and compare logs and frame-time samples. Host
regressions alone cannot establish that a reported console crash or FPS drop is
fixed.

For complete public Vulkan shader/compiler and lifecycle coverage on a native
Linux PS5 host-model ICD, see [host_vulkan/README.md](host_vulkan/README.md).
This optional integration suite is separate from the adapter-based runner and
requires the full driver build and SPIR-V tools. It still executes no GPU work.
