#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile production query pool creation/destruction and AS property recording.

Adapters observe allocation sizes and emitted copies without allocating gigabytes.
A poisoned host allocator catches cleanup of uninitialized metadata. Native GPU
execution is not tested. --source accepts the original source as a red control.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile
ROOT=Path(__file__).resolve().parents[2]
def function(text,name):
    match=re.search(r'(?:static |VKAPI_ATTR )?(?:void|VkResult)(?: VKAPI_CALL)?\n'+name+r'\(',text)
    start=text.index('{',match.start());end=start+1;depth=1
    while depth:
        depth+=(text[end]=='{')-(text[end]=='}');end+=1
    return text[match.start():end]+'\n'
PRELUDE=r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define VKAPI_ATTR
#define VKAPI_CALL
#define ASSERTED
#define UNREACHABLE(x) abort()
#define VK_SUCCESS 0
#define VK_ERROR_OUT_OF_HOST_MEMORY -1
#define VK_ERROR_OUT_OF_DEVICE_MEMORY -2
#define vk_error(device,result) (result)
#define VK_FROM_HANDLE(type,name,h) struct type *name=(struct type *)(h)
#define VK_SYSTEM_ALLOCATION_SCOPE_OBJECT 0
#define GFX11 11
#define VK_QUERY_POOL_CREATE_RESET_BIT_KHR 1
#define VK_QUERY_PIPELINE_STATISTIC_GEOMETRY_SHADER_PRIMITIVES_BIT 1
#define VK_QUERY_PIPELINE_STATISTIC_MESH_SHADER_INVOCATIONS_BIT_EXT 2
#define VK_QUERY_PIPELINE_STATISTIC_TASK_SHADER_INVOCATIONS_BIT_EXT 4
#define RADV_QUERY_GS_COMPUTE_TFB_STRIDE 64
#define RADV_QUERY_GS_COMPUTE_PGQ_STRIDE 64
#define RADV_PGQ_STRIDE_EMU 64
#define RADV_PGQ_STRIDE 32
#define RADEON_DOMAIN_GTT 1
#define RADEON_FLAG_NO_INTERPROCESS_SHARING 1
#define RADV_BO_PRIORITY_QUERY_POOL 1
#define COPY_DATA_SRC_MEM 1
#define COPY_DATA_DST_MEM 1
#define AC_CP_COPY_DATA_WR_CONFIRM 1
#define AC_CP_COPY_DATA_COUNT_SEL 2
typedef int VkResult,VkQueryType,VkAllocationCallbacks;
enum {VK_QUERY_TYPE_OCCLUSION,VK_QUERY_TYPE_PIPELINE_STATISTICS,VK_QUERY_TYPE_TIMESTAMP,
VK_QUERY_TYPE_ACCELERATION_STRUCTURE_COMPACTED_SIZE_KHR,VK_QUERY_TYPE_ACCELERATION_STRUCTURE_SERIALIZATION_SIZE_KHR,
VK_QUERY_TYPE_ACCELERATION_STRUCTURE_SERIALIZATION_BOTTOM_LEVEL_POINTERS_KHR,VK_QUERY_TYPE_ACCELERATION_STRUCTURE_SIZE_KHR,
VK_QUERY_TYPE_TRANSFORM_FEEDBACK_STREAM_EXT,VK_QUERY_TYPE_PRIMITIVES_GENERATED_EXT,VK_QUERY_TYPE_PERFORMANCE_QUERY_KHR,
VK_QUERY_TYPE_MESH_PRIMITIVES_GENERATED_EXT,VK_QUERY_TYPE_VIDEO_ENCODE_FEEDBACK_KHR};
struct radeon_winsys_bo {uint64_t va;};
struct vk_query_pool {int base;VkQueryType query_type;uint32_t query_count,pipeline_statistics;};
struct radv_query_pool {struct vk_query_pool vk;struct radeon_winsys_bo *bo;uint32_t stride,availability_offset;uint64_t size;char *ptr;bool uses_emulated_queries,uses_ace,uses_shader_query_buf,gs_compute_counts;};
struct radv_pc_query_pool {struct radv_query_pool b;void *counters,*pc_regs;};
struct radv_physical_device {bool emulate_ngg_gs_query_pipeline_stat,use_ngg,emulate_mesh_shader_queries;struct {int gfx_level,max_render_backends;} info;};
struct radv_device {struct {int alloc;} vk;void *ws;struct radv_physical_device *pdev;};
struct ac_cmdbuf {unsigned cdw;};
struct radv_cmd_stream {struct ac_cmdbuf *b;};
struct radv_cmd_buffer {struct radv_device *device;struct radv_cmd_stream *cs;};
struct vk_acceleration_structure {uint64_t va;};
struct radv_accel_struct_header {uint64_t compacted_size,serialization_size,instance_count,size;};
typedef struct radv_query_pool *VkQueryPool;
typedef struct radv_cmd_buffer *VkCommandBuffer;
typedef struct vk_acceleration_structure *VkAccelerationStructureKHR;
typedef struct {VkQueryType queryType;uint32_t queryCount,flags;} VkQueryPoolCreateInfo;
static unsigned live,bo_creates,bo_destroys,finished,pc_deinits,checks,copies;
static uint64_t allocated_bytes,copy_src[8],copy_dst[8];
static unsigned needed_max,grows;
static bool fail_pc,fail_bo,fail_map;
static struct radeon_winsys_bo fake_bo={.va=0x100000};
static char mapping;
static struct radv_physical_device *radv_device_physical(struct radv_device *d) {return d->pdev;}
static void *vk_alloc2(void *parent,const void *a,size_t size,size_t align,int scope) {(void)parent;(void)a;(void)align;(void)scope;void*p=malloc(size);assert(p);memset(p,0xa5,size);live++;return p;}
static void *vk_zalloc2(void *parent,const void *a,size_t size,size_t align,int scope) {void*p=vk_alloc2(parent,a,size,align,scope);memset(p,0,size);return p;}
static void vk_free2(void *parent,const void *a,void *p) {(void)parent;(void)a;assert(live);live--;free(p);}
static void vk_query_pool_init(void *d,struct vk_query_pool *p,const VkQueryPoolCreateInfo *i) {(void)d;memset(p,0,sizeof(*p));p->query_type=i->queryType;p->query_count=i->queryCount;}
static void vk_query_pool_finish(struct vk_query_pool *p) {(void)p;finished++;}
static VkQueryPool radv_query_pool_to_handle(struct radv_query_pool *p) {return p;}
static void radv_rmv_log_resource_destroy(struct radv_device*d,uint64_t h) {(void)d;(void)h;}
static void radv_rmv_log_query_pool_create(struct radv_device*d,VkQueryPool p) {(void)d;(void)p;}
static void radv_bo_destroy(struct radv_device*d,void*b,struct radeon_winsys_bo*bo) {(void)d;(void)b;assert(bo==&fake_bo);bo_destroys++;}
static VkResult radv_bo_create(struct radv_device*d,void*b,uint64_t size,unsigned a,int domain,int flags,int priority,uint64_t address,bool internal,struct radeon_winsys_bo **bo) {(void)d;(void)b;(void)a;(void)domain;(void)flags;(void)priority;(void)address;(void)internal;bo_creates++;allocated_bytes=size;*bo=fail_bo?NULL:&fake_bo;return fail_bo?VK_ERROR_OUT_OF_DEVICE_MEMORY:VK_SUCCESS;}
static char *radv_buffer_map(void*ws,struct radeon_winsys_bo*bo) {(void)ws;assert(bo==&fake_bo);return fail_map?NULL:&mapping;}
static bool radv_query_counts_gs_compute(struct radv_physical_device*p) {(void)p;return false;}
static unsigned radv_get_pipelinestat_query_size(struct radv_device*d) {(void)d;return 16;}
static VkResult radv_pc_init_query_pool(struct radv_physical_device*p,const VkQueryPoolCreateInfo*i,struct radv_pc_query_pool*pool) {(void)p;(void)i;if(fail_pc)return VK_ERROR_OUT_OF_HOST_MEMORY;pool->b.stride=32;return VK_SUCCESS;}
static void radv_pc_deinit_query_pool(struct radv_pc_query_pool*p) {assert(!p->counters&&!p->pc_regs);pc_deinits++;}
static void radv_reset_query_pool(struct radv_device*d,struct radv_query_pool*p,unsigned first,unsigned count) {(void)d;(void)p;(void)first;(void)count;}
static struct radv_device *radv_cmd_buffer_device(struct radv_cmd_buffer*c) {return c->device;}
static uint64_t radv_buffer_get_va(struct radeon_winsys_bo*b) {return b->va;}
static void radv_cs_add_buffer(void*ws,struct ac_cmdbuf*c,struct radeon_winsys_bo*b) {(void)ws;(void)c;(void)b;}
static void radv_emit_cache_flush(struct radv_cmd_buffer*c) {(void)c;}
static unsigned radeon_check_space(void*ws,struct ac_cmdbuf*c,unsigned needed) {(void)ws;checks++;if(needed>needed_max)needed_max=needed;if(c->cdw+needed>12){c->cdw=0;grows++;}return c->cdw+needed;}
static uint64_t vk_acceleration_structure_get_va(struct vk_acceleration_structure*a) {return a->va;}
static void ac_emit_cp_copy_data(struct ac_cmdbuf*c,int src,int dst,uint64_t sva,uint64_t dva,int flags,bool pred) {(void)src;(void)dst;(void)flags;(void)pred;assert(copies<8&&c->cdw+6<=12);copy_src[copies]=sva;copy_dst[copies++]=dva;c->cdw+=6;}
'''
MAIN=r'''
int main(int argc,char **argv) {
 assert(argc==2);const char *test=argv[1];struct radv_physical_device pdev={.info={.gfx_level=11,.max_render_backends=2}};struct radv_device device={.pdev=&pdev};
 VkQueryPoolCreateInfo info={.queryType=VK_QUERY_TYPE_TIMESTAMP,.queryCount=3};VkQueryPool pool=NULL;
 if(!strcmp(test,"size-overflow")) {info.queryCount=UINT32_MAX/8+1;assert(radv_create_query_pool(&device,&info,NULL,&pool)==VK_ERROR_OUT_OF_DEVICE_MEMORY);assert(!bo_creates&&!live&&finished==1);}
 else if(!strcmp(test,"availability-overflow")) {info.queryType=VK_QUERY_TYPE_PIPELINE_STATISTICS;info.queryCount=UINT32_MAX/32;assert(radv_create_query_pool(&device,&info,NULL,&pool)==VK_ERROR_OUT_OF_DEVICE_MEMORY);assert(!bo_creates&&!live&&finished==1);}
 else if(!strcmp(test,"perf-init-failure")) {info.queryType=VK_QUERY_TYPE_PERFORMANCE_QUERY_KHR;fail_pc=true;assert(radv_create_query_pool(&device,&info,NULL,&pool)==VK_ERROR_OUT_OF_HOST_MEMORY);assert(!live&&!bo_creates&&!bo_destroys&&pc_deinits==1);}
 else if(!strcmp(test,"bo-failure")) {fail_bo=true;assert(radv_create_query_pool(&device,&info,NULL,&pool)==VK_ERROR_OUT_OF_DEVICE_MEMORY);assert(!live&&!bo_destroys&&finished==1);}
 else if(!strcmp(test,"map-failure")) {fail_map=true;assert(radv_create_query_pool(&device,&info,NULL,&pool)==VK_ERROR_OUT_OF_DEVICE_MEMORY);assert(!live&&bo_destroys==1&&finished==1);}
 else if(!strcmp(test,"valid-layouts")) {
  info.queryCount=UINT32_MAX/8;assert(radv_create_query_pool(&device,&info,NULL,&pool)==VK_SUCCESS);assert(allocated_bytes==(uint64_t)info.queryCount*8&&pool->availability_offset==allocated_bytes);radv_destroy_query_pool(&device,NULL,pool);
  info.queryType=VK_QUERY_TYPE_PIPELINE_STATISTICS;info.queryCount=3;assert(radv_create_query_pool(&device,&info,NULL,&pool)==VK_SUCCESS);assert(allocated_bytes==108&&pool->availability_offset==96);radv_destroy_query_pool(&device,NULL,pool);assert(!live);
 } else if(!strcmp(test,"copy-reservations")) {
  struct ac_cmdbuf cmdbuf={0};struct radv_cmd_stream stream={.b=&cmdbuf};struct radv_cmd_buffer cmd={.device=&device,.cs=&stream};struct radv_query_pool query={.bo=&fake_bo,.stride=8};
  struct vk_acceleration_structure a={.va=0x200000},b={.va=0x300000},c={.va=0x400000};VkAccelerationStructureKHR handles[]={&a,&b,&c};
  radv_CmdWriteAccelerationStructuresPropertiesKHR(&cmd,3,handles,VK_QUERY_TYPE_ACCELERATION_STRUCTURE_SIZE_KHR,&query,2);
  assert(needed_max==6&&checks==3&&copies==3&&cmdbuf.cdw==6&&grows==1);
  for(unsigned i=0;i<3;i++){assert(copy_src[i]==handles[i]->va+offsetof(struct radv_accel_struct_header,size));assert(copy_dst[i]==fake_bo.va+16+8*i);}
  radv_CmdWriteAccelerationStructuresPropertiesKHR(&cmd,0,NULL,VK_QUERY_TYPE_ACCELERATION_STRUCTURE_SIZE_KHR,&query,0);assert(checks==3&&copies==3);
 } else abort();return 0;
}
'''
def main():
 p=argparse.ArgumentParser();p.add_argument('--source',type=Path,default=ROOT/'src/amd/vulkan/radv_query.c');a=p.parse_args();s=a.source.read_text()
 code=PRELUDE+''.join(function(s,n) for n in ['radv_destroy_query_pool','radv_create_query_pool','radv_CmdWriteAccelerationStructuresPropertiesKHR'])+MAIN
 with tempfile.TemporaryDirectory(prefix='radv-query-') as tmp:
  src=Path(tmp)/'test.c';exe=Path(tmp)/'test';src.write_text(code)
  subprocess.run([os.environ.get('CC','cc'),'-std=c11','-fsanitize=address,undefined',str(src),'-o',str(exe)],check=True)
  failures=0
  for case in ['size-overflow','availability-overflow','perf-init-failure','bo-failure','map-failure','valid-layouts','copy-reservations']:
   result=subprocess.run([str(exe),case],capture_output=True,text=True,timeout=10);print(('PASS ' if not result.returncode else 'FAIL ')+case,flush=True)
   if result.returncode:failures+=1;print(result.stderr.strip(),flush=True)
  raise SystemExit(bool(failures))
if __name__=='__main__':main()
