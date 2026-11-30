# Belladonna v1.0.1

A maintenance release of the PS5 Vulkan driver used by Nightshade, on top of
[1.0.0](RELEASE_1.0.0.md). It changes no shader compilation: the shader cache
identity of 1.0.0 (`9bebc54`) stays valid, so no game rebuilds its pipelines.

Nothing in this release has been run on a PS5 console. See "Validation" below.

## Changed

- **A transient VideoOut refusal no longer stops the picture for good.** 1.0.0
  marked the swapchain's surface lost after one failed flip-status read, one
  failed vblank wait or one refused flip, and listed this under "Known behavior
  to watch". Each call is now made up to three times; a refused flip (VideoOut's
  flip queue can be full) waits a vblank before it is submitted again. A failure
  that persists is still surface loss, as before.
- **Every VideoOut failure leaves a line in the log**, with the call, its result
  and the attempt: `wsi/videoout: sceVideoOutGetFlipStatus failed: 0x... (attempt
  1 of 3, retrying)`. 1.0.0 logged only a refused flip, so a failed status read or
  vblank wait froze the picture without a trace. At most 32 lines per process.
- **A refused GPU clock packet is submitted again** up to three times before the
  device is marked lost, and each refusal is logged (`radv/ps5: GPU clock
  submission failed`). 1.0.0 marked the device lost on the first refusal.
- **The stall threshold can be changed.** `RADV_PS5_STALL_TIMEOUT_MS` (2000 to
  120000) replaces the ten seconds without GPU progress after which the device is
  lost, for a game whose single submissions legitimately run longer, or for a
  test that should fail sooner. The stall report says the threshold in
  milliseconds. Unset, the driver behaves as 1.0.0.
- **The host regression suite builds with GCC.** `test_shader_debug_alloc.py`
  failed to compile under GCC's `-Werror=misleading-indentation`.

## Known behavior to watch

- Without `RADV_PS5_STALL_TIMEOUT_MS`, ten seconds without GPU progress still
  marks the device lost for the rest of the process, and one submission that
  legitimately runs longer still cannot be told apart from a hang.
- A VideoOut call that fails three times in a row still loses the surface.

## Validation

`CC=gcc bash ps5/tests/run-tests.sh` passes. Each new case fails against the
1.0.0 source (`--source` / `--source-root` negative controls) and passes on
this one. The changed files (`radv_ps5_winsys.c`, `radv_ps5_cs.c`,
`radv_ps5_sync.c`, `wsi_common_videoout.c`) compile without warnings in a
native host build of the PS5 winsys with clang 18. The tests do not execute
GPU work or VideoOut; console retests are still required.
