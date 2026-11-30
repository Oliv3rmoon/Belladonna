#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate a real-NIR production-helper test for a configured native Mesa build.

Writes a standalone C source; the build supplies assertions-enabled NIR headers/
libraries and the generated AMD amdgfxregs.h header. No fake GLSL types or copied
location arithmetic is used.
"""
import argparse
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--source-root', type=Path, default=ROOT)
a = parser.parse_args()

def function(source, name):
    m = re.search(r'(?:static )?(?:bool|int|unsigned|void|VkResult|nir_variable \*)\n' + name + r'\(', source)
    if not m:
        raise RuntimeError('Missing production function ' + name)
    end = source.index('{', m.start()) + 1
    depth = 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[m.start():end] + '\n'

nir = (a.source_root / 'src/amd/vulkan/nir/radv_nir_lower_fs_vertex_order.c').read_text()
pipeline = (a.source_root / 'src/amd/vulkan/radv_pipeline_graphics.c').read_text()
header = (a.source_root / 'src/amd/vulkan/nir/radv_nir.h').read_text()
io = (a.source_root / 'src/amd/vulkan/nir/radv_nir_lower_io.c').read_text()
barycentric = (a.source_root / 'src/amd/vulkan/nir/radv_nir_lower_fs_barycentric.c').read_text()
source = '''#include <assert.h>
#include <stdio.h>
#include "nir.h"
#include "nir_builder.h"
#include "nir_deref.h"
#include "amdgfxregs.h"
typedef int VkResult;
#define VK_SUCCESS 0
#define VK_ERROR_UNKNOWN -13
'''
start = header.index('struct radv_nir_vertex_tags {')
end = header.index('\n\nbool radv_nir_allocate_vertex_tags', start)
source += header[start:end] + '\n'
# Include the whole production lowering unit after its include preamble, so
# allocation, variable creation, reads, writes and per-vertex rewrites execute.
source += nir[nir.index('#define PS5_TAG_FLAT_LOCATION'):]
# State adapter for the two fields read by the actual barycentric pass. NIR
# objects/instructions and all lowering code are production; this is not an
# ABI/layout test of the complete RADV graphics-state structure.
source += '''struct radv_graphics_state_key {
   bool dynamic_rasterization_samples;
   struct {unsigned rasterization_samples;} ms;
};\n'''
source += barycentric[barycentric.index('typedef struct {'):]

for name in ['radv_graphics_needs_vertex_tags', 'radv_graphics_validate_vertex_tags',
             'radv_graphics_can_relocate_vertex_tags', 'radv_graphics_select_vertex_tags']:
    source += function(pipeline, name)
for name in ['type_size_vec4', 'radv_nir_lower_io']:
    source += function(io, name)
source += (ROOT / 'ps5/tests/test_vertex_tags.c').read_text()
a.output.write_text(source)
print(a.output)
