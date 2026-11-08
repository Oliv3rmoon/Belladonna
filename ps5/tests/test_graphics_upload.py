#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise production upload allocation and geometry draw sizing without a GPU.

The allocation stub models BO replacement, so UINT32 boundary tests require no
large allocations. --source-root/--only reproduce the old arithmetic defects.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source-root', type=Path, default=Path(__file__).resolve().parents[2])
parser.add_argument('--only', choices=['all', 'upload-size', 'upload-offset'], default='all')
args = parser.parse_args()
text = (args.source_root / 'src/amd/vulkan/radv_cmd_buffer.c').read_text()


def function(name):
    match = re.search(r'(?:static )?(?:bool|uint64_t)\n' + name + r'\(', text)
    if not match:
        raise RuntimeError('Missing production function ' + name)
    start = text.index('{', match.start())
    end, depth = start + 1, 1
    while depth:
        depth += (text[end] == '{') - (text[end] == '}')
        end += 1
    return text[match.start():end] + '\n'


source = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "util/u_math.h"
#include "compiler/shader_enums.h"
#define VK_ERROR_OUT_OF_DEVICE_MEMORY -2
#define GFX10 10
struct radeon_info { unsigned gfx_level; };
struct radv_physical_device { struct radeon_info info; };
struct radv_device { struct radv_physical_device pdev; };
struct radv_cmd_buffer {
 struct { unsigned offset; uint64_t size; uint8_t *map; void *upload_bo; } upload;
 int vk;
};
static struct radv_device device = { .pdev.info.gfx_level = GFX10 };
static uint8_t storage[256];
static unsigned resized;
static bool fail_resize;
static struct radv_device *radv_cmd_buffer_device(struct radv_cmd_buffer *c) { (void)c; return &device; }
static const struct radv_physical_device *radv_device_physical(struct radv_device *d) { return &d->pdev; }
static void vk_command_buffer_set_error(int *vk, int error) { if (!*vk) *vk = error; }
static uint64_t radv_buffer_get_va(void *bo) { (void)bo; return 0x200000000ull; }
static bool radv_cmd_buffer_resize_upload_buf(struct radv_cmd_buffer *c, uint64_t size) {
 resized++;
 if (fail_resize) { vk_command_buffer_set_error(&c->vk, VK_ERROR_OUT_OF_DEVICE_MEMORY); return false; }
 c->upload.size = size; c->upload.offset = 0; c->upload.map = storage; return true;
}
'''
source += function('radv_cmd_buffer_upload_alloc_aligned')
source += function('radv_gs_compute_upload')
if args.only == 'all':
    source += r'''
enum poly_gs_shape { POLY_GS_SHAPE_DYNAMIC_INDEXED, POLY_GS_SHAPE_STATIC_INDEXED,
 POLY_GS_SHAPE_STATIC_PER_PRIM, POLY_GS_SHAPE_STATIC_PER_INSTANCE };
struct radv_gs_compute_pipeline {
 uint64_t vs_outputs;
 struct { enum poly_gs_shape shape; uint32_t count_words, max_indices; } info;
};
'''
    source += function('radv_gs_compute_direct_draw_fits')
source += 'int main(void) {\n'
if args.only in ('all', 'upload-size'):
    source += r'''
 struct radv_cmd_buffer c = {.upload = {.size = sizeof(storage), .map = storage}};
 uint32_t data = 0x12345678;
 assert(radv_gs_compute_upload(&c, sizeof(data), &data, NULL) == 0x200000000ull);
 assert(!memcmp(storage, &data, sizeof(data)) && c.upload.offset == 4);
 /* A 4GiB VS output allocation used to narrow to zero and allocate four bytes. */
 c.upload.offset = 0; resized = 0;
 assert(!radv_gs_compute_upload(&c, UINT64_C(1) << 32, NULL, NULL));
 assert(c.vk == VK_ERROR_OUT_OF_DEVICE_MEMORY && !resized && c.upload.offset == 0);
 c.vk = 0;
 assert(!radv_gs_compute_upload(&c, UINT32_MAX, NULL, NULL));
 assert(c.vk == VK_ERROR_OUT_OF_DEVICE_MEMORY && !resized);
 c.vk = 0;
 assert(!radv_gs_compute_upload(&c, UINT64_MAX, NULL, NULL));
 assert(c.vk == VK_ERROR_OUT_OF_DEVICE_MEMORY && !resized);
 /* A zero-byte request still returns a valid initialized sentinel allocation. */
 c.vk = 0; memset(storage, 0xff, sizeof(storage));
 assert(radv_gs_compute_upload(&c, 0, NULL, NULL));
 assert(!c.vk && c.upload.offset == 4 && !storage[0] && !storage[3]);
'''
if args.only in ('all', 'upload-offset'):
    source += r'''
 {
 struct radv_cmd_buffer c = {.upload = {.size = UINT32_MAX, .map = storage}};
 unsigned offset = 99;
 /* Addition must not reuse the old BO when remaining room is insufficient. */
 c.upload.offset = UINT32_MAX - 127; resized = 0;
 assert(radv_cmd_buffer_upload_alloc_aligned(&c, 256, 0, &offset, NULL));
 assert(resized == 1 && offset == 0 && c.upload.offset == 256);
 /* Explicit alignment at the end of the 32-bit window must not wrap to zero. */
 c.upload.size = UINT32_MAX; c.upload.offset = UINT32_MAX - 3; resized = 0;
 assert(radv_cmd_buffer_upload_alloc_aligned(&c, 4, 256, &offset, NULL));
 assert(resized == 1 && offset == 0 && c.upload.offset == 4);
 /* Scalar cache-line alignment has the same boundary condition. */
 c.upload.size = UINT32_MAX; c.upload.offset = UINT32_MAX - 3; resized = 0;
 assert(radv_cmd_buffer_upload_alloc_aligned(&c, 8, 0, &offset, NULL));
 assert(resized == 1 && offset == 0 && c.upload.offset == 8);
 /* A BO larger than 4GiB still cannot represent a wrapped upload offset. */
 c.upload.size = UINT64_C(1) << 33; c.upload.offset = UINT32_MAX - 127; resized = 0;
 assert(radv_cmd_buffer_upload_alloc_aligned(&c, 256, 0, &offset, NULL));
 assert(resized == 1 && offset == 0);
 c.upload.size = UINT32_MAX; c.upload.offset = UINT32_MAX - 127;
 fail_resize = true; resized = 0; offset = 99;
 assert(!radv_cmd_buffer_upload_alloc_aligned(&c, 256, 0, &offset, NULL));
 assert(resized == 1 && offset == 99 && c.vk == VK_ERROR_OUT_OF_DEVICE_MEMORY);
 fail_resize = false;
 c.vk = 0; c.upload.size = 256; c.upload.offset = 4; resized = 0;
 assert(radv_cmd_buffer_upload_alloc_aligned(&c, 32, 16, &offset, NULL));
 assert(!resized && offset == 16 && c.upload.offset == 48);
 }
'''
if args.only == 'all':
    source += r'''
 struct radv_gs_compute_pipeline g = {.vs_outputs = 1, .info = {
  .shape = POLY_GS_SHAPE_STATIC_PER_PRIM, .count_words = 1, .max_indices = 3}};
 assert(radv_gs_compute_direct_draw_fits(&g, MESA_PRIM_TRIANGLES, 300, 2));
 assert(!radv_gs_compute_direct_draw_fits(&g, MESA_PRIM_POINTS, 65536, 4096));
 assert(!radv_gs_compute_direct_draw_fits(&g, MESA_PRIM_POINTS, UINT32_MAX, 1));
 /* Counts must stay representable even for an empty VS output mask. */
 g.vs_outputs = 0; g.info.count_words = 0;
 assert(!radv_gs_compute_direct_draw_fits(&g, MESA_PRIM_POINTS, 65536, 65536));
 g.info.count_words = 4;
 assert(!radv_gs_compute_direct_draw_fits(&g, MESA_PRIM_POINTS, 65536, 4096));
 g.info.count_words = 0; g.info.shape = POLY_GS_SHAPE_DYNAMIC_INDEXED;
 assert(!radv_gs_compute_direct_draw_fits(&g, MESA_PRIM_POINTS, 65536, 8192));
 g.info.shape = POLY_GS_SHAPE_STATIC_PER_INSTANCE; g.info.max_indices = 1024;
 assert(!radv_gs_compute_direct_draw_fits(&g, MESA_PRIM_POINTS, 1u << 23, 1));
 /* Large but representable products must remain supported. */
 g.vs_outputs = 1; g.info.shape = POLY_GS_SHAPE_STATIC_PER_PRIM; g.info.max_indices = 3;
 assert(radv_gs_compute_direct_draw_fits(&g, MESA_PRIM_POINTS, 65536, 4095));
'''
source += 'puts("PASS: graphics upload size, offset/alignment and GS direct-draw overflow boundaries");\n}\n'
with tempfile.TemporaryDirectory(prefix='belladonna-graphics-upload-') as tmp:
    src, exe = Path(tmp) / 'test.c', Path(tmp) / 'test'
    src.write_text(source)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra',
                    '-Wno-unused-function', '-fsanitize=address,undefined',
                    *(['-DHAVE_ENDIAN_H'] if sys.platform.startswith('linux') else []),
                    '-DHAVE___BUILTIN_CLZ', '-I' + str(args.source_root / 'src'),
                    '-I' + str(args.source_root / 'include'),
                    str(src), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
