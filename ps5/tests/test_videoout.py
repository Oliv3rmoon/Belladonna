#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile production VideoOut control flow with deterministic platform failures.

Only platform calls and minimal Vulkan types are replaced. No GPU rendering or
console timing is simulated. --source accepts an old source for negative controls.
"""
import argparse
import os
from pathlib import Path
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
#define PS5_VIDEO_OUT_FLIP_VSYNC 1
#define PS5_VIDEO_OUT_FLIP_STATUS_WORDS 16
#define PS5_VIDEO_OUT_FLIP_STATUS_SHOWN_ARGUMENT 3
#define VK_SUCCESS 0
#define VK_NOT_READY 1
#define VK_TIMEOUT 2
#define VK_ERROR_DEVICE_LOST -4
#define VK_ERROR_SURFACE_LOST_KHR -1000000000
#define VK_ERROR_OUT_OF_DATE_KHR -1000001004
#define VK_ERROR_OUT_OF_HOST_MEMORY -1
#define VK_TRUE 1
#define thrd_success 0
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
};
struct wsi_videoout_present {
    struct wsi_videoout_swapchain *chain;
    uint32_t buffer;
    VkFence fence;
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
    struct wsi_videoout_present queue[10];
    uint32_t queue_head, queue_count;
};
static struct wsi_videoout_output videoout_output;
static VkResult fence_result;
static int flip_result, flips, fence_waits, mono_waits, realtime_waits;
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
    mono_waits++; now_ns = (uint64_t)t->tv_sec * 1000000000 + t->tv_nsec; return 0;
}
static uint64_t os_time_get_nano(void) { return now_ns; }
static uint64_t os_time_get_absolute_timeout(uint64_t t) {
    return t > UINT64_MAX - now_ns ? UINT64_MAX : t + now_ns;
}
static int thrd_create(thrd_t *t, int (*fn)(void *), void *p) { return thrd_success; }
static int sceVideoOutSubmitFlip(int h, int32_t b, uint32_t m, int64_t a) {
    flips++; return flip_result;
}
static int sceVideoOutGetFlipStatus(int h, uint64_t *s) {
    s[PS5_VIDEO_OUT_FLIP_STATUS_SHOWN_ARGUMENT] = shown; return 0;
}
static int sceVideoOutWaitVblank(int h) { now_ns += 1000000; return 0; }
static VkResult wait_fence(int d, int n, const VkFence *f, int all, uint64_t t) {
    fence_waits++; return fence_result;
}
static const struct wsi_device device = { .WaitForFences = wait_fence };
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
        assert(flips == 1);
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
        assert(videoout_swapchain_queue_present(&chain.base, 0, 0, NULL) == VK_ERROR_OUT_OF_DATE_KHR);
    } else { assert(false); }
    puts(argv[1]);
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "src/vulkan/wsi/wsi_common_videoout.c")
    args = parser.parse_args()
    source = args.source.read_text()
    functions = "\n".join(function(source, name) for name in (
        "videoout_shown_argument_locked", "videoout_flip_thread",
        "videoout_free_buffer_locked", "videoout_swapchain_acquire_next_image",
        "videoout_swapchain_queue_present"))
    failed = []
    with tempfile.TemporaryDirectory(prefix="belladonna-videoout-") as temp:
        c = Path(temp) / "test.c"
        exe = Path(temp) / "test"
        c.write_text(PREAMBLE + functions + TESTS)
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra",
                        "-Wno-unused-parameter", "-Wno-unused-function",
                        "-fsanitize=address,undefined", "-g", str(c), "-o", str(exe)], check=True)
        for case in ("fence-error", "flip-error", "propagate-error", "monotonic-timeout", "success", "retired"):
            result = subprocess.run([str(exe), case], capture_output=True, text=True)
            print(f"{case}: {'PASS' if result.returncode == 0 else 'FAIL'}")
            if result.returncode:
                failed.append(case)
                print(result.stderr.strip())
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
