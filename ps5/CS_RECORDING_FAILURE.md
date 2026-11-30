# Safe PS5 command recording after allocation failure

The PS5 winsys previously set a sticky error and rewound its old command buffer
when growth failed. RADV's reservation callback returns void, however, and
callers continue emitting packets. A burst larger than the retained buffer
could therefore write past it even though finalization would later report OOM.
A valid 2048-draw, eight-view recording was reproduced with the production
three-word draw packet emitter and an injected growth failure: ASan reported a
heap-buffer-overflow past the initial 20,480-word buffer.

## Recording contract

The existing global `RADV_PS5` build define enables a `recording_failed` flag in
`ac_cmdbuf`. Meson sets this define for the PS5 winsys, including its host model
and the shared AMD common libraries. Non-PS5 builds retain the original struct
layout; their failure-state helper folds to false.

- PS5 growth checks the minimum-size arithmetic before adding 16 or narrowing.
  Allocation failure preserves the real buffer and its capacity, sets the
  original sticky error and the recording flag, and clears logical counters.
  Secondary errors and unsupported indirect-buffer recording set the flag too.
- Common scalar/array emitters skip destination accesses when recording failed,
  while retaining logical word counts used by existing packet assertions. Value
  and source-pointer expressions are evaluated once, preserving their host side
  effects; a discarded array never dereferences its source. This includes null
  sources and huge logical array lengths. GFX12 header patching is guarded too.
- The reservation helper recognizes failed logical counters before subtracting
  them from physical capacity. Further reservations restart logical accounting;
  they cannot recover the stream. The same command buffer remains failed until
  reset. Logical unsigned wrap cannot authorize memory access because the
  failure flag remains sticky.
- PS5 padding/NOP and append paths do not write after failure. Reset clears the
  failure flag and counters while retaining usable physical storage. Destroy
  and chunk rollback retain their original allocation ownership.
- Both CPU-CS-to-BO consumers (graphics and register-shadow preambles) check
  PS5 finalization before allocating/copying their recorded stream. A logical
  failed length must never become an out-of-bounds source read.
- Submission already checks all contributing stream statuses before copying
  commands. The original error is returned, so discarded commands cannot run.

This avoids allocating an arbitrary emergency buffer, which would itself be
fallible and could be smaller than a later recording burst. It does not change
cache coherence, native submission, or GPU recovery.

## Initialization and raw writers

PS5 streams are calloc-created and explicitly clear the flag on reset. The
standalone common decoder CS and embedded decoder CS instances use designated
aggregate initializers (`ac_vcn_dec.c` and `ac_uvd_dec.c`), so the added field is
zeroed. The other AMD winsys objects are calloc-created. No writer other than
the PS5 winsys sets the new flag.

The native PS5 description exposes only a GFX queue and explicitly disables
performance counters. Consequently the video package writers and performance
COND_EXEC pointer patches are outside its valid recording paths. They are not
claimed to support activation of discard mode on another winsys. The common
GFX12 packet patch is nevertheless guarded to keep the macro contract complete.
The direct PS5 NOP/padding and append writers and both CPU readback consumers
are covered.

## Tests and evidence

```bash
python3 ps5/tests/test_cs_failure.py
python3 ps5/tests/test_cs_failure.py --non-ps5
python3 ps5/tests/test_cs_consumers.py
bash ps5/tests/run-tests.sh
```

The new tests compile actual common macros, the actual RADV reservation helper,
PS5 recording functions and CS definitions, and the production draw packet
function. ASan/UBSan cases cover valid large-burst OOM, dynarray metadata OOM,
scalar/pointer-expression side effects, null discarded arrays, exact accepted
and rejected growth boundaries, logical 32-bit counter wrap, sticky secondary
errors, GFX12 patching, and reset recovery. The accepted `UINT32_MAX-16`
boundary uses injected allocation failure and never allocates a huge object.
Successful output is checked word-for-word in both PS5 and non-PS5 builds.

The consumer suite compiles both complete production consumer functions. Tiny
retained buffers with large logical lengths catch missing guards under ASan;
success controls verify copied contents and cleanup. Older small recording and
secondary-error fixtures were updated to model the new flag; they remain part
of the aggregate suite.

Negative controls use source from the commit
"Preserve failed PS5 command streams and widen split accounting".
The logs of these runs are kept outside this repository.

## Performance and validation limits

The normal path gains a predictable failure-state condition in PS5 builds.
An Apple Clang `-O2 -DNDEBUG` eight-value microcase hoisted the check to one
branch before eight stores. In the non-PS5 case the condition disappeared;
instruction scheduling/register assignment still differed because the scalar
operand now has an explicit temporary. This is not a byte-identical assembly
claim, a full recording-throughput benchmark, or an FPS result.

Host sanitizers do not run PS5 GPU work. Full target compilation and native
recording/submission testing remain required for acceptance. Tests exercise
recording ownership and fault behavior, not native cache or mapping semantics.
