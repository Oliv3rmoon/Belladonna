# Recovery today and proposed environment-aware adaptation

Status: Belladonna 1.0 ships fixed recovery paths: it cleans up after a failure,
falls back in the three cases listed below, and returns a Vulkan error. An
error from a creation or recording call leaves the device usable; a failed
submission is device loss (see "Retry"). Each path is chosen from the result of
the operation that just failed. Nothing is chosen from a device model, a memory-budget prediction
or an earlier failure, and nothing is remembered after the process exits.
Belladonna 1.0 does not implement the adaptation described from "Proposal:
available inputs" onwards: no automatic profile selection, persistent recovery history,
remote diagnostics, or self-modifying driver code. That part is a proposal.

Host tests cover the paths below (`bash ps5/tests/run-tests.sh`); none of them
has been exercised on a console.

## What the driver does today

### Clean up

- **Command recording runs out of memory.** When a PS5 command buffer cannot
  grow, it keeps its existing buffer, marks the recording failed and discards
  every later packet write. `vkEndCommandBuffer` returns the original error.
  If the application submits the command buffer anyway, none of its commands
  run and the failed submission marks the device lost. Resetting the command
  buffer instead clears the failure.
  See [CS_RECORDING_FAILURE.md](CS_RECORDING_FAILURE.md); `test_cs_failure.py`,
  `test_cs_consumers.py`.
- **Shader and pipeline creation runs out of memory.** A failed allocation of
  shader code, a shader object, a linked shader-object group or shader debug data
  releases what was already built and returns an out-of-memory error with a null
  handle; nothing incomplete enters the shader cache. `test_graphics_compile_errors.py`,
  `test_shader_debug_alloc.py`, and the optional `host_vulkan` suite.
- **Submission staging runs out of memory.** Every staging allocation is checked
  before command-ring space is claimed, so a failure submits none of the work.
  The application does not see an out-of-memory error: RADV reports every
  failed submission as `VK_ERROR_DEVICE_LOST` and marks the device lost.
  `test_submission.py` covers the winsys result, not the error code the
  application receives.
- **The GPU stops making progress.** A wait on GPU work that sees no progress
  for ten seconds marks the device lost for every queue user, prints the stall
  report once, keeps the memory of incomplete submissions and rejects new work with
  `VK_ERROR_DEVICE_LOST`. The driver does not reset the GPU or restart the
  device. `RADV_PS5_STALL_TIMEOUT_MS` (a decimal number of milliseconds, read
  once per process, clamped to 2000-120000) replaces the ten seconds; anything
  else keeps them, and a changed value is printed as
  `radv/ps5: GPU stall timeout N ms`. `test_queue_loss.py`.

### Retry

- **VideoOut refuses a call.** Reading which flip is on screen, an infinite wait
  for the next vblank and submitting a flip are each made up to three times
  before the swapchain's surface is lost. A refused flip waits one vblank, with
  the output lock released, before it is submitted again; its buffer stays
  pending meanwhile. Every failure is printed, with its result, as
  `wsi/videoout: <call> failed: 0x... (attempt N of 3, retrying|surface lost)`,
  the first 32 in a process. `test_videoout.py`.
- **The GPU clock packet is refused.** A timestamp read submits the same
  bottom-of-pipe packet up to three times, printing
  `radv/ps5: GPU clock submission failed`, before it marks the device lost.
  Resubmitting is safe even when AGC consumed the refused packet: both write the
  timestamp to the same slot. `test_gpu_clock.py`.

### Fall back

- **Dedicated command memory is unavailable.** A submission larger than 8 MiB
  normally gets its own allocation. If that allocation fails and the submission
  fits the 16 MiB submission ring, it uses the ring and first waits for the
  earlier submissions that occupy that range. A submission larger than 16 MiB
  still fails, and that failure is device loss. This fallback writes no log line.
  See [RING_ALLOCATION_FALLBACK.md](RING_ALLOCATION_FALLBACK.md); `test_ring_claim.py`.
- **The submission worker thread cannot start.** If its mutex, condition variable
  or thread cannot be created, each submission calls `sceAgcSuspendPoint` on the
  submitting thread instead, for the rest of the process. A failure of that call
  is printed as `radv/ps5: synchronous sceAgcSuspendPoint failed`. `test_submit_kick.py`.
- **A cached shader binary is malformed.** A shader entry with the wrong key
  size, a truncated extent, an inconsistent section layout or an unterminated
  string is rejected before it is used. It is treated as a cache miss, so the
  shader is compiled again. Pipeline records also check their key size and
  declared ranges before allocation and shader lookup.
  `test_shader_debug_alloc.py`, `test_pipeline_cache_records.py`.

A related compile-time choice is not a recovery path: a final graphics pipeline
without imported libraries may move its barycentric vertex-order tags away from
locations 30/31 when the application uses them
(see [VERTEX_TAG_ALLOCATION.md](VERTEX_TAG_ALLOCATION.md)).

### Retry

The driver itself does not retry a failed operation. What the application can
do depends on where the failure is reported:

- **Creation and recording calls** (pipeline and shader-object creation,
  `vkEndCommandBuffer`) return `VK_ERROR_OUT_OF_HOST_MEMORY`,
  `VK_ERROR_OUT_OF_DEVICE_MEMORY` or `VK_ERROR_UNKNOWN`. The device stays
  usable, and retrying, lowering settings or restarting is the application's
  decision.
- **A failed submission cannot be retried.** `radv_queue_submit` replaces every
  error from the winsys submit with `VK_ERROR_DEVICE_LOST` and marks the device
  lost. That covers staging out of memory, a submission that is too large, no
  ring or dedicated command memory, and a command buffer whose recording
  failed. This is RADV's policy on every platform, not a PS5 change. After
  device loss the application has to create a new device.

No host test covers the error code an application receives from a failed
submission.

## Proposal: available inputs

The PS5 winsys exposes its direct-memory pool, available bytes and driver-owned
allocation counts. It can read a GPU timestamp and report submission time spent
copying, flushing, calling AGC and handling its suspend point. Queue markers and
bounded stall diagnostics provide progress and failure evidence. VideoOut can
report which flip argument was displayed; present-ID tracking connects that
observation to an application's presentation request.

These inputs are not a complete hardware inventory. GPU performance counters and
register reads are unavailable in this implementation, and its GPU virtual-memory
fault query returns false. Several GPU topology values are provisional constants
in `radv_ps5_fill_info`. Do not label them measured per-device capabilities or
infer support for a different console model from them. Reliable firmware/model
identification requires a separately verified platform interface.

## Proposed application/driver contract

1. Build a versioned profile from verified capabilities, application/build identity,
   driver identity, display configuration and memory budget. Preserve unknown
   fields explicitly. Do not collect console serial numbers or account identifiers.
2. Match narrow, tested compatibility rules to that profile. Every rule needs an
   affected range, evidence, owner, safe default and removal condition. Keep
   immutable shader/hardware capability decisions fixed for a device lifetime.
3. Apply only operations with defined ownership and synchronization. An application
   can evict its disposable caches or choose its lower-memory renderer path; the
   driver cannot silently discard live application-owned resources. Changes that
   affect compiled pipelines need matching cache keys and an appropriate restart.
4. Record failures locally with bounded storage. A restart may choose a validated
   fallback after a known failure; avoid an endless restart/retry loop. A device-loss
   flag never means the GPU has stopped accessing its memory.
5. Compare consistent workloads for frame-time distribution, stalls, allocation
   failures and visual correctness. Select among validated configurations only;
   arbitrary online shader/PM4 mutation is outside this design.
6. Let users export a bounded diagnostic report. Any remote upload is opt-in and
   excludes game content, credentials and unbounded memory dumps. New fixes go
   through reproduction, regression tests, target build, console validation and
   authenticated versioned distribution with matching source.

## Acceptance before enabling an adaptive rule

Use an identical application revision, content/save, scene, resolution, settings
and warm/cold shader-cache condition. Record the exact driver/source hash and
the actual console environment when available. Alternate baseline and candidate
runs, preserve raw frame times, and report median, p95/p99, long-frame counts,
crashes and visual differences. A rule needs a repeatable improvement without
new rendering or stability regressions and a tested fallback path.

Host tests establish arithmetic, ownership and synchronization behavior. They do
not demonstrate FPS gains, image quality or GPU recovery. A general recursive
self-improvement claim would require capabilities beyond this architecture.
