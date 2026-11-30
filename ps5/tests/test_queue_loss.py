#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile real winsys/sync wait functions with deterministic time and GPU markers.

The platform never runs GPU work. --source-root supports a baseline checkout.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def function(text, name, fallback=None):
    match = re.search(r"(?:static )?(?:inline )?(?:uint64_t|bool|void|VkResult)\n" + name + r"\(", text)
    if not match:
        if fallback is not None:
            return fallback
        raise RuntimeError("missing function " + name)
    start = text.index("{", match.start())
    depth, end = 1, start + 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[match.start():end] + "\n"


PREAMBLE = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <pthread.h>
#include <sched.h>
#define MAX2(a,b) ((a) > (b) ? (a) : (b))
#define MIN2(a,b) ((a) < (b) ? (a) : (b))
#define OS_TIMEOUT_INFINITE UINT64_MAX
#define RADV_PS5_STALL_NS UINT64_C(10000000000)
#define RADV_PS5_SPIN_NS UINT64_C(1500000)
#define RADV_PS5_STALL_MIN_MS UINT64_C(2000)
#define RADV_PS5_STALL_MAX_MS UINT64_C(120000)
#define p_atomic_read(p) ((const void *)(p) == (const void *)test_lost_address() ? \
   test_lost_read((const uint32_t *)(p)) : __atomic_load_n(p,__ATOMIC_ACQUIRE))
#define p_atomic_set(p,v) __atomic_store_n(p,v,__ATOMIC_RELEASE)
#define p_atomic_xchg(p,v) __atomic_exchange_n(p,v,__ATOMIC_SEQ_CST)
#define p_atomic_cmpxchg(p,old,newval) __sync_val_compare_and_swap(p,old,newval)
#define __builtin_ia32_pause() do { now_ns += 100000; } while(0)
#define radv_cpu_relax() __builtin_ia32_pause()
struct radv_ps5_queue {
   uint64_t submitted_seq, completed_seq;
   volatile uint32_t *marker;
   int sync_lock, sync_cond;
   uint32_t lost;
   unsigned in_flight_count;
};
static struct radv_ps5_queue queue;
static const uint32_t *test_lost_address(void) { return &queue.lost; }
static uint32_t marker;
static uint64_t now_ns, advance_at;
static unsigned broadcasts, dumps;
static unsigned wait_entered;
static bool race_initial_reads;
static unsigned initial_readers;
static uint32_t test_lost_read(const uint32_t *p) {
   const uint32_t snapshot = __atomic_load_n(p, __ATOMIC_ACQUIRE);
   if (race_initial_reads) {
      /* Force both real waiter threads past the initial lost check before
       * either can claim ownership of the stall diagnostic. */
      __atomic_add_fetch(&initial_readers, 1, __ATOMIC_ACQ_REL);
      while (__atomic_load_n(&initial_readers, __ATOMIC_ACQUIRE) < 2) sched_yield();
   }
   return snapshot;
}
static uint64_t os_time_get_nano(void) { return now_ns; }
static void radv_ps5_cpu_flush(const void *ptr, size_t size) { (void)ptr; (void)size; }
static void radv_ps5_sleep_us(unsigned us) {
   now_ns += (uint64_t)us * 1000;
   if (advance_at && now_ns >= advance_at) { marker++; advance_at += UINT64_C(8000000000); }
}
static void mtx_lock(int *lock) { (void)lock; }
static void mtx_unlock(int *lock) { (void)lock; }
static int u_cnd_monotonic_broadcast(int *cond) { (void)cond; __atomic_add_fetch(&broadcasts,1,__ATOMIC_RELAXED); return 0; }
static int u_cnd_monotonic_timedwait(int *cond, int *lock, const struct timespec *until) {
   (void)cond; (void)lock;
   __atomic_store_n(&wait_entered, 1, __ATOMIC_RELEASE);
   sched_yield();
   now_ns = (uint64_t)until->tv_sec * 1000000000 + until->tv_nsec;
   return 1;
}
static void radv_ps5_dump_stall(struct radv_ps5_queue *q, uint64_t seq, uint64_t completed) {
   (void)q; (void)seq; (void)completed; __atomic_add_fetch(&dumps,1,__ATOMIC_RELAXED);
}
static struct radv_ps5_queue *radv_ps5_queue_get(void) { return &queue; }
typedef int VkResult;
#define VK_SUCCESS 0
#define VK_TIMEOUT 2
#define VK_ERROR_DEVICE_LOST -4
struct vk_device { int unused; };
struct radv_ps5_sync { bool pending; uint64_t seq; };
struct vk_sync_wait { struct radv_ps5_sync *sync; };
enum vk_sync_wait_flags { VK_SYNC_WAIT_PENDING = 1, VK_SYNC_WAIT_ANY = 2 };
#define radv_ps5_sync(p) (p)
static struct radv_ps5_queue *radv_ps5_sync_queue(void) { return &queue; }
'''

TESTS = r'''
static void *detect_same_stall(void *unused) {
   (void)unused;
   uint64_t last = 0, progress_at = 0;
   assert(!radv_ps5_queue_check_progress(&queue, 1, 0, RADV_PS5_STALL_NS + 1, &last, &progress_at));
   return NULL;
}
static void *lose_from_other_thread(void *unused) {
   (void)unused;
   while (!__atomic_load_n(&wait_entered, __ATOMIC_ACQUIRE)) sched_yield();
   radv_ps5_queue_set_lost(&queue);
   return NULL;
}
static void reset(void) {
   memset(&queue, 0, sizeof(queue));
   queue.marker = &marker; queue.in_flight_count = 7;
   marker = 0; now_ns = 1000000000; advance_at = 0; dumps = broadcasts = wait_entered = 0;
}
int main(int argc, char **argv) {
   (void)argc;
   reset();
   struct radv_ps5_sync a = {true, 1}, b = {true, 2}, host = {false, 0};
   struct vk_sync_wait waits[2] = {{&a}, {&b}};
   queue.submitted_seq = 2;
   if (!strcmp(argv[1], "wait-any-stall")) {
      assert(radv_ps5_sync_wait_many(NULL, 2, waits, VK_SYNC_WAIT_ANY, now_ns + 12000000000) == VK_ERROR_DEVICE_LOST);
      assert(queue.lost && dumps == 1 && broadcasts >= 1);
      assert(queue.completed_seq == 0 && queue.in_flight_count == 7);
   } else if (!strcmp(argv[1], "mixed-pending-stall")) {
      waits[1].sync = &host;
      assert(radv_ps5_sync_wait_many(NULL, 2, waits, VK_SYNC_WAIT_ANY, now_ns + 12000000000) == VK_ERROR_DEVICE_LOST);
      assert(queue.lost && queue.in_flight_count == 7);
   } else if (!strcmp(argv[1], "host-only-timeout")) {
      waits[0].sync = &host;
      assert(radv_ps5_sync_wait_many(NULL, 1, waits, 0, now_ns + 12000000000) == VK_TIMEOUT);
      assert(!queue.lost && dumps == 0);
   } else if (!strcmp(argv[1], "short-timeout")) {
      assert(radv_ps5_sync_wait_many(NULL, 2, waits, VK_SYNC_WAIT_ANY, now_ns + 1000000) == VK_TIMEOUT);
      assert(!queue.lost && dumps == 0);
   } else if (!strcmp(argv[1], "sticky-loss")) {
      radv_ps5_queue_set_lost(&queue);
      marker = 2;
      assert(!radv_ps5_queue_wait_seq(&queue, 1, OS_TIMEOUT_INFINITE));
      assert(radv_ps5_sync_wait_many(NULL, 2, waits, VK_SYNC_WAIT_ANY, OS_TIMEOUT_INFINITE) == VK_ERROR_DEVICE_LOST);
      assert(queue.in_flight_count == 7);
      uint64_t seq = 99;
      assert(radv_ps5_sync_wait_submitted(0, NULL, &seq) == VK_ERROR_DEVICE_LOST);
   } else if (!strcmp(argv[1], "concurrent-loss")) {
      waits[0].sync = &host;
      pthread_t loser;
      assert(pthread_create(&loser, NULL, lose_from_other_thread, NULL) == 0);
      VkResult result = radv_ps5_sync_wait_many(NULL, 1, waits, VK_SYNC_WAIT_PENDING, now_ns + 12000000000);
      assert(pthread_join(loser, NULL) == 0);
      assert(result == VK_ERROR_DEVICE_LOST);
      assert(queue.in_flight_count == 7 && queue.completed_seq == 0);
   } else if (!strcmp(argv[1], "single-diagnostic-owner")) {
      race_initial_reads = true;
      pthread_t first, second;
      assert(pthread_create(&first, NULL, detect_same_stall, NULL) == 0);
      assert(pthread_create(&second, NULL, detect_same_stall, NULL) == 0);
      assert(pthread_join(first, NULL) == 0);
      assert(pthread_join(second, NULL) == 0);
      race_initial_reads = false;
      assert(initial_readers == 2 && queue.lost);
      assert(dumps == 1 && broadcasts == 1);
      radv_ps5_queue_set_lost(&queue);
      assert(broadcasts == 1 && queue.in_flight_count == 7 && queue.completed_seq == 0);
   } else if (!strcmp(argv[1], "wait-all-stall")) {
      assert(radv_ps5_sync_wait_many(NULL, 2, waits, 0, now_ns + 12000000000) == VK_ERROR_DEVICE_LOST);
      assert(queue.lost && dumps == 1 && queue.in_flight_count == 7);
   } else if (!strcmp(argv[1], "any-first-completion")) {
      advance_at = now_ns + 1000000;
      assert(radv_ps5_sync_wait_many(NULL, 2, waits, VK_SYNC_WAIT_ANY, now_ns + 12000000000) == VK_SUCCESS);
      assert(!queue.lost && marker == 1);
   } else if (!strcmp(argv[1], "progress-restarts-watchdog")) {
      a.seq = 3; b.seq = 4; queue.submitted_seq = 4;
      advance_at = now_ns + 8000000000;
      assert(radv_ps5_sync_wait_many(NULL, 2, waits, VK_SYNC_WAIT_ANY, now_ns + 25000000000) == VK_SUCCESS);
      assert(!queue.lost && marker == 3);
   } else if (!strcmp(argv[1], "stall-timeout-parse")) {
      assert(radv_ps5_parse_stall_ms(NULL) == RADV_PS5_STALL_NS);
      assert(radv_ps5_parse_stall_ms("") == RADV_PS5_STALL_NS);
      assert(radv_ps5_parse_stall_ms("abc") == RADV_PS5_STALL_NS);
      assert(radv_ps5_parse_stall_ms("-5000") == RADV_PS5_STALL_NS);
      assert(radv_ps5_parse_stall_ms("30s") == RADV_PS5_STALL_NS);
      assert(radv_ps5_parse_stall_ms("30000") == UINT64_C(30000000000));
      assert(radv_ps5_parse_stall_ms("0") == RADV_PS5_STALL_MIN_MS * 1000000);
      assert(radv_ps5_parse_stall_ms("1") == RADV_PS5_STALL_MIN_MS * 1000000);
      assert(radv_ps5_parse_stall_ms("120000") == RADV_PS5_STALL_MAX_MS * 1000000);
      assert(radv_ps5_parse_stall_ms("99999999999999999999999999") == RADV_PS5_STALL_MAX_MS * 1000000);
   } else if (!strcmp(argv[1], "stall-timeout-longer")) {
      /* Run with RADV_PS5_STALL_TIMEOUT_MS=30000: 25 s without progress is a timeout, not loss. */
      assert(radv_ps5_sync_wait_many(NULL, 2, waits, VK_SYNC_WAIT_ANY, now_ns + 25000000000) == VK_TIMEOUT);
      assert(!queue.lost && dumps == 0);
      assert(radv_ps5_sync_wait_many(NULL, 2, waits, VK_SYNC_WAIT_ANY, now_ns + 40000000000) == VK_ERROR_DEVICE_LOST);
      assert(queue.lost && dumps == 1);
   } else if (!strcmp(argv[1], "stall-timeout-shorter")) {
      /* Run with RADV_PS5_STALL_TIMEOUT_MS=2500: loss after 2.5 s, not 10. */
      const uint64_t start = now_ns;
      assert(!radv_ps5_queue_wait_seq(&queue, 1, OS_TIMEOUT_INFINITE));
      assert(queue.lost && dumps == 1);
      assert(now_ns - start > UINT64_C(2500000000) && now_ns - start < UINT64_C(2600000000));
   } else { assert(false); }
   puts(argv[1]);
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=ROOT)
    args = parser.parse_args()
    base = args.source_root / "src/amd/vulkan/winsys/ps5"
    winsys = (base / "radv_ps5_winsys.c").read_text()
    sync = (base / "radv_ps5_sync.c").read_text()
    source = PREAMBLE
    source += function(winsys, "radv_ps5_queue_is_lost", "static bool radv_ps5_queue_is_lost(struct radv_ps5_queue *q) { return q->lost; }\n")
    source += function(winsys, "radv_ps5_queue_set_lost", "static void radv_ps5_queue_set_lost(struct radv_ps5_queue *q) { q->lost = 1; }\n")
    source += function(winsys, "radv_ps5_queue_poll")
    source += function(winsys, "radv_ps5_parse_stall_ms",
                       "static uint64_t radv_ps5_parse_stall_ms(const char *t) { (void)t; return RADV_PS5_STALL_NS; }\n")
    source += function(winsys, "radv_ps5_stall_ns",
                       "static uint64_t radv_ps5_stall_ns(void) { return RADV_PS5_STALL_NS; }\n")
    source += function(winsys, "radv_ps5_queue_check_progress", "")
    source += function(winsys, "radv_ps5_queue_wait_seq")
    for name in ("radv_ps5_sync_ready", "radv_ps5_sync_wait_many", "radv_ps5_sync_wait_submitted"):
        source += function(sync, name)
    source += TESTS
    failed = []
    with tempfile.TemporaryDirectory(prefix="belladonna-loss-") as temp:
        src, exe = Path(temp) / "test.c", Path(temp) / "test"
        src.write_text(source)
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function", "-pthread", "-fsanitize=address,undefined", str(src), "-o", str(exe)], check=True)
        environments = {"stall-timeout-longer": "30000", "stall-timeout-shorter": "2500"}
        for case in ("wait-any-stall", "mixed-pending-stall", "host-only-timeout", "short-timeout", "sticky-loss",
                     "wait-all-stall", "any-first-completion", "progress-restarts-watchdog", "concurrent-loss",
                     "single-diagnostic-owner", "stall-timeout-parse", "stall-timeout-longer",
                     "stall-timeout-shorter"):
            env = dict(os.environ)
            env.pop("RADV_PS5_STALL_TIMEOUT_MS", None)
            if case in environments:
                env["RADV_PS5_STALL_TIMEOUT_MS"] = environments[case]
            result = subprocess.run([str(exe), case], capture_output=True, text=True, timeout=10, env=env)
            print(f"{case}: {'PASS' if result.returncode == 0 else 'FAIL'}")
            if result.returncode:
                failed.append(case)
                print(result.stderr.strip())
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
