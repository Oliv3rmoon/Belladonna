# Submission ring fallback after allocation failure

The process owns a 16 MiB GPU submission ring. Command streams larger than
8 MiB normally use a dedicated direct-memory allocation so they do not occupy
most of the ring. Previously, failure of that allocation rejected the submission
with `VK_ERROR_OUT_OF_DEVICE_MEMORY`, even when the stream fit the existing ring.

`radv_ps5_queue_claim` now falls back to the ring if the dedicated allocation
fails and the complete stream is at most 16 MiB. Successful dedicated allocations
retain their existing path. A stream larger than the ring still requires a
successful dedicated allocation. The trigger is the actual allocation result;
there is no device-model guess, memory-budget prediction or persistent policy.

The fallback uses the existing ring alignment, wrap, overlap waits and retirement
logic under the submission lock. It does not modify command bytes, AGC submission
partitioning or application-owned resources. An overlapping record must report
actual completion before its command storage can be reused. A failed wait returns
failure; device loss does not authorize freeing incomplete command memory. The
platform allocator initializes failed outputs to empty and cleans failed native
allocations/mappings before returning false.

## Regression evidence

Run `python3 ps5/tests/test_ring_claim.py`. The test extracts the production claim
and retirement bodies, uses production ring constants and the platform memory
structure, and substitutes deterministic allocation/completion interfaces. It
compiles with AddressSanitizer and UndefinedBehaviorSanitizer. Fourteen cases
cover small/half/full/oversized streams, dedicated success, allocation failure,
ring wrapping, outstanding overlaps, first/second overlap-wait failure, disjoint
ranges, mixed dedicated/ring records, and full record tables. Guard words and
whole-ring checks detect writes outside granted storage and writes on failure;
retirement checks cover exact-once dedicated freeing and circular record indexes.

The targeted baseline reproduction is:

```sh
python3 ps5/tests/test_ring_claim.py --source-root /path/to/baseline/source --only fallback
```

The baseline is the commit "Stop PS5 command emission after allocation failure".
It fails the expected ring-pointer assertion when the optional
allocation is forced to fail. The patched source passes all 14 cases on macOS
Clang and Linux Clang 18 with sanitizers. Existing submission and queue-loss tests
also pass on macOS. The submission test alone is insufficient: it substitutes a
claim stub, which is why the new test executes the actual claim body.

## Limits and target validation

Host tests establish bookkeeping and memory ownership with modeled completion;
they do not execute GPU commands or prove console performance. The fallback can
increase CPU wait time by using occupied ring space. No FPS improvement is claimed.

Before promotion, cross-build the complete driver and run an isolated console
workload with fault injection restricted to the optional command allocation.
Compare the same command stream with and without injected allocation failure,
including multiple AGC parts, real marker completion and rendered output. Keep
streams exceeding ring capacity as expected allocation failures. Never treat a
wait timeout as completion or release application resources to force progress.
