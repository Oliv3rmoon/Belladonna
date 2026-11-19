# Belladonna v1.0.0

Belladonna is the PS5 Vulkan driver used by Nightshade. Version 1.0.0 is
published as source on the `nightshade` branch of this repository. It is not a
standalone installable PS5 application: an application links the driver into
its own build to use these changes.

Nothing in this release has been run on a PS5 console. See "Validation" below.

## Reliability

- Correct concurrent GPU completion accounting and preserve 32-bit rollover.
- Use the right clock for synchronization and swapchain waits, avoiding busy loops.
- Propagate secondary, preamble, and postamble command-stream errors.
- Handle worker startup and tessellation setup failures explicitly.
- Share GPU-loss state across queues and waiters; detect stalled wait-any/mixed
  waits without marking ordinary host waits or short timeouts as device loss.
- Retain incomplete command memory after device loss and reject further work.
- Check staging allocation failures, large word counts, and AGC split limits
  before copying/submitting command streams.
- Stop presenting after a failed GPU wait/flip and return the chain error.
- Stop writing command packets after a command buffer fails to grow.
- Release partial work when shader, shader-object or shader debug-data
  allocation fails.
- Validate cached shader binaries and pipeline record extents before they are used.
- Check buffer, query-pool, upload and allocator sizes before narrowing them.
- Move the barycentric vertex-order tags of a closed graphics pipeline to free
  locations when the application uses locations 30/31.

[ADAPTIVE_DRIVER.md](ADAPTIVE_DRIVER.md) lists what the driver does after each
kind of failure. A failed submission is reported as device loss.

## Known behavior to watch

- Ten seconds without GPU progress marks the device lost for the rest of the
  process. A single submission that legitimately runs longer than that cannot
  be told apart from a hang.
- One failed GPU timestamp read marks the device lost, and one failed VideoOut
  flip-status read marks the swapchain's surface lost. Neither is retried.

## Diagnostics

Bounded command-buffer dumps now show chunk metadata, submission split markers,
trace IDs and raw command words. Output is allocation-free and capped; unsupported
analysis is labeled explicitly.

## Validation

Host regression tests (`bash ps5/tests/run-tests.sh`, see
[tests/README.md](tests/README.md)) cover CPU bookkeeping, errors, allocation
failure, split planning, clock waits and bounded diagnostics. They do not
execute PS5 GPU work.

Games and saves still require matched console retests. No specific FPS
increase, disappearance of flashing, or cure of every reported crash is claimed.

## Credits

Mesa/RADV and ACO: Mesa contributors. Original PS5 port: Mihawk.
Belladonna/Nightshade changes: Oliv3rmoon. Original licenses and attribution
remain in the source and its notices.
