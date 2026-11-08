#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run production geometry setup OpenCL arithmetic as C with a bounded mock heap."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source-root', type=Path, default=Path(__file__).resolve().parents[2])
args = parser.parse_args()
text = (args.source_root / 'src/amd/vulkan/cl/radv_gs_compute.cl').read_text()
start = text.index('void\nradv_gs_compute_setup(')
end, depth = text.index('{', start) + 1, 1
while depth:
    depth += (text[end] == '{') - (text[end] == '}')
    end += 1
source = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
typedef unsigned int uint;
typedef unsigned char uchar;
#include "compiler/libcl/libcl.h"
#undef PACKED
#define PACKED __attribute__((packed))
#undef DEVICE
#define DEVICE(t) t *
#define global
#define max MAX2
#include "poly/geometry.h"
#include "amd/vulkan/radv_gs_compute_abi.h"
static unsigned allocations;
static bool heap_overflowed(struct poly_heap *heap) { return heap->bottom > heap->size; }
static bool heap_alloc(struct poly_heap *heap, uint64_t size, unsigned *offset) {
 allocations++;
 if (size > heap->size || heap->bottom > heap->size - size) {
  heap->bottom = heap->size + 16; return false;
 }
 *offset = heap->bottom; heap->bottom += size; return true;
}
'''
source += text[start:end] + '\n'
source += r'''
int main(void) {
 unsigned char bytes[16384] = {0};
 uint32_t sink[64] = {0}, draw[5] = {1u << 30, 1u << 31, 0, 0, 0};
 struct poly_heap heap = {.base = bytes, .size = sizeof(bytes)};
 struct poly_vertex_params vp = {0};
 struct poly_geometry_params gp = {.count_buffer_stride = 8};
 struct radv_gs_compute_draw block = {
  .vertex_params = &vp, .geometry_params = &gp, .ro_sink = (uint64_t)(uintptr_t)sink};
 struct radv_gs_compute_setup setup = {.draw = draw, .block = &block, .heap = &heap,
  .prim = MESA_PRIM_POINTS, .shape = POLY_GS_SHAPE_DYNAMIC_INDEXED, .max_indices = 8, .vs_outputs = 1};
 /* Old products all wrap to zero: the shader schedules billions of invocations
  * after allocating zero-sized output buffers. It must instead draw nothing. */
 radv_gs_compute_setup(&setup);
 assert(!setup.vs_groups[0] && !setup.vs_groups[1] && !setup.gs_groups[0] && !setup.gs_groups[1]);
 assert(!allocations && vp.output_buffer == block.ro_sink);
 assert(gp.count_buffer == sink && gp.output_index_buffer == sink);
 /* Ordinary geometry keeps real work and allocations. */
 draw[0] = 12; draw[1] = 2; allocations = 0; heap.bottom = 0;
 radv_gs_compute_setup(&setup);
 assert(setup.vs_groups[0] == 1 && setup.vs_groups[1] == 2);
 assert(setup.gs_groups[0] == 1 && setup.gs_groups[1] == 2);
 assert(allocations == 3 && gp.draw.index_count == 192);
 assert(vp.output_buffer == (uintptr_t)bytes);
 /* Real heap exhaustion is still handled without scheduling output writes. */
 draw[0] = 1024; draw[1] = 2; heap.bottom = 0; allocations = 0;
 radv_gs_compute_setup(&setup);
 assert(!setup.vs_groups[0] && !setup.gs_groups[0]);
 assert(allocations == 1 && vp.output_buffer == block.ro_sink);
 /* A count-buffer draw outside its count never allocates or dispatches. */
 uint32_t count = 0; setup.draw_count = &count; heap.bottom = 0; allocations = 0;
 radv_gs_compute_setup(&setup);
 assert(!allocations && !setup.vs_groups[0] && !setup.gs_groups[0]);
 puts("PASS: geometry setup rejects 64-bit size wrap, retains valid draws and handles exhaustion/count masking");
}
'''
with tempfile.TemporaryDirectory(prefix='belladonna-gs-setup-') as tmp:
    src, exe = Path(tmp) / 'test.c', Path(tmp) / 'test'
    src.write_text(source)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra',
                    '-Wno-unused-parameter', '-fsanitize=address,undefined',
                    *(['-DHAVE_ENDIAN_H'] if sys.platform.startswith('linux') else []),
                    '-I' + str(args.source_root / 'src'), '-I' + str(args.source_root / 'include'),
                    str(src), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
