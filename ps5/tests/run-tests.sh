#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
cd "$root"
python3 ps5/tests/check-sync.py
python3 ps5/tests/test_queue_loss.py
python3 ps5/tests/test_submit_kick.py
python3 ps5/tests/test_submission.py
python3 ps5/tests/test_ring_claim.py
python3 ps5/tests/test_cs_recording.py
python3 ps5/tests/test_cs_failure.py
python3 ps5/tests/test_cs_failure.py --non-ps5
python3 ps5/tests/test_cs_consumers.py
python3 ps5/tests/test_cs_dump.py
python3 ps5/tests/test_gpu_clock.py
python3 ps5/tests/test_graphics_upload.py
python3 ps5/tests/test_graphics_compile_errors.py
python3 ps5/tests/test_shader_debug_alloc.py
python3 ps5/tests/test_pipeline_cache_records.py
python3 ps5/tests/test_gs_setup.py
python3 ps5/tests/test_query_bounds.py
python3 ps5/tests/test_allocator.py
python3 ps5/tests/test_allocator.py --host
python3 ps5/tests/test_videoout.py
python3 ps5/tests/test_videoout_creation.py
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
"${CC:-cc}" -std=c11 -D_GNU_SOURCE -DHAVE_PTHREAD -DHAVE_STRUCT_TIMESPEC -Isrc \
  ps5/tests/test-timeout-clock.c src/util/cnd_monotonic.c \
  src/c11/impl/threads_posix.c src/c11/impl/time.c -pthread \
  -o "$work/timeout-clock"
"$work/timeout-clock"
