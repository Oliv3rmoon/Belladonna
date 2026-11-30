#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fault-inject the production graphics compile call sites and early cleanup.

Executes the actual call/guard/cleanup source regions; shader creation and cache
writes are observed adapters. This checks error propagation without a GPU or
mocking NIR types (real-NIR interface tests live in test_vertex_tags.py).
"""
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
pipeline = (ROOT / 'src/amd/vulkan/radv_pipeline_graphics.c').read_text()
objects = (ROOT / 'src/amd/vulkan/radv_shader_object.c').read_text()

def block(source, start):
    end = source.index('{', start) + 1
    depth = 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]

# Capture each statement and its immediate error guard, stopping before create.
calls = list(re.finditer(r'(?:(?:const )?VkResult (?:compile_result|result) = )?radv_graphics_shaders_compile\(', objects))
assert len(calls) == 4
regions = []
for i, m in enumerate(calls):
    end = objects.index('radv_graphics_shaders_create(', m.end())
    if i == 0:
        # Rasterization-copy path intentionally creates only on success, then
        # executes shared cleanup before returning the original compile error.
        tail = objects.index('\n}', end)
        regions.append(objects[m.start():tail])
    else:
        regions.append(objects[m.start():end] + 'radv_graphics_shaders_create(device); return VK_SUCCESS;')

start = pipeline.index('result = radv_graphics_shaders_compile(compiler_info, cache, stages,')
end = pipeline.index('   result = radv_graphics_shaders_create(', start)
pipeline_guard = pipeline[start:end]
cleanup_start = pipeline.index('compile_done:', end)
cleanup_end = pipeline.index('\ndone:', cleanup_start)
pipeline_cleanup = pipeline[cleanup_start:cleanup_end]
check_start = pipeline.index('      if (result != VK_SUCCESS) {', pipeline.index('const VkResult result = radv_graphics_select_vertex_tags('))
compile_cleanup = block(pipeline, check_start)

prelude = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
typedef int VkResult;
#define VK_SUCCESS 0
#define VK_ERROR_UNKNOWN -13
#define VK_ERROR_OUT_OF_HOST_MEMORY -1
#define MESA_SHADER_VERTEX 0
#define MESA_SHADER_GEOMETRY 3
#define MESA_VULKAN_SHADER_STAGES 8
#define RADV_GS_COMPUTE_SHADERS 6
#define vk_error(device,result) (result)
struct radv_shader {int unused;};
struct radv_shader_binary {int unused;};
struct radv_shader_debug_info {int unused;};
struct radv_shader_stage {void *nir,*gs_copy_shader;};
struct radv_gs_compute_binaries {int unused;};
struct radv_device {int compiler_info;};
struct radv_shader_object {struct {struct radv_shader_binary *copy_binary;} gs;struct {struct radv_shader *rast;struct radv_shader_binary *rast_binary;} gs_compute;};
struct radv_graphics_pipeline {struct {bool is_internal;struct radv_shader *shaders[8];} base;};
struct graphics_state {struct {int gfx_state;} key;};
static unsigned allocations,freed,creates,cache_writes,compiles;
static void *tracked_alloc(void) {allocations++;void *p=malloc(1);assert(p);return p;}
static void tracked_free(void *p) {if(p){freed++;free(p);}}
#define ralloc_free tracked_free
#define free tracked_free
static VkResult radv_graphics_shaders_compile(const void *info, ...) {(void)info;compiles++;return VK_ERROR_UNKNOWN;}
/* Old-style declarations deliberately accept each actual API argument list. */
static VkResult radv_graphics_shaders_create(const void *device, ...) {(void)device;creates++;return VK_SUCCESS;}
static bool radv_can_dump_shader_stats(const void *a,const void *b) {(void)a;(void)b;return false;}
static void radv_dump_shader_stats(const void*a,const void*b,const void*c,FILE*d) {(void)a;(void)b;(void)c;(void)d;}
static void cache_insert(void) {cache_writes++;}
static struct radv_device device_data;
static struct radv_device *device=&device_data;
static struct radv_shader_object object_data;
static struct radv_shader_object *shader_obj=&object_data;
static struct radv_shader_stage stages[8];
static struct radv_shader *shaders[8],*gs_copy_shader;
static struct radv_shader_binary *binaries[8],*gs_copy_binary;
static struct radv_shader_debug_info debug[8],gs_copy_debug;
static struct radv_gs_compute_binaries gs_compute;
static int stage=0,gfx_state_data;
static void *compiler_info,*cache,*retained_shaders;
static bool noop_fs;
static int gfx_state;
'''
source = prelude
for i, region in enumerate(regions):
    source += 'static VkResult object_case_' + str(i) + '(void) {\n' + region + '\n}\n'
source += '''static VkResult pipeline_case(void) {
 struct radv_graphics_pipeline p={0},*pipeline=&p;
 struct graphics_state g={0},*gfx_state=&g;
 VkResult result=VK_SUCCESS;
'''+pipeline_guard+'''
 radv_graphics_shaders_create(device); cache_insert();
'''+pipeline_cleanup+'''\nreturn result;\n}\n'''
source += '''static VkResult split_cleanup_case(void) {
 const VkResult result=VK_ERROR_UNKNOWN;
 const bool gs_compute_used=true;
 struct {void *nir[RADV_GS_COMPUTE_SHADERS];} gs_compute_nir;
 for(unsigned i=0;i<RADV_GS_COMPUTE_SHADERS;i++)gs_compute_nir.nir[i]=tracked_alloc();
'''+compile_cleanup+'''\nreturn VK_SUCCESS;\n}\n'''
source += r'''
static void reset(void) {
 allocations=freed=creates=cache_writes=compiles=0;
 memset(stages,0,sizeof(stages));memset(binaries,0,sizeof(binaries));
 memset(shaders,0,sizeof(shaders));memset(&object_data,0,sizeof(object_data));
 gs_copy_binary=NULL;gs_copy_shader=NULL;
}
int main(void) {
 VkResult (*cases[])(void)={object_case_0,object_case_1,object_case_2,object_case_3};
 for(unsigned i=0;i<4;i++) {
  reset();
  if(i==3)for(unsigned j=0;j<8;j++)stages[j].nir=tracked_alloc();
  else stages[stage].nir=tracked_alloc();
  if(i!=0)stages[MESA_SHADER_GEOMETRY].gs_copy_shader=tracked_alloc();
  assert(cases[i]()==VK_ERROR_UNKNOWN);
  assert(compiles==1&&!creates&&!cache_writes&&allocations==freed);
 }
 reset();for(unsigned j=0;j<8;j++)binaries[j]=tracked_alloc();gs_copy_binary=tracked_alloc();
 assert(pipeline_case()==VK_ERROR_UNKNOWN);
 assert(compiles==1&&!creates&&!cache_writes&&allocations==freed);
 reset();assert(split_cleanup_case()==VK_ERROR_UNKNOWN);assert(allocations==freed&&freed==6);
 puts("PASS: five graphics compile callers propagate failure, skip shader creation/cache, clean owned temporaries");
}
'''
with tempfile.TemporaryDirectory(prefix='belladonna-graphics-errors-') as tmp:
    src, exe = Path(tmp) / 'test.c', Path(tmp) / 'test'
    src.write_text(source)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wno-deprecated-non-prototype',
                    '-fsanitize=address,undefined', str(src), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
