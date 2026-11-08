#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise production VideoOut swapchain creation/destruction with fault injection."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile
from test_videoout import ROOT, function

PREAMBLE = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define VIDEOOUT_BUFFERS 5
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
#define MAX2(a,b) ((a) > (b) ? (a) : (b))
#define VK_SUCCESS 0
#define VK_ERROR_INITIALIZATION_FAILED -3
#define VK_ERROR_OUT_OF_DATE_KHR -1000001004
#define VK_ERROR_OUT_OF_HOST_MEMORY -1
#define VK_ERROR_NATIVE_WINDOW_IN_USE_KHR -1000000001
#define VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR 1
#define VK_SYSTEM_ALLOCATION_SCOPE_OBJECT 1
#define VK_PRESENT_MODE_FIFO_KHR 2
#define WSI_IMAGE_TYPE_VIDEOOUT 1
#define VK_NULL_HANDLE 0
#define thrd_success 0
typedef int VkResult;
typedef int VkDevice;
typedef int VkPresentRegionKHR;
typedef int VkFence;
typedef int VkAllocationCallbacks;
typedef struct { int displayMode; } VkIcdSurfaceDisplay;
typedef VkIcdSurfaceDisplay VkIcdSurfaceBase;
typedef struct { uint32_t width, height; } VkExtent2D;
struct wsi_swapchain;
typedef struct {
    int sType;
    VkExtent2D imageExtent;
    uint32_t minImageCount;
    struct wsi_swapchain *oldSwapchain;
} VkSwapchainCreateInfoKHR;
struct wsi_device { bool GetMemoryHostPointerPropertiesEXT; };
struct wsi_image { bool acquired; int image; };
struct wsi_swapchain {
    uint32_t image_count;
    int image_info, present_mode;
    VkFence fences[5];
    VkResult (*destroy)(struct wsi_swapchain *, const VkAllocationCallbacks *);
    void (*get_wsi_image)(void), (*acquire_next_image)(void), (*release_images)(void);
    VkResult (*queue_present)(struct wsi_swapchain *, uint32_t, uint64_t, const VkPresentRegionKHR *);
    void (*wait_for_present)(void);
};
struct wsi_videoout_size { VkExtent2D extent; };
struct wsi_videoout_mode { const struct wsi_videoout_size *size; bool high_frame_rate; };
struct wsi_videoout_set { int unused; };
struct wsi_videoout_swapchain {
    struct wsi_swapchain base;
    const struct wsi_videoout_set *set;
    uint32_t first, in_flight;
    bool retired;
    VkResult status;
    struct wsi_image images[];
};
struct wsi_videoout_present {
    struct wsi_videoout_swapchain *chain;
    uint32_t buffer;
    VkFence fence;
    uint64_t present_id;
};
struct wsi_videoout_output {
    int lock, changed;
    bool high_mode_offered;
    struct wsi_videoout_swapchain *current;
    struct wsi_videoout_set sets[3];
    struct { bool held, pending; } buffer[15];
    bool thread_started;
    int thread;
    uint32_t queue_head, queue_count;
    struct wsi_videoout_present queue[15];
};
struct wsi_videoout_image_params { struct { int image_type; } base; };
static struct wsi_videoout_output videoout_output;
static const struct wsi_videoout_size test_size = {{1920, 1080}};
static struct wsi_videoout_mode test_mode = {&test_size, false};
static int fail_alloc, fail_init, fail_image = -1, fail_register;
static int allocs, frees, finishes, created, destroyed, waits;
static bool image_destroyed[16];
static struct wsi_videoout_swapchain *old_chain;
static void mtx_lock(int *m) { assert(!*m); *m = 1; }
static void mtx_unlock(int *m) { assert(*m); *m = 0; }
static int u_cnd_monotonic_broadcast(int *c) { return 0; }
static int u_cnd_monotonic_wait(int *c, int *m) {
    assert(*m); waits++; old_chain->in_flight = 0; return 0;
}
static const struct wsi_videoout_mode *videoout_mode_from_handle(int h) { return &test_mode; }
static void videoout_settle_modes(void) {}
static struct wsi_swapchain *wsi_swapchain_from_handle(struct wsi_swapchain *p) { return p; }
static VkResult videoout_register_locked(const struct wsi_videoout_size *s,
                                         const struct wsi_videoout_set **set) {
    assert(videoout_output.lock);
    *set = &videoout_output.sets[1];
    return fail_register ? VK_ERROR_INITIALIZATION_FAILED : VK_SUCCESS;
}
static void *vk_zalloc(const VkAllocationCallbacks *a, size_t n, int align, int scope) {
    if (fail_alloc) return NULL;
    allocs++; return calloc(1, n);
}
static void vk_free(const VkAllocationCallbacks *a, void *p) { frees++; free(p); }
static VkResult wsi_swapchain_init(struct wsi_device *w, struct wsi_swapchain *c,
    VkDevice d, const VkSwapchainCreateInfoKHR *i, const void *p, const VkAllocationCallbacks *a) {
    return fail_init ? VK_ERROR_INITIALIZATION_FAILED : VK_SUCCESS;
}
static void wsi_swapchain_finish(struct wsi_swapchain *c) { finishes++; }
static VkResult wsi_create_image(struct wsi_swapchain *c, const void *info, struct wsi_image *image) {
    int index = created++;
    if (index == fail_image) return VK_ERROR_OUT_OF_HOST_MEMORY;
    image->image = index + 1;
    return VK_SUCCESS;
}
static void wsi_destroy_image(struct wsi_swapchain *c, struct wsi_image *image) {
    assert(image->image && !image_destroyed[image->image]);
    image_destroyed[image->image] = true; destroyed++;
}
static void videoout_swapchain_get_wsi_image(void) {}
static void videoout_swapchain_acquire_next_image(void) {}
static void videoout_swapchain_release_images(void) {}
static int videoout_flip_thread(void *data) { return 0; }
static int thrd_create(int *thread, int (*func)(void *), void *data) { return thrd_success; }
static void videoout_swapchain_wait_for_present(void) {}
'''

TESTS = r'''
int main(int argc, char **argv) {
    assert(argc == 2);
    old_chain = calloc(1, sizeof(*old_chain) + 3 * sizeof(struct wsi_image));
    old_chain->base.image_count = 3;
    old_chain->first = 5; /* replacement reuses the same registered size set */
    old_chain->images[0] = (struct wsi_image){.image = 10, .acquired = true};
    old_chain->images[1].image = 11;
    old_chain->images[2].image = 12;
    videoout_output.current = old_chain;
    videoout_output.buffer[5].held = true;
    VkIcdSurfaceBase surface = {0};
    struct wsi_device device = {.GetMemoryHostPointerPropertiesEXT = true};
    VkSwapchainCreateInfoKHR info = {
        .sType = VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR,
        .imageExtent = {1920, 1080}, .minImageCount = 3, .oldSwapchain = &old_chain->base,
    };
    VkResult expected = VK_ERROR_INITIALIZATION_FAILED;
    int expected_created = 0, expected_destroyed = 0, expected_finishes = 0;
    bool has_old = true;
    if (!strcmp(argv[1], "extent-failure")) info.imageExtent.width = 1;
    else if (!strcmp(argv[1], "host-pointer-failure")) device.GetMemoryHostPointerPropertiesEXT = false;
    else if (!strcmp(argv[1], "mode-failure")) test_mode.high_frame_rate = true;
    else if (!strcmp(argv[1], "register-failure")) fail_register = 1;
    else if (!strcmp(argv[1], "allocate-failure") || !strcmp(argv[1], "drain-failed-replacement") ||
               !strcmp(argv[1], "failed-replacement-present") || !strcmp(argv[1], "failed-replacement-retry")) {
        fail_alloc = 1; expected = VK_ERROR_OUT_OF_HOST_MEMORY;
        if (!strcmp(argv[1], "drain-failed-replacement")) old_chain->in_flight = 1;
    } else if (!strcmp(argv[1], "init-failure")) fail_init = 1;
    else if (!strncmp(argv[1], "image-failure-", 14)) {
        fail_image = argv[1][14] - '0'; assert(fail_image >= 0 && fail_image < 3);
        expected = VK_ERROR_OUT_OF_HOST_MEMORY;
        expected_created = fail_image + 1; expected_destroyed = fail_image; expected_finishes = 1;
    } else if (!strcmp(argv[1], "no-old-failure")) {
        info.oldSwapchain = NULL; has_old = false; expected = VK_ERROR_NATIVE_WINDOW_IN_USE_KHR;
    } else if (!strcmp(argv[1], "success") || !strcmp(argv[1], "successful-replacement-present")) {
        expected = VK_SUCCESS; expected_created = 3;
    } else assert(false);
    struct wsi_swapchain *replacement = NULL;
    assert(videoout_surface_create_swapchain(&surface, 0, &device, &info, NULL, &replacement) == expected);
    assert(old_chain->retired == has_old);
    assert(videoout_output.buffer[5].held && old_chain->images[0].acquired);
    assert(created == expected_created && destroyed == expected_destroyed && finishes == expected_finishes);
    if (expected != VK_SUCCESS) {
        assert(!replacement && videoout_output.current == old_chain && allocs == frees);
    } else {
        assert(replacement && videoout_output.current == (struct wsi_videoout_swapchain *)replacement);
        assert(!videoout_output.current->retired && replacement->image_count == 3);
        assert(videoout_output.current->first == 5);
    }
    if (!strcmp(argv[1], "failed-replacement-retry")) {
        fail_alloc = 0;
        info.oldSwapchain = NULL;
        assert(videoout_surface_create_swapchain(&surface, 0, &device, &info, NULL, &replacement) == VK_SUCCESS);
        assert(old_chain->retired && old_chain->images[0].acquired && videoout_output.buffer[5].held);
        assert(videoout_output.current == (struct wsi_videoout_swapchain *)replacement);
        assert(!videoout_output.current->retired);
    }
    if (!strcmp(argv[1], "successful-replacement-present") ||
        !strcmp(argv[1], "failed-replacement-present") || !strcmp(argv[1], "failed-replacement-retry")) {
        assert(videoout_swapchain_queue_present(&old_chain->base, 0, 42, NULL) == VK_SUCCESS);
        assert(!videoout_output.buffer[5].held && videoout_output.buffer[5].pending);
        assert(videoout_output.queue_count == 1 && old_chain->in_flight == 1);
        assert(videoout_output.queue[0].chain == old_chain && videoout_output.queue[0].present_id == 42);
        /* Common WSI clears acquired state after the backend present returns. */
        old_chain->images[0].acquired = false;
    }
    int pending = old_chain->in_flight;
    assert(videoout_swapchain_destroy(&old_chain->base, NULL) == VK_SUCCESS);
    assert(waits == pending && !videoout_output.buffer[5].held);
    assert(destroyed == expected_destroyed + 3 && finishes == expected_finishes + 1);
    assert(videoout_output.current == (struct wsi_videoout_swapchain *)replacement);
    if (replacement) assert(replacement->destroy(replacement, NULL) == VK_SUCCESS);
    assert(videoout_output.current == NULL && allocs + 1 == frees);
    puts(argv[1]);
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "src/vulkan/wsi/wsi_common_videoout.c")
    args = parser.parse_args()
    source = args.source.read_text()
    bodies = "\n".join(function(source, name) for name in
                       ("videoout_swapchain_destroy", "videoout_swapchain_queue_present", "videoout_surface_create_swapchain"))
    failed = []
    with tempfile.TemporaryDirectory(prefix="belladonna-videoout-creation-") as temp:
        c, exe = Path(temp) / "test.c", Path(temp) / "test"
        c.write_text(PREAMBLE + bodies + TESTS)
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra",
                        "-Wno-unused-parameter", "-fsanitize=address,undefined", "-g",
                        str(c), "-o", str(exe)], check=True)
        for case in ("extent-failure", "host-pointer-failure", "mode-failure", "register-failure",
                     "allocate-failure", "init-failure", "image-failure-0", "image-failure-1",
                     "image-failure-2", "no-old-failure", "success", "drain-failed-replacement", "successful-replacement-present",
                     "failed-replacement-present", "failed-replacement-retry"):
            result = subprocess.run([str(exe), case], capture_output=True, text=True, timeout=3)
            print(f"{case}: {'PASS' if result.returncode == 0 else 'FAIL'}")
            if result.returncode:
                failed.append(case)
                print(result.stderr.strip())
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
