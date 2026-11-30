# PS5 driver reliability fixes — November 7, 2026

This change addresses verified defects in Belladonna's PS5 submission and
presentation paths. Its baseline, the driver before these fixes, is commit
`0c94e5a22c71e64f8e6d688b443f6b6d9d60222e` of the `nightshade` branch
("README: Belladonna as a Nightshade component").

## Corrected behavior

1. **Completion accounting during concurrent submissions.** Sampling the submitted
   sequence before the GPU marker could pair submission 5 with completion marker 6.
   Unsigned arithmetic then published `0xffffffff00000006` as completed and could
   retire live command memory or signal fences prematurely. Read the marker first,
   then the published submission upper bound. Preserve rollover reconstruction and
   monotonic completion updates.
2. **Pending-signal waits.** Uptime deadlines were passed to a condition variable
   using wall-clock time. Use Mesa's monotonic condition helper so a pending signal
   sleeps until its deadline or a broadcast instead of immediately timing out in
   a loop.
3. **Swapchain acquisition waits.** Apply the same clock correction to VideoOut's
   condition variable and all its wait/broadcast operations.
4. **Asynchronous presentation failures.** A failed GPU fence wait no longer leads
   to a display flip. Preserve the first asynchronous error on the chain and return
   it from subsequent acquire/present calls. Failed VideoOut submissions mark the
   chain as surface-lost. Already-queued references still drain before destruction;
   failed flips do not advance the displayed-image bookkeeping.
5. **Secondary command-buffer failures.** Propagate a secondary stream's failure
   to its parent instead of silently omitting its commands. Preserve any earlier
   parent failure.
6. **Submission worker startup failures.** Check mutex, condition-variable, and
   worker creation. Clean up partially initialized synchronization objects. If the
   worker cannot start, perform the required suspend point synchronously for each
   submission and report its failure. A detach failure leaves a valid worker
   usable. The submission diagnostic covers both submit and suspend errors.

## Relationship to community reports

The review was prompted by stalls, crashes, launch failures and rendering
complaints reported by Nightshade users. These fixes remove concrete driver
failure paths; they do not establish which path caused a particular report.
The source baseline is not asserted to be the exact driver shipped in every
reported application build.

Fixes that the same investigation made in the applications themselves are not
part of this Vulkan driver and are not described here.

## Validation

Run `bash ps5/tests/run-tests.sh`. See [the test guide](tests/README.md) for coverage,
negative controls, prerequisites, and hardware acceptance. The tests compile
production functions with deterministic platform adapters and separately execute
Mesa's actual monotonic condition helper. They cover the failure paths as well as
successful presentation, retirement, rollover, stale markers, and existing errors.

Cross-compilation and host tests do not execute PS5 GPU work. Final console
acceptance requires matching application/source versions and symbols, repeated
save loads and readbacks, shader compilation, swapchain recreation, and clean
shutdown. Record frame-time samples and any new stall/crash logs before claiming
an FPS gain or that a reported game is fixed.

## Expanded v1.0.0 work

- Shared, sticky GPU-loss state reaches all queue users and waiters. Wait-any
  and mixed GPU/host waits detect ten seconds without GPU progress; host-only
  waits and normal short timeouts do not declare loss. Failed queues retain
  incomplete command memory and reject new work instead of fabricating completion.
- Validate primary, initial/continuation preamble, and postamble stream status.
  Tessellation ring drain/setup and off-chip parameter failures now abort before
  submitting work or claiming successful cached state.
- Check every staging allocation for chunks, units, and part offsets. Reserve all
  CPU staging memory before claiming command-ring space. Allocation failure returns
  a Vulkan error instead of dereferencing a null growth result.
- Plan submissions with 64-bit counts, enforce per-part AGC limits and the total
  32-bit word limit before narrowing, and preserve complete split units. Avoid
  null-source zero-length copies for empty split markers.
- A previously empty command-buffer dump hook now provides allocation-free,
  bounded diagnostics: stream type/status, chunk capacity, split markers, trace
  IDs, and raw words. It caps output at 64 saved chunks, 4096 words and 16 trace
  IDs, rejects inconsistent storage, and explicitly labels unsupported context-roll
  analysis. It never follows arbitrary GPU addresses.

## Remaining audit questions

- General resource destruction after hardware loss still depends on the wider
  Vulkan/driver lifetime contract. The new queue guard protects command-ring
  records; it does not implement a hardware GPU reset or claim safe recovery.
- HOST_COHERENT behavior was not changed: the existing winsys documents a console
  coherence probe for its type-12 memory. A cache change needs contradictory
  hardware evidence, not an assumption based on another driver's memory type.

These are follow-up investigation areas, not validated explanations of the
reported game symptoms.
