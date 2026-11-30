#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fault-inject the console submission/kick implementation without a PS5.

Compile the actual source section with fake C11/platform functions. Each case
runs in a fresh process so call_once and the worker's static state are isolated.
No GPU execution or console scheduling behavior is claimed by this test.
"""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src/amd/vulkan/winsys/ps5/radv_ps5_platform.c"

PRELUDE = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>

typedef int mtx_t;
typedef int cnd_t;
typedef int thrd_t;
typedef int once_flag;
#define ONCE_FLAG_INIT 0
enum { thrd_success = 0, thrd_error = 1, mtx_plain = 0 };
static int fail_stage, mutex_live, condition_live;
static int init_mutex, init_condition, create_thread, destroy_mutex, destroy_condition;
static int locks, signals, submits, kicks, detaches, flushes;
static int submit_result, kick_result;
static uint64_t ticks;

static int mtx_init(mtx_t *m, int type) {
   (void)type; init_mutex++;
   if (fail_stage == 1) return thrd_error;
   *m = 1; mutex_live = 1; return thrd_success;
}
static int cnd_init(cnd_t *c) {
   init_condition++;
   if (fail_stage == 2) return thrd_error;
   *c = 1; condition_live = 1; return thrd_success;
}
static void __attribute__((unused)) mtx_destroy(mtx_t *m) {
   assert(*m && mutex_live); *m = 0; mutex_live = 0; destroy_mutex++;
}
static void __attribute__((unused)) cnd_destroy(cnd_t *c) {
   assert(*c && condition_live); *c = 0; condition_live = 0; destroy_condition++;
}
static int thrd_create(thrd_t *t, int (*fn)(void *), void *arg) {
   (void)fn; (void)arg; create_thread++;
   if (fail_stage == 3) return thrd_error;
   *t = 1; return thrd_success;
}
static int thrd_detach(thrd_t t) {
   assert(t); detaches++; return fail_stage == 4 ? thrd_error : thrd_success;
}
static int mtx_lock(mtx_t *m) { assert(*m && mutex_live); locks++; return 0; }
static int mtx_unlock(mtx_t *m) { assert(*m && mutex_live); return 0; }
static int cnd_wait(cnd_t *c, mtx_t *m) { assert(*c && *m); return 0; }
static int cnd_signal(cnd_t *c) { assert(*c && condition_live); signals++; return 0; }
static void call_once(once_flag *flag, void (*fn)(void)) {
   if (!*flag) { fn(); *flag = 1; }
}
static uint64_t os_time_get_nano(void) { return ++ticks; }
#define p_atomic_add(p, v) (*(p) += (v))
static uint64_t p_atomic_xchg(uint64_t *p, uint64_t value) {
   uint64_t old = *p; *p = value; return old;
}
static void radv_ps5_cpu_flush(const void *p, size_t bytes) {
   assert(p && bytes == 4); flushes++;
}
struct ps5_agc_submit_description { uint32_t *words; uint32_t word_count; };
static int32_t sceAgcDriverSubmitDcb(struct ps5_agc_submit_description *d) {
   assert(d->words && d->word_count == 1); submits++; return submit_result;
}
static int32_t sceAgcSuspendPoint(void) { kicks++; return kick_result; }
"""

MAIN = r"""
int main(int argc, char **argv) {
   assert(argc == 2);
   int scenario = atoi(argv[1]);
   fail_stage = scenario <= 4 ? scenario : 3;
   if (scenario == 5) kick_result = -37;
   if (scenario == 6) submit_result = -42;
   uint32_t words = 0;
   for (int i = 0; i < 2; i++) {
      int result = radv_ps5_submit(&words, 1, NULL, 0);
      assert(result == (submit_result ? submit_result : kick_result));
   }
   assert(submits == 2 && flushes == 2);
   if (scenario == 6) {
      assert(init_mutex == 0 && kicks == 0 && signals == 0);
   } else if (fail_stage == 0 || fail_stage == 4) {
      assert(init_mutex == 1 && init_condition == 1);
      assert(create_thread == 1 && detaches == 1 && signals == 2 && kicks == 0);
      assert(destroy_mutex == 0 && destroy_condition == 0 && locks == 2);
   } else {
      assert(init_mutex == 1 && kicks == 2);
      assert(signals == 0 && locks == 0 && detaches == 0);
      assert(init_condition == (fail_stage >= 2));
      assert(create_thread == (fail_stage >= 3));
      assert(destroy_mutex == (fail_stage >= 2));
      assert(destroy_condition == (fail_stage >= 3));
      assert(!mutex_live && !condition_live);
   }
   uint64_t times[3];
   radv_ps5_submit_times(times);
   assert(times[0] == 2 && times[1] == 2);
   assert(times[2] == (uint64_t)kicks);
   radv_ps5_submit_times(times);
   assert(!times[0] && !times[1] && !times[2]);
   return 0;
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE,
                        help="platform source to test (also accepts an unmodified baseline)")
    args = parser.parse_args()
    source = args.source.read_text()
    begin = source.index("static uint64_t radv_ps5_submit_ns[3];")
    end = source.index("\nint\nradv_ps5_set_tess_factor_ring", begin)
    with tempfile.TemporaryDirectory(prefix="belladonna-kick-") as temporary:
        test = Path(temporary) / "kick.c"
        binary = Path(temporary) / "kick"
        test.write_text(PRELUDE + source[begin:end] + MAIN)
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra",
                        "-Werror", str(test), "-o", str(binary)], check=True)
        cases = ["worker success", "mutex failure", "condition failure", "thread failure",
                 "detach failure", "synchronous suspend failure", "submission failure"]
        failures = 0
        for scenario, name in enumerate(cases):
            result = subprocess.run([str(binary), str(scenario)], capture_output=True, text=True)
            if result.returncode:
                failures += 1
                print(f"FAIL: {name} (exit {result.returncode})", flush=True)
            else:
                print(f"PASS: {name}", flush=True)
            if result.stderr:
                print(result.stderr.strip(), flush=True)
        raise SystemExit(bool(failures))


if __name__ == "__main__":
    main()
