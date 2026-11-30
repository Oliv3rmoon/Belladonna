#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Actual CPU-CS-to-BO consumers reject failed logical command storage.

--source-root supports a prior source tree. Failure adapters retain a tiny
physical buffer but expose a larger logical cdw, matching discarded recording.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile
ROOT=Path(__file__).resolve().parents[2]
def function(text,name):
 m=re.search(r'(?:static )?(?:VkResult|void)\n'+name+r'\(',text);start=text.index('{',m.start());end=start+1;depth=1
 while depth:depth+=(text[end]=='{')-(text[end]=='}');end+=1
 return text[m.start():end]+'\n'
PRELUDE=r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
typedef int VkResult;
#define VK_SUCCESS 0
#define VK_ERROR_OUT_OF_HOST_MEMORY -1
#define VK_ERROR_MEMORY_MAP_FAILED -5
#define AMD_IP_GFX 0
#define SI_SHADOWED_REG_BUFFER_SIZE 64
#define RADEON_DOMAIN_VRAM 1
#define RADEON_FLAG_ZERO_VRAM 1
#define RADEON_FLAG_NO_INTERPROCESS_SHARING 2
#define RADEON_FLAG_CPU_ACCESS 4
#define RADEON_FLAG_READ_ONLY 8
#define RADEON_FLAG_GTT_WC 16
#define RADV_BO_PRIORITY_SCRATCH 1
#define RADV_BO_PRIORITY_CS 2
struct ac_cmdbuf {uint32_t *buf;unsigned cdw;};
struct radv_cmd_stream {struct ac_cmdbuf *b;};
struct radeon_winsys_bo {void *map;};
struct radeon_info {int unused;};
struct radv_physical_device {struct radeon_info info;};
struct radeon_winsys {void(*cs_pad)(struct ac_cmdbuf*,unsigned);VkResult(*cs_finalize)(struct ac_cmdbuf*);int(*cs_domain)(struct radeon_winsys*);void(*buffer_unmap)(struct radeon_winsys*,struct radeon_winsys_bo*,bool);};
struct radv_device {struct radeon_winsys *ws;struct radeon_winsys_bo *gfx_init;unsigned gfx_init_size_dw;bool pbb_allowed;};
struct radv_queue_state {struct radeon_winsys_bo *shadowed_regs,*shadow_regs_ib;unsigned shadow_regs_ib_size_dw;};
struct ac_pm4_state {int unused;};
static bool fail_recording;static unsigned bo_creates,bo_live,streams,pm4_live,finalizes;
static uint32_t *source;static struct ac_cmdbuf base;static struct radv_cmd_stream stream;
static struct radv_physical_device pdev;
static const struct radv_physical_device *radv_device_physical(struct radv_device*d) {(void)d;return &pdev;}
static VkResult radv_create_cmd_stream(struct radv_device*d,int ip,bool secondary,struct radv_cmd_stream **out) {(void)d;(void)ip;(void)secondary;source=malloc(16);for(unsigned i=0;i<4;i++)source[i]=i+1;base=(struct ac_cmdbuf){source,0};stream.b=&base;*out=&stream;streams++;return VK_SUCCESS;}
static void radv_destroy_cmd_stream(struct radv_device*d,struct radv_cmd_stream*c) {(void)d;assert(c==&stream&&streams);free(source);streams--;}
static unsigned radeon_check_space(struct radeon_winsys*w,struct ac_cmdbuf*c,unsigned n) {(void)w;(void)c;return n;}
static void radv_emit_graphics(struct radv_device*d,struct radv_cmd_stream*c) {(void)d;c->b->cdw=fail_recording?1024:4;}
static void pad(struct ac_cmdbuf*c,unsigned n) {(void)c;(void)n;}
static VkResult finalize(struct ac_cmdbuf*c) {(void)c;finalizes++;return fail_recording?VK_ERROR_OUT_OF_HOST_MEMORY:VK_SUCCESS;}
static int domain(struct radeon_winsys*w) {(void)w;return 0;}
static void unmap(struct radeon_winsys*w,struct radeon_winsys_bo*b,bool reserve) {(void)w;(void)b;(void)reserve;}
static VkResult radv_bo_create(struct radv_device*d,void*owner,uint64_t size,unsigned alignment,int domain,int flags,int priority,uint64_t replay,bool internal,struct radeon_winsys_bo**out) {(void)d;(void)owner;(void)alignment;(void)domain;(void)flags;(void)priority;(void)replay;(void)internal;*out=malloc(sizeof(**out));(*out)->map=malloc(size);bo_live++;bo_creates++;return VK_SUCCESS;}
static void radv_bo_destroy(struct radv_device*d,void*owner,struct radeon_winsys_bo*b) {(void)d;(void)owner;assert(bo_live);free(b->map);free(b);bo_live--;}
static void *radv_buffer_map(struct radeon_winsys*w,struct radeon_winsys_bo*b) {(void)w;return b->map;}
static uint64_t radv_buffer_get_va(struct radeon_winsys_bo*b) {(void)b;return 0x100000;}
static struct ac_pm4_state *ac_create_shadowing_ib_preamble(const struct radeon_info*i,uint64_t va,bool pbb) {(void)i;(void)va;(void)pbb;pm4_live++;return malloc(sizeof(struct ac_pm4_state));}
static void ac_pm4_emit_commands(struct ac_cmdbuf*c,struct ac_pm4_state*p) {(void)p;c->cdw=fail_recording?1024:4;}
static void ac_pm4_free_state(struct ac_pm4_state*p) {assert(pm4_live);pm4_live--;free(p);}
'''
MAIN=r'''
int main(int argc,char**argv) {
 assert(argc==2);fail_recording=strstr(argv[1],"failed")!=NULL;
 struct radeon_winsys ws={pad,finalize,domain,unmap};struct radv_device device={.ws=&ws};
 if(strstr(argv[1],"gfx")) {
  radv_create_gfx_preamble(&device);
  if(fail_recording)assert(!device.gfx_init&&!bo_creates);
  else {assert(device.gfx_init_size_dw==4);for(unsigned i=0;i<4;i++)assert(((uint32_t*)device.gfx_init->map)[i]==i+1);radv_bo_destroy(&device,NULL,device.gfx_init);}
 } else {
  struct radv_queue_state state={0};VkResult result=radv_create_shadow_regs_preamble(&device,&state);
  if(fail_recording)assert(result==VK_ERROR_OUT_OF_HOST_MEMORY&&bo_creates==1&&!state.shadowed_regs&&!state.shadow_regs_ib);
  else {assert(result==VK_SUCCESS&&state.shadow_regs_ib_size_dw==4);for(unsigned i=0;i<4;i++)assert(((uint32_t*)state.shadow_regs_ib->map)[i]==i+1);radv_bo_destroy(&device,NULL,state.shadowed_regs);radv_bo_destroy(&device,NULL,state.shadow_regs_ib);}
 }
 assert((!fail_recording||finalizes==1)&&finalizes<=1&&!streams&&!bo_live&&!pm4_live);return 0;
}
'''
def main():
 p=argparse.ArgumentParser();p.add_argument('--source-root',type=Path,default=ROOT);a=p.parse_args()
 code=PRELUDE+function((a.source_root/'src/amd/vulkan/radv_device.c').read_text(),'radv_create_gfx_preamble')+function((a.source_root/'src/amd/vulkan/radv_cp_reg_shadowing.c').read_text(),'radv_create_shadow_regs_preamble')+MAIN
 with tempfile.TemporaryDirectory(prefix='cs-consumers-') as tmp:
  src=Path(tmp)/'test.c';exe=Path(tmp)/'test';src.write_text(code);subprocess.run([os.environ.get('CC','cc'),'-std=c11','-DRADV_PS5','-Wall','-Wextra','-Werror','-Wno-unused-function','-fsanitize=address,undefined','-fno-sanitize-recover=all',str(src),'-o',str(exe)],check=True)
  failed=False
  for case in ['gfx-failed','shadow-failed','gfx-success','shadow-success']:
   r=subprocess.run([str(exe),case],capture_output=True,text=True,timeout=10);print(('FAIL ' if r.returncode else 'PASS ')+case,flush=True)
   if r.returncode:failed=True;print(r.stderr,flush=True)
  raise SystemExit(failed)
if __name__=='__main__':main()
