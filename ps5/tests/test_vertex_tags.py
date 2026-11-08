#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate a real-NIR production-helper test for a configured native Mesa build.

Writes a standalone C source; the build supplies NIR generated headers/libraries.
No fake GLSL types or copied location arithmetic is used.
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
    m = re.search(r'(?:static )?(?:bool|int|VkResult|nir_variable \*)\n' + name + r'\(', source)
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
source = '''#include <assert.h>
#include <stdio.h>
#include "nir.h"
#include "nir_builder.h"
typedef int VkResult;
#define VK_SUCCESS 0
#define VK_ERROR_UNKNOWN -13
'''
source += '\n'.join(re.findall(r'^#define PS5_TAG_.*', nir, re.M)) + '\n'
for name in ['find_variable', 'radv_nir_export_vertex_tags', 'uses_barycentric_coord', 'has_per_vertex_inputs', 'radv_nir_vertex_tags_overlap',
             'radv_nir_fs_needs_vertex_tags']:
    source += function(nir, name)
source += function(pipeline, 'radv_graphics_needs_vertex_tags')
source += function(pipeline, 'radv_graphics_validate_vertex_tags')
source += (ROOT / 'ps5/tests/test_vertex_tags.c').read_text()
a.output.write_text(source)
print(a.output)
