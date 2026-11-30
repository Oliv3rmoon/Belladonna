#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile production VideoOut control flow with deterministic platform failures.

Only platform calls and minimal Vulkan types are replaced. No GPU rendering or
console timing is simulated. --source accepts an old source for negative controls.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def function(source, name):
    start = source.index("\n" + name + "(")
    start = source.rfind("\nstatic ", 0, start) + 1
    brace = source.index("{", start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


PREAMBLE = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
#define MIN2(a,b) ((a) < (b) ? (a) : (b))
#define VIDEOOUT_BUFFERS 5
#define VIDEOOUT_SIZES 3
#define PS5_VIDEO_OUT_FLIP_VSYNC 1
#define PS5_VIDEO_OUT_FLIP_STATUS_WORDS 16
#define PS5_VIDEO_OUT_FLIP_STATUS_SHOWN_ARGUMENT 3
#define VIDEOOUT_CALL_ATTEMPTS 3u
#define VIDEOOUT_FAILURE_REPORTS 32u
#define VK_SUCCESS 0
#define VK_NOT_READY 1
#define VK_TIMEOUT 2
#define VK_ERROR_DEVICE_LOST -4
#define VK_ERROR_SURFACE_LOST_KHR -1000000000
#define VK_ERROR_OUT_OF_DATE_KHR -1000001004
#define VK_ERROR_OUT_OF_HOST_MEMORY -1
#define VK_TRUE 1
#define thrd_success 0
#define thrd_timedout 4
typedef int VkResult;
typedef int VkFence;
typedef int VkPresentRegionKHR;
typedef int mtx_t;
typedef int thrd_t;
typedef int cnd_t;
struct u_cnd_monotonic { int unused; };
typedef struct { uint64_t timeout; } VkAcquireNextImageInfoKHR;
struct wsi_device {
    VkResult (*WaitForFences)(int, int, const VkFence *, int, uint64_t);
};
struct wsi_swapchain {
    const struct wsi_device *wsi;
    int device;
    uint32_t image_count;
    VkFence fences[5];
};
struct wsi_videoout_swapchain {
    struct wsi_swapchain base;
    uint32_t first;
    bool retired;
    VkResult status;
    uint32_t in_flight;
    uint64_t completed_present_id;
    struct { uint64_t id; int64_t argument; } presents[5];
};
struct wsi_videoout_present {
    struct wsi_videoout_swapchain *chain;
    uint32_t buffer;
    VkFence fence;
    uint64_t present_id;
};
struct wsi_videoout_output {
    mtx_t lock;
    struct u_cnd_monotonic changed;
    bool stop;
    int handle;
    uint32_t set_count;
    int64_t flip_argument;
    struct { int64_t argument; bool held, pending; } buffer[15];
    bool thread_started;
    thrd_t thread;
    struct wsi_videoout_present queue[QUEUE_CAPACITY];
    uint32_t queue_head, queue_count;
};
static struct wsi_videoout_output videoout_output;
static VkResult fence_result;
static int flip_result, flips, fence_waits, mono_waits, realtime_waits;
static int status_result, vblank_result, vblank_waits;
static int status_failures, vblank_failures, flip_failures, status_reads;
static bool show_on_vblank;
static uint32_t p_atomic_inc_return(uint32_t *v) { return ++*v; }
static VkResult semaphore_result;
static bool retire_during_semaphore;
static uint64_t semaphore_elapsed, show_at;
static uint64_t now_ns;
static int64_t shown;
static void mtx_lock(mtx_t *m) {}
static void mtx_unlock(mtx_t *m) {}
static int cnd_wait(void *c, mtx_t *m) { videoout_output.stop = true; return 0; }
static int u_cnd_monotonic_wait(void *c, mtx_t *m) { return cnd_wait(c,m); }
static int cnd_broadcast(void *c) { return 0; }
static int u_cnd_monotonic_broadcast(void *c) { return 0; }
static int cnd_timedwait(void *c, mtx_t *m, const struct timespec *t) {
    realtime_waits++; now_ns += 1000000; return 0;
}
static int u_cnd_monotonic_timedwait(void *c, mtx_t *m, const struct timespec *t) {
    mono_waits++; now_ns = (uint64_t)t->tv_sec * 1000000000 + t->tv_nsec;
    if (show_at && now_ns >= show_at) shown = videoout_output.flip_argument;
    return thrd_timedout;
}
static uint64_t os_time_get_nano(void) { return now_ns; }
static uint64_t os_time_get_absolute_timeout(uint64_t t) {
    return t > UINT64_MAX - now_ns ? UINT64_MAX : t + now_ns;
}
static int thrd_create(thrd_t *t, int (*fn)(void *), void *p) { return thrd_success; }
/* *_failures: that many calls fail (-2) before the call's *_result applies. */
static int sceVideoOutSubmitFlip(int h, int32_t b, uint32_t m, int64_t a) {
    flips++; if (flip_failures > 0) { flip_failures--; return -2; } return flip_result;
}
static int sceVideoOutGetFlipStatus(int h, uint64_t *s) {
    status_reads++;
    if (status_failures > 0) { status_failures--; return -2; }
    s[PS5_VIDEO_OUT_FLIP_STATUS_SHOWN_ARGUMENT] = shown; return status_result;
}
static int sceVideoOutWaitVblank(int h) {
    vblank_waits++; now_ns += 16666667;
    if (vblank_failures > 0) { vblank_failures--; return -2; }
    if (show_on_vblank && vblank_result == 0) shown = videoout_output.flip_argument;
    return vblank_result;
}
static VkResult wait_fence(int d, int n, const VkFence *f, int all, uint64_t t) {
    fence_waits++; return fence_result;
}
static const struct wsi_device device = { .WaitForFences = wait_fence };
static VkResult wsi_swapchain_wait_for_present_semaphore(struct wsi_swapchain *c, uint64_t id, uint64_t timeout) {
    now_ns += semaphore_elapsed;
    if (retire_during_semaphore) ((struct wsi_videoout_swapchain *)c)->retired = true;
    return semaphore_result;
}
'''

TESTS = r'''
static void reset(struct wsi_videoout_swapchain *chain) {
    memset(&videoout_output, 0, sizeof(videoout_output));
    memset(chain, 0, sizeof(*chain));
    chain->base.wsi = &device;
    chain->base.image_count = 3;
    videoout_output.set_count = 1;
    fence_result = VK_SUCCESS; flip_result = 0;
    flips = fence_waits = mono_waits = realtime_waits = 0;
    status_result = vblank_result = vblank_waits = 0;
    status_failures = vblank_failures = flip_failures = status_reads = 0; show_on_vblank = false;
    semaphore_result = VK_SUCCESS; semaphore_elapsed = show_at = 0; retire_during_semaphore = false;
    now_ns = 1000000000; shown = 0;
}
static void enqueue(struct wsi_videoout_swapchain *chain, unsigned buffer) {
    assert(videoout_swapchain_queue_present(&chain->base, buffer, 0, NULL) == VK_SUCCESS);
}
int main(int argc, char **argv) {
    struct wsi_videoout_swapchain chain;
    reset(&chain);
    if (!strcmp(argv[1], "fence-error")) {
        enqueue(&chain, 0); enqueue(&chain, 1);
        fence_result = VK_ERROR_DEVICE_LOST;
        videoout_flip_thread(NULL);
        assert(flips == 0);
        assert(chain.status == VK_ERROR_DEVICE_LOST);
        assert(chain.in_flight == 0 && videoout_output.queue_count == 0);
        assert(!videoout_output.buffer[0].pending && !videoout_output.buffer[1].pending);
        assert(videoout_output.flip_argument == 0);
    } else if (!strcmp(argv[1], "flip-error")) {
        enqueue(&chain, 0); enqueue(&chain, 1);
        flip_result = -1;
        videoout_flip_thread(NULL);
        /* Each attempt after the first waits one vblank; the second present is not flipped. */
        assert(flips == (int)VIDEOOUT_CALL_ATTEMPTS && vblank_waits == (int)VIDEOOUT_CALL_ATTEMPTS - 1);
        assert(chain.status == VK_ERROR_SURFACE_LOST_KHR);
        assert(chain.in_flight == 0 && videoout_output.queue_count == 0);
        assert(videoout_output.flip_argument == 0);
    } else if (!strcmp(argv[1], "propagate-error")) {
        chain.status = VK_ERROR_DEVICE_LOST;
        uint32_t index = UINT32_MAX;
        VkAcquireNextImageInfoKHR info = { .timeout = 0 };
        assert(videoout_swapchain_acquire_next_image(&chain.base, &info, &index) == VK_ERROR_DEVICE_LOST);
        assert(index == UINT32_MAX);
        assert(videoout_swapchain_queue_present(&chain.base, 0, 0, NULL) == VK_ERROR_DEVICE_LOST);
        assert(videoout_output.queue_count == 0);
    } else if (!strcmp(argv[1], "monotonic-timeout")) {
        for (unsigned i = 0; i < 3; ++i) videoout_output.buffer[i].held = true;
        uint32_t index = UINT32_MAX;
        VkAcquireNextImageInfoKHR info = { .timeout = 5000000 };
        assert(videoout_swapchain_acquire_next_image(&chain.base, &info, &index) == VK_TIMEOUT);
        assert(mono_waits == 1 && realtime_waits == 0);
        assert(now_ns == 1005000000);
    } else if (!strcmp(argv[1], "success")) {
        enqueue(&chain, 0); enqueue(&chain, 1);
        videoout_flip_thread(NULL);
        assert(flips == 2 && fence_waits == 2 && chain.status == VK_SUCCESS);
        assert(videoout_output.flip_argument == 2 && chain.in_flight == 0);
        shown = 2;
        uint32_t index = UINT32_MAX;
        VkAcquireNextImageInfoKHR info = { .timeout = 0 };
        assert(videoout_swapchain_acquire_next_image(&chain.base, &info, &index) == VK_SUCCESS);
        assert(index == 2); /* unused buffer, not the image on screen */
    } else if (!strcmp(argv[1], "retired")) {
        chain.retired = true;
        uint32_t index = UINT32_MAX;
        VkAcquireNextImageInfoKHR info = { .timeout = 0 };
        assert(videoout_swapchain_acquire_next_image(&chain.base, &info, &index) == VK_ERROR_OUT_OF_DATE_KHR);
        videoout_output.buffer[0].held = true; /* acquired before retirement */
        assert(videoout_swapchain_queue_present(&chain.base, 0, 42, NULL) == VK_SUCCESS);
        assert(!videoout_output.buffer[0].held && videoout_output.buffer[0].pending);
        videoout_flip_thread(NULL);
        assert(flips == 1 && chain.in_flight == 0);
    } else if (!strcmp(argv[1], "present-wait-display")) {
        assert(videoout_swapchain_queue_present(&chain.base, 0, 42, NULL) == VK_SUCCESS);
        /* GPU semaphore success alone is not presentation completion. */
        assert(videoout_swapchain_wait_for_present(&chain.base, 42, 0) == VK_TIMEOUT);
        videoout_flip_thread(NULL);
        assert(videoout_swapchain_wait_for_present(&chain.base, 42, 0) == VK_TIMEOUT);
        shown = 1;
        assert(videoout_swapchain_wait_for_present(&chain.base, 42, 0) == VK_SUCCESS);
        assert(now_ns == 1000000000 && mono_waits == 0 && vblank_waits == 0);
    } else if (!strcmp(argv[1], "present-wait-time-budget")) {
        assert(videoout_swapchain_queue_present(&chain.base, 0, 42, NULL) == VK_SUCCESS);
        videoout_flip_thread(NULL);
        semaphore_elapsed = 4000000;
        assert(videoout_swapchain_wait_for_present(&chain.base, 42, 5000000) == VK_TIMEOUT);
        assert(now_ns == 1005000000 && vblank_waits == 0);
    } else if (!strcmp(argv[1], "present-wait-delayed-display")) {
        assert(videoout_swapchain_queue_present(&chain.base, 0, 42, NULL) == VK_SUCCESS);
        videoout_flip_thread(NULL); show_at = now_ns + 2000000;
        assert(videoout_swapchain_wait_for_present(&chain.base, 42, 5000000) == VK_SUCCESS);
        assert(now_ns == show_at);
    } else if (!strcmp(argv[1], "present-wait-error")) {
        chain.status = VK_ERROR_SURFACE_LOST_KHR;
        assert(videoout_swapchain_wait_for_present(&chain.base, 1, 0) == VK_ERROR_SURFACE_LOST_KHR);
    } else if (!strcmp(argv[1], "present-wait-retired")) {
        assert(videoout_swapchain_queue_present(&chain.base, 0, 42, NULL) == VK_SUCCESS);
        videoout_flip_thread(NULL);
        /* Valid call on a live chain; recreation races the GPU-side wait. */
        retire_during_semaphore = true;
        show_at = now_ns + 2000000;
        assert(videoout_swapchain_wait_for_present(&chain.base, 42, 5000000) == VK_SUCCESS);
        assert(now_ns == show_at && chain.completed_present_id == 42);
        /* A result observed after retirement remains complete. */
        assert(videoout_swapchain_wait_for_present(&chain.base, 42, 0) == VK_SUCCESS);
    } else if (!strcmp(argv[1], "present-wait-semaphore-error")) {
        semaphore_result = VK_ERROR_DEVICE_LOST;
        assert(videoout_swapchain_wait_for_present(&chain.base, 1, 5000000) == VK_ERROR_DEVICE_LOST);
        assert(mono_waits == 0 && vblank_waits == 0);
    } else if (!strcmp(argv[1], "present-history-reuse")) {
        assert(videoout_swapchain_queue_present(&chain.base, 0, 42, NULL) == VK_SUCCESS);
        assert(videoout_swapchain_queue_present(&chain.base, 1, 43, NULL) == VK_SUCCESS);
        videoout_flip_thread(NULL); shown = 2;
        videoout_output.buffer[2].held = true;
        uint32_t index = UINT32_MAX;
        VkAcquireNextImageInfoKHR info = {.timeout = 0};
        assert(videoout_swapchain_acquire_next_image(&chain.base, &info, &index) == VK_SUCCESS);
        assert(index == 0);
        assert(videoout_swapchain_queue_present(&chain.base, index, 44, NULL) == VK_SUCCESS);
        videoout_flip_thread(NULL);
        assert(videoout_swapchain_wait_for_present(&chain.base, 42, 0) == VK_SUCCESS);
        assert(videoout_swapchain_wait_for_present(&chain.base, 44, 0) == VK_TIMEOUT);
    } else if (!strcmp(argv[1], "present-chain-isolation")) {
        struct wsi_videoout_swapchain other = chain; other.first = 5;
        videoout_output.set_count = 2;
        assert(videoout_swapchain_queue_present(&chain.base, 0, 42, NULL) == VK_SUCCESS);
        assert(videoout_swapchain_queue_present(&other.base, 0, 7, NULL) == VK_SUCCESS);
        videoout_flip_thread(NULL); shown = 1;
        assert(videoout_swapchain_wait_for_present(&chain.base, 42, 0) == VK_SUCCESS);
        assert(videoout_swapchain_wait_for_present(&other.base, 7, 0) == VK_TIMEOUT);
    } else if (!strcmp(argv[1], "finite-vblank-timeout")) {
        videoout_output.flip_argument = 3;
        for (unsigned i = 0; i < 3; i++) videoout_output.buffer[i].argument = i + 1;
        uint32_t index = UINT32_MAX;
        VkAcquireNextImageInfoKHR info = {.timeout = 100000};
        assert(videoout_swapchain_acquire_next_image(&chain.base, &info, &index) == VK_TIMEOUT);
        assert(now_ns == 1000100000 && vblank_waits == 0);
    } else if (!strcmp(argv[1], "status-error")) {
        videoout_output.flip_argument = 1; status_result = -1;
        uint32_t index = UINT32_MAX;
        VkAcquireNextImageInfoKHR info = {.timeout = 0};
        assert(videoout_swapchain_acquire_next_image(&chain.base, &info, &index) == VK_ERROR_SURFACE_LOST_KHR);
        assert(index == UINT32_MAX && status_reads == (int)VIDEOOUT_CALL_ATTEMPTS);
    } else if (!strcmp(argv[1], "status-transient")) {
        /* Two failed reads, then the third succeeds: the chain lives on. */
        enqueue(&chain, 0); videoout_flip_thread(NULL); shown = 1;
        status_failures = VIDEOOUT_CALL_ATTEMPTS - 1;
        uint32_t index = UINT32_MAX;
        VkAcquireNextImageInfoKHR info = {.timeout = 0};
        assert(videoout_swapchain_acquire_next_image(&chain.base, &info, &index) == VK_SUCCESS);
        assert(chain.status == VK_SUCCESS && index == 1 && status_reads == (int)VIDEOOUT_CALL_ATTEMPTS);
    } else if (!strcmp(argv[1], "flip-transient")) {
        /* A refused flip waits a vblank and is submitted again with the same argument. */
        enqueue(&chain, 0); enqueue(&chain, 1);
        flip_failures = VIDEOOUT_CALL_ATTEMPTS - 1;
        videoout_flip_thread(NULL);
        assert(chain.status == VK_SUCCESS);
        assert(flips == (int)VIDEOOUT_CALL_ATTEMPTS + 1 && vblank_waits == (int)VIDEOOUT_CALL_ATTEMPTS - 1);
        assert(videoout_output.flip_argument == 2 && videoout_output.buffer[0].argument == 1);
        assert(videoout_output.buffer[1].argument == 2 && chain.in_flight == 0);
    } else if (!strcmp(argv[1], "vblank-transient")) {
        /* Every buffer waits for a flip not yet shown; the vblank wait fails
         * twice, then a vblank comes and shows them. */
        videoout_output.flip_argument = 3;
        for (unsigned i = 0; i < 3; i++) videoout_output.buffer[i].argument = i + 1;
        vblank_failures = VIDEOOUT_CALL_ATTEMPTS - 1; show_on_vblank = true;
        uint32_t index = UINT32_MAX;
        VkAcquireNextImageInfoKHR info = {.timeout = UINT64_MAX};
        assert(videoout_swapchain_acquire_next_image(&chain.base, &info, &index) == VK_SUCCESS);
        assert(chain.status == VK_SUCCESS && index == 0 && vblank_waits == (int)VIDEOOUT_CALL_ATTEMPTS);
    } else if (!strcmp(argv[1], "vblank-error")) {
        videoout_output.flip_argument = 3; vblank_result = -1;
        for (unsigned i = 0; i < 3; i++) videoout_output.buffer[i].argument = i + 1;
        uint32_t index = UINT32_MAX;
        VkAcquireNextImageInfoKHR info = {.timeout = UINT64_MAX};
        assert(videoout_swapchain_acquire_next_image(&chain.base, &info, &index) == VK_ERROR_SURFACE_LOST_KHR);
        assert(vblank_waits == (int)VIDEOOUT_CALL_ATTEMPTS && index == UINT32_MAX);
    } else if (!strcmp(argv[1], "all-buffer-sets")) {
        struct wsi_videoout_swapchain chains[3];
        videoout_output.set_count = 3;
        for (unsigned i = 0; i < 3; i++) {
            chains[i] = chain; chains[i].first = i * 5; chains[i].base.image_count = 5;
            for (unsigned j = 0; j < 5; j++) enqueue(&chains[i], j);
        }
        assert(videoout_output.queue_count == 15);
        videoout_flip_thread(NULL);
        assert(flips == 15 && videoout_output.queue_count == 0);
        for (unsigned i = 0; i < 3; i++) assert(chains[i].in_flight == 0);
    } else { assert(false); }
    puts(argv[1]);
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "src/vulkan/wsi/wsi_common_videoout.c")
    args = parser.parse_args()
    source = args.source.read_text()
    helpers = "\n".join(function(source, name) for name in
        ("videoout_report_failure", "videoout_update_present_id_locked", "videoout_wait_locked") if "\n" + name + "(" in source)
    functions = "\n".join(function(source, name) for name in (
        "videoout_shown_argument_locked", "videoout_flip_thread",
        "videoout_free_buffer_locked", "videoout_swapchain_acquire_next_image",
        "videoout_swapchain_queue_present", "videoout_swapchain_wait_for_present"))
    capacity = re.search(r"struct wsi_videoout_present queue\[([^\]]+)\]", source)[1]
    failed = []
    with tempfile.TemporaryDirectory(prefix="belladonna-videoout-") as temp:
        c = Path(temp) / "test.c"
        exe = Path(temp) / "test"
        c.write_text(PREAMBLE.replace("QUEUE_CAPACITY", capacity) + helpers + functions + TESTS)
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra",
                        "-Wno-unused-parameter", "-Wno-unused-function",
                        "-fsanitize=address,undefined", "-g", str(c), "-o", str(exe)], check=True)
        for case in ("fence-error", "flip-error", "propagate-error", "monotonic-timeout", "success", "retired",
                     "present-wait-display", "present-wait-time-budget", "present-wait-delayed-display",
                     "present-wait-error", "present-wait-retired", "present-wait-semaphore-error", "present-history-reuse",
                     "present-chain-isolation", "finite-vblank-timeout", "status-error", "status-transient", "flip-transient", "vblank-transient",
                     "vblank-error", "all-buffer-sets"):
            try:
                result = subprocess.run([str(exe), case], capture_output=True, text=True, timeout=3)
            except subprocess.TimeoutExpired:
                failed.append(case)
                print(f"{case}: FAIL (did not return within 3 seconds)")
                continue
            print(f"{case}: {'PASS' if result.returncode == 0 else 'FAIL'}")
            if result.returncode:
                failed.append(case)
                print(result.stderr.strip())
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
