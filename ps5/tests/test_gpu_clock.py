#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise production timestamp scratch ownership with delayed GPU writes.

--source accepts an earlier radv_ps5_cs.c for negative controls. Native submission,
time and GPU completion are simulated; this is not a hardware timing test.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def function(source, name, optional=False):
    match = re.search(r"(?:static )?(?:bool|uint64_t)\n" + name + r"\(", source)
    if not match:
        if optional:
            return ""
        raise ValueError(name)
    start = source.index("{", match.start())
    end, depth = start + 1, 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[match.start():end] + "\n"


PRELUDE = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define PKT3_RELEASE_MEM 0x49
#define PKT3(op,n,p) (0xc0000000u | ((n)<<16) | ((op)<<8) | (p))
#define EVENT_TYPE(x) (x)
#define EVENT_INDEX(x) ((x) << 8)
#define V_028A90_BOTTOM_OF_PIPE_TS 0x28
#define EOP_DATA_SEL(x) ((x) << 29)
#define EOP_DATA_SEL_TIMESTAMP 3u
#define __builtin_ia32_pause() ((void)0)
#define radv_cpu_relax() __builtin_ia32_pause()
struct radv_ps5_queue {
   struct { void *cpu; } marker_memory;
   int submit_lock;
   bool lost, clock_pending;
};
static _Alignas(64) unsigned char page[4096];
static struct radv_ps5_queue queue;
static bool runs_gpu = true, no_queue, complete_now, native_failure, lose_on_flush, complete_on_loss;
static unsigned submissions, flushes, native_failures;
static int64_t now_ns;
static uint64_t next_clock = 12345;
static bool radv_ps5_platform_runs_gpu(void) { return runs_gpu; }
static struct radv_ps5_queue *radv_ps5_queue_get(void) { return no_queue ? NULL : &queue; }
static bool radv_ps5_queue_is_lost(struct radv_ps5_queue *q) { return q->lost; }
static bool radv_ps5_queue_set_lost(struct radv_ps5_queue *q) { bool first = !q->lost; q->lost = true; return first; }
static int64_t os_time_get_nano(void) { now_ns += 1000000; return now_ns; }
static void simple_mtx_lock(int *lock) { assert(!*lock); *lock = 1; }
static void simple_mtx_unlock(int *lock) { assert(*lock); *lock = 0; }
static void radv_ps5_cpu_flush(const void *p, size_t n) {
   (void)p; (void)n; flushes++;
   if (lose_on_flush && submissions) {
      queue.lost = true;
      if (complete_on_loss) *(volatile uint64_t *)p = 777;
   }
}
static int radv_ps5_submit(uint32_t *words, uint32_t count, volatile uint32_t *marker, uint32_t value) {
   assert(queue.submit_lock && count == 8 && !marker && !value);
   submissions++;
   if (native_failure) return -1;
   if (native_failures) { native_failures--; return -2; }
   if (complete_now) {
      const uintptr_t address = (uint64_t)words[3] | ((uint64_t)words[4] << 32);
      *(volatile uint64_t *)address = next_clock++;
   }
   return 0;
}
'''

TESTS = r'''
int main(int argc, char **argv) {
   (void)argc;
   queue.marker_memory.cpu = page;
   volatile uint64_t *value = (volatile uint64_t *)(page + RADV_PS5_CLOCK_VALUE_OFFSET);
   if (!strcmp(argv[1], "success")) {
      complete_now = true;
      assert(radv_ps5_read_gpu_clock() == 12345);
      assert(radv_ps5_read_gpu_clock() == 12346);
      assert(submissions == 2 && !queue.clock_pending && !queue.lost);
   } else if (!strcmp(argv[1], "timeout-keeps-scratch")) {
      assert(radv_ps5_read_gpu_clock() == 0 && submissions == 1);
      unsigned char snapshot[sizeof(page)]; memcpy(snapshot, page, sizeof(page));
      assert(radv_ps5_read_gpu_clock() == 0);
      assert(submissions == 1 && !memcmp(snapshot, page, sizeof(page)));
      assert(queue.clock_pending && !queue.lost);
   } else if (!strcmp(argv[1], "late-result-is-not-fresh")) {
      assert(radv_ps5_read_gpu_clock() == 0 && submissions == 1);
      *value = 777; /* Previous query finally completed between calls. */
      complete_now = true;
      assert(radv_ps5_read_gpu_clock() == 12345);
      assert(submissions == 2 && !queue.clock_pending && !queue.lost);
   } else if (!strcmp(argv[1], "transient-native-error")) {
      /* Refused twice, accepted the third time: a sample, not device loss. */
      native_failures = RADV_PS5_CLOCK_SUBMIT_ATTEMPTS - 1; complete_now = true;
      assert(radv_ps5_read_gpu_clock() == 12345);
      assert(submissions == RADV_PS5_CLOCK_SUBMIT_ATTEMPTS && !queue.lost && !queue.clock_pending);
      assert(radv_ps5_read_gpu_clock() == 12346 && submissions == RADV_PS5_CLOCK_SUBMIT_ATTEMPTS + 1);
   } else if (!strcmp(argv[1], "native-error-latches-loss")) {
      native_failure = true;
      assert(radv_ps5_read_gpu_clock() == 0 && submissions == RADV_PS5_CLOCK_SUBMIT_ATTEMPTS);
      assert(queue.lost && queue.clock_pending);
      native_failure = false; complete_now = true;
      assert(radv_ps5_read_gpu_clock() == 0 && submissions == RADV_PS5_CLOCK_SUBMIT_ATTEMPTS);
   } else if (!strcmp(argv[1], "loss-during-wait")) {
      lose_on_flush = true;
      assert(radv_ps5_read_gpu_clock() == 0 && submissions == 1);
      assert(queue.lost && queue.clock_pending && now_ns < 100000000);
   } else if (!strcmp(argv[1], "loss-during-drain")) {
      assert(radv_ps5_read_gpu_clock() == 0 && submissions == 1);
      lose_on_flush = complete_on_loss = true;
      assert(radv_ps5_read_gpu_clock() == 0);
      assert(queue.lost && queue.clock_pending && submissions == 1);
   } else if (!strcmp(argv[1], "already-lost")) {
      queue.lost = true;
      assert(radv_ps5_read_gpu_clock() == 0 && !submissions && !flushes);
   } else if (!strcmp(argv[1], "host-model")) {
      runs_gpu = false;
      assert(radv_ps5_read_gpu_clock() == 100000 && !submissions);
   } else if (!strcmp(argv[1], "initialization-failed")) {
      no_queue = true;
      assert(radv_ps5_read_gpu_clock() == 0 && !submissions && !flushes);
   } else { assert(false); }
   assert(!queue.submit_lock);
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "src/amd/vulkan/winsys/ps5/radv_ps5_cs.c")
    args = parser.parse_args()
    production = args.source.read_text()
    defines = "\n".join(re.findall(r"^#define RADV_PS5_CLOCK_.*$", production, re.M)) + "\n"
    if "RADV_PS5_CLOCK_SUBMIT_ATTEMPTS" not in defines:
        defines += "#define RADV_PS5_CLOCK_SUBMIT_ATTEMPTS 3u\n"
    source = PRELUDE + defines + function(production, "radv_ps5_wait_gpu_clock", optional=True)
    source += function(production, "radv_ps5_read_gpu_clock") + TESTS
    failures = 0
    with tempfile.TemporaryDirectory(prefix="belladonna-clock-") as temp:
        src, exe = Path(temp) / "test.c", Path(temp) / "test"
        src.write_text(source)
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function", "-fsanitize=address,undefined", str(src), "-o", str(exe)], check=True)
        for case in ("success", "timeout-keeps-scratch", "late-result-is-not-fresh", "transient-native-error",
                     "native-error-latches-loss",
                     "loss-during-wait", "loss-during-drain", "already-lost", "host-model", "initialization-failed"):
            result = subprocess.run([str(exe), case], capture_output=True, text=True, timeout=10)
            print(f"{case}: {'PASS' if result.returncode == 0 else 'FAIL'}")
            if result.returncode:
                failures += 1
                print(result.stderr.strip())
    raise SystemExit(bool(failures))


if __name__ == "__main__":
    main()
