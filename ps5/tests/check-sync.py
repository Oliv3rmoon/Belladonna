#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile production PS5 completion/wait functions against deterministic adapters.

No GPU is emulated: these tests cover CPU bookkeeping and deadline contracts.
--source-root accepts an older checkout to demonstrate the regressions.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source-root", type=Path, default=Path(__file__).resolve().parents[2])
args = parser.parse_args()
root = args.source_root.resolve()
base = root / "src/amd/vulkan/winsys/ps5"

def function(text, name):
    match = re.search(r"(?:static )?(?:inline )?(?:uint64_t|bool|void|VkResult)\n" + name + r"\(", text)
    if not match:
        raise RuntimeError(f"missing function {name}")
    begin = text.index("{", match.start())
    depth = 1
    end = begin + 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[match.start():end]

winsys = (base / "radv_ps5_winsys.c").read_text()
sync = (base / "radv_ps5_sync.c").read_text()
source = r'''#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <time.h>
#define MAX2(a,b) ((a) > (b) ? (a) : (b))
#define MIN2(a,b) ((a) < (b) ? (a) : (b))
#define p_atomic_read(p) (*(p))
static uint64_t cmpxchg(uint64_t *p, uint64_t old, uint64_t val) {
    uint64_t seen = *p; if (seen == old) *p = val; return seen;
}
#define p_atomic_cmpxchg cmpxchg
struct radv_ps5_queue { uint64_t submitted_seq, completed_seq; volatile uint32_t *marker; int sync_lock, sync_cond; };
static struct radv_ps5_queue queue;
static uint32_t marker;
static bool advance_during_flush;
static void radv_ps5_cpu_flush(const void *ptr, size_t bytes) {
    (void)ptr; (void)bytes;
    if (advance_during_flush) { queue.submitted_seq++; marker = queue.submitted_seq; advance_during_flush = false; }
}
static unsigned failures;
#define CHECK(cond) do { if (!(cond)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #cond); failures++; } } while (0)
'''
source += function(winsys, "radv_ps5_queue_poll")
source += r'''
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
/* Device-loss behavior is tested separately by test_queue_loss.py. */
static bool radv_ps5_queue_is_lost(struct radv_ps5_queue *q) { (void)q; return false; }
static bool radv_ps5_queue_check_progress(struct radv_ps5_queue *q, uint64_t seq, uint64_t completed,
                                         uint64_t now, uint64_t *last, uint64_t *at) {
    (void)q; (void)seq; (void)completed; (void)now; (void)last; (void)at; return true;
}
static uint64_t now_ns;
static unsigned timed_waits;
static uint64_t os_time_get_nano(void) { return now_ns; }
static void mtx_lock(int *lock) { (void)lock; }
static void mtx_unlock(int *lock) { (void)lock; }
static void radv_ps5_sleep_us(unsigned us) { now_ns += (uint64_t)us * 1000; }
static bool radv_ps5_queue_wait_seq(struct radv_ps5_queue *q, uint64_t seq, uint64_t deadline) {
    (void)q; (void)seq; now_ns = deadline; return false;
}
/* The standard condition variable uses UTC; uptime deadlines are expired.
 * The monotonic adapter advances to the requested uptime deadline. */
static int cnd_timedwait(int *cond, int *lock, const struct timespec *until) {
    (void)cond; (void)lock; (void)until; timed_waits++; now_ns += 1000; return 1;
}
static int u_cnd_monotonic_timedwait(int *cond, int *lock, const struct timespec *until) {
    (void)cond; (void)lock; timed_waits++;
    now_ns = (uint64_t)until->tv_sec * 1000000000 + until->tv_nsec; return 1;
}
'''
source += function(sync, "radv_ps5_sync_ready")
source += function(sync, "radv_ps5_sync_wait_many")
source += r'''
struct ac_cmdbuf { uint32_t cdw, max_dw; uint32_t *buf; bool recording_failed; };
struct radv_ps5_cs_chunk { bool starts_submission; uint32_t cdw; uint32_t *words; };
struct radv_ps5_cs { struct ac_cmdbuf base; int status; int chunks; bool buf_starts_submission; };
#define radv_ps5_cs(p) ((struct radv_ps5_cs *)(p))
#define util_dynarray_foreach(array, type, item) for (type *item = NULL; item != NULL; item = NULL)
static void radv_ps5_cs_split(struct ac_cmdbuf *cs) { (void)cs; }
static void radv_ps5_cs_grow(struct ac_cmdbuf *cs, uint32_t count) { (void)cs; (void)count; }
static void radv_ps5_cs_append(struct radv_ps5_cs *cs, const uint32_t *words, uint32_t count) { (void)cs; (void)words; (void)count; }
'''
source += function((base / "radv_ps5_cs.c").read_text(), "radv_ps5_cs_execute_secondary")
source += r'''
int main(void) {
    queue.marker = &marker;
    queue.submitted_seq = 5; marker = 5;
    advance_during_flush = true;
    uint64_t completed = radv_ps5_queue_poll(&queue);
    CHECK(completed == 6); CHECK(completed <= queue.submitted_seq);
    queue.submitted_seq = UINT64_C(0xffffffff); queue.completed_seq = 0; marker = UINT32_MAX;
    advance_during_flush = true;
    CHECK(radv_ps5_queue_poll(&queue) == UINT64_C(0x100000000));
    queue.submitted_seq = UINT64_C(0x100000002); queue.completed_seq = 0; marker = UINT32_MAX;
    CHECK(radv_ps5_queue_poll(&queue) == UINT64_C(0xffffffff));
    marker = 1; CHECK(radv_ps5_queue_poll(&queue) == UINT64_C(0x100000001));
    marker = 0; CHECK(radv_ps5_queue_poll(&queue) == UINT64_C(0x100000001));
    struct radv_ps5_sync pending = {false, 0};
    struct vk_sync_wait wait = {&pending};
    now_ns = UINT64_C(1000000000); timed_waits = 0;
    CHECK(radv_ps5_sync_wait_many(NULL, 1, &wait, VK_SYNC_WAIT_PENDING, now_ns + 5000000) == VK_TIMEOUT);
    CHECK(timed_waits == 5);
    timed_waits = 0;
    CHECK(radv_ps5_sync_wait_many(NULL, 1, &wait, 0, now_ns) == VK_TIMEOUT);
    CHECK(timed_waits == 0);
    pending.pending = true; pending.seq = 0;
    CHECK(radv_ps5_sync_wait_many(NULL, 1, &wait, 0, now_ns) == VK_SUCCESS);
    CHECK(radv_ps5_sync_wait_many(NULL, 0, NULL, VK_SYNC_WAIT_ANY, now_ns) == VK_SUCCESS);
    struct radv_ps5_cs parent = {.status = VK_SUCCESS}, child = {.status = -1};
    radv_ps5_cs_execute_secondary(&parent.base, &child.base, false);
    CHECK(parent.status == -1);
    parent.status = -4; child.status = -1;
    radv_ps5_cs_execute_secondary(&parent.base, &child.base, false);
    CHECK(parent.status == -4);
    parent.status = VK_SUCCESS; child.status = VK_SUCCESS;
    radv_ps5_cs_execute_secondary(&parent.base, &child.base, false);
    CHECK(parent.status == VK_SUCCESS);
    if (!failures) puts("PASS: concurrent completion, wraparound, monotonic waits, timeout, host signal and secondary errors");
    return failures != 0;
}
'''
with tempfile.TemporaryDirectory(prefix="belladonna-sync-") as tmp:
    src = Path(tmp) / "sync.c"
    exe = Path(tmp) / "sync"
    src.write_text(source)
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", str(src), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
