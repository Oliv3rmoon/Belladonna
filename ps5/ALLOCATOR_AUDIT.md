# PS5 allocator follow-up — November 7, 2026

This follow-up starts from the commit
"Prepare Belladonna 1.0 with robust submission and device-loss diagnostics"
and is part of Belladonna 1.0. The changes cover allocation arithmetic, sparse BO
bounds, placed mappings, and bitmap allocation overhead. They do not change CPU
cache flushing or submit-worker behavior.

## Verified defects and changes

- Validate original byte counts and alignment before page rounding,
  next-power-of-two alignment, or narrowing granule counts. Extreme requests
  previously wrapped to zero/small allocations or reached native allocation and
  mapping calls with unrepresentable spans. Console and host paths now reject
  them with cleared output storage. Limits derive from the existing 32-bit
  shader window and full GPU address width.
- Align bitmap allocations using the range's absolute base. The 256 MiB capture
  range at the end of the shader window is not aligned for every larger request;
  aligning just its offset could return a misaligned address. Captures fail when
  no aligned address fits. Explicit replays and host-model replays also enforce
  the requested address alignment.
- Reject sparse source/target range overflow before native mapping, including
  signed physical-offset addition (reproduced under UBSan). BO binding bounds
  use the exposed BO size instead of the larger platform reservation's padding.
  Ordinary valid boundary binds and unbinds remain accepted.
- Reject placed mappings that overlap their own primary mapping. A fixed CPU
  alias must not replace the primary GPU mapping or allow its later unmap to
  remove that mapping. Reject wrapped or unaligned destination ranges before
  the native call, while preserving nonoverlapping adjacent aliases.
- Keep the lowest free granule under the existing allocator mutex. First-fit
  searches no longer rescan the whole occupied prefix for every small
  allocation. Freed space immediately lowers this hint; exact and top-down
  allocations maintain it through the same marking function. Placement order
  remains first-fit/top-fit with absolute-address alignment.

## Reproduction and validation

```bash
python3 ps5/tests/test_allocator.py
python3 ps5/tests/test_allocator.py --host
```

The test compiles current production function bodies with deterministic native
or host mapping adapters, actual pthread mutexes, and undefined-behavior
sanitization. The native adapter suite has 15 cases; the host suite has 7.
Passing checks include 10,000 randomized first-fit/top-fit/exact/free operations
against an independent bitmap model, 8 threads performing 40,000 allocations
and frees with an independent live-ownership check, valid native/host paths,
and exact sparse/alias boundaries.

Negative control: run the same test with `--source-root` pointing to source from
that baseline commit. Twelve native cases and six host cases fail there; the
baseline valid paths and randomized bitmap contract still pass. The native
oversized replay case already rejected its input and remains a positive
regression check. The logs of these runs are kept outside this repository.

The deterministic hot-path measurement counts bitmap reads in search routines,
using an instrumented read wrapper around the unchanged indexed read. For
4,096 consecutive one-granule allocations, the count falls from **8,390,656**
to **4,096**. The new hint maintenance also reads bitmap words; this count is
specifically search work, not total memory traffic, elapsed time, or FPS. The
hint removes the repeatedly scanned occupied prefix and does not promise a
constant-time search for arbitrary fragmented multi-granule requests.

## Evidence limits and remaining work

The adapters do not execute PS5 mappings, GPU commands, cache coherence, or
kernel failure semantics. Full target compilation and console allocation,
capture/replay, sparse binding and placed-map exercises remain necessary.
No specific game crash or frame-rate improvement is attributed to these fixes.

Allocation/free metadata is protected by the existing mutex. This audit does
not add synchronization to API operations whose callers must externally
synchronize use of a particular Vulkan memory object. Top-down fragmented
searches can still revisit candidates. Native unmap/release failure recovery
and atomic rollback after a partially successful multi-piece sparse unbind
remain separate questions; these changes do not claim to solve them.

## Query allocation and command reservations

A follow-up call-site review found another undersizing route in `radv_query.c`:
`pool->stride * queryCount` was evaluated in 32 bits before storage, while
acceleration-structure property recording reserved `6 * accelerationStructureCount`
words at once. A count of 715,827,882 produces a reservation of 4,294,967,292
words; the previous PS5 grow calculation then adds 16 and narrows to a capacity
of 12 while reporting success. This arithmetic was reproduced by compiling the
production grow function. It is an extreme-input correctness finding, not a
claimed explanation of a game crash.

Query layout now widens both products and rejects payload-plus-availability
layouts exceeding the existing 32-bit offset representation before creating a
BO. Pool metadata is zero-initialized, making early failure cleanup safe; the
same change fixes already-existing performance-query initialization failures
that could free uninitialized pointer fields. Acceleration-structure properties
reserve six words per COPY_DATA packet, allowing normal chunk transitions and
avoiding an application-count-sized reservation.

Run `python3 ps5/tests/test_query_bounds.py`. Seven production-function cases
pass with ASan/UBSan; the same baseline commit fails four. The harness compiles full
query create/destroy and property-recording functions with observed BO and host
allocation adapters. It tests overflow rejection without huge allocations,
poisoned allocation/failure cleanup, valid boundary layouts, and three copies
crossing a small chunk boundary with source/destination addresses preserved.
Query execution on hardware remains untested.

## Recording after allocation failure and large stream accounting

The command-stream append path now stops immediately if chunk growth fails.
Previously growth latched an out-of-host-memory result and rewound the old
chunk, but the append loop still copied one more portion over that storage
before noticing the failure. The failed stream remains unsubmitable; the
change preserves its existing contents and avoids reading more source words
after an allocation failure.

Completed-chunk and last-split counters now use 64 bits, including the total
word-count helper. A stream spanning more than 2^32 dwords no longer wraps
these recording counters. Per-chunk capacities and the existing checked
submission-allocation limit remain unchanged.

`python3 ps5/tests/test_cs_recording.py` compiles the production recording
functions and CS structure, with Mesa dynarrays, ASan/UBSan, and allocation
fault injection. It covers word-storage failure, chunk-metadata failure,
successful copying/splitting, and a synthetic counter boundary without
allocating gigabytes. All four pass; the preceding candidate fails both
failure-preservation cases and the wide-counter case while passing normal
copying. These are recording tests, not a GPU execution result.

A distinct unresolved issue is the general void `cs_grow` contract:
`radeon_check_space` reserves a requested burst after growth without a failure
return, and common emitters write directly. Rejecting an oversized allocation
alone does not make that subsequent burst safe. Fixing that contract requires
propagating recording failure through all raw and macro-based writers; the
append correction above does not claim to solve it.
