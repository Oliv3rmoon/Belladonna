#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile actual allocator functions against deterministic kernel and mutex adapters.

Native mappings are observed stubs; the bitmap executes with real pthread locks.
--source-root runs the same cases against a prior checkout for negative controls.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile
ROOT = Path(__file__).resolve().parents[2]

def function(text, name):
    m = re.search(r'(?:static )?(?:UNUSED )?(?:bool|void|uint32_t|int64_t|VkResult)\n'+name+r'\(',text)
    if not m: return ''
    start=text.index('{',m.start());end=start+1;depth=1
    while depth:
        depth+=(text[end]=='{')-(text[end]=='}');end+=1
    return text[m.start():end]+'\n'

PRELUDE=r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <inttypes.h>
#include <pthread.h>
#include <sched.h>
#include "radv_ps5_platform.h"
#define MAX2(a,b) ((a)>(b)?(a):(b))
#define MIN2(a,b) ((a)<(b)?(a):(b))
#define DIV_ROUND_UP(a,b) (((a)+(b)-1)/(b))
#define align64(a,b) (((a)+(b)-1)&~((b)-1))
#define align(a,b) align64(a,b)
#define UNUSED __attribute__((unused))
#define mtx_plain 0
typedef pthread_mutex_t simple_mtx_t;
static void simple_mtx_init(simple_mtx_t *m,int unused) { (void)unused;assert(!pthread_mutex_init(m,NULL)); }
#define simple_mtx_lock pthread_mutex_lock
#define simple_mtx_unlock pthread_mutex_unlock
static uint64_t util_next_power_of_two64(uint64_t v) {
   if (v<=1) return 1; v--;v|=v>>1;v|=v>>2;v|=v>>4;v|=v>>8;v|=v>>16;v|=v>>32;return v+1;
}
#define PS5_KERNEL_DIRECT_ALIGNMENT RADV_PS5_PAGE_BYTES
#define PS5_KERNEL_PAGE_SIZE RADV_PS5_PAGE_BYTES
#define PS5_KERNEL_PROT_CPU_READ 1
#define PS5_KERNEL_PROT_CPU_WRITE 2
#define PS5_KERNEL_MAP_FIXED 4
#define RADV_PS5_PROTECTION 15
#define RADV_PS5_DIRECT_TYPE 12
#define RADV_PS5_REGION_BASE UINT64_C(0x4000000000)
#define RADV_PS5_REGION_BYTES (UINT64_C(256)<<30)
#define RADV_PS5_WINDOW_REPLAY_BYTES (UINT64_C(256)<<20)
#define RADV_PS5_WINDOW_REPLAY_BASE (RADV_PS5_WINDOW_BASE+RADV_PS5_WINDOW_BYTES-RADV_PS5_WINDOW_REPLAY_BYTES)
static unsigned allocations,maps,reservations;
static int64_t sceKernelGetDirectMemorySize(void) { return INT64_C(12)<<30; }
static int sceKernelAllocateDirectMemory(int64_t a,int64_t b,uint64_t n,uint64_t align,int type,int64_t *out) {
   (void)a;(void)b;(void)n;(void)align;(void)type;allocations++;*out=0;return 0;
}
static int sceKernelMapDirectMemory(void **at,uint64_t n,int p,int flags,int64_t phys,uint64_t align) {
   (void)n;(void)p;(void)flags;(void)phys;(void)align;maps++;if(!*at)*at=(void*)(uintptr_t)RADV_PS5_WINDOW_BASE;return 0;
}
static int sceKernelReleaseDirectMemory(int64_t p,uint64_t n) { (void)p;(void)n;return 0; }
static int sceKernelMunmap(void *p,uint64_t n) { (void)p;(void)n;return 0; }
static int sceKernelReserveVirtualRange(void **at,uint64_t n,int flags,uint64_t align) {
   (void)n;(void)flags;(void)align;reservations++;if(!*at)*at=(void*)(uintptr_t)RADV_PS5_WINDOW_BASE;return 0;
}
static int64_t radv_ps5_zero_block(void) { return 0; }
'''
MAIN=r'''
typedef int VkResult;
#define VK_SUCCESS 0
#define VK_ERROR_UNKNOWN -13
#define VK_ERROR_OUT_OF_DEVICE_MEMORY -2
struct radeon_winsys { int unused; };
struct radeon_winsys_bo { uint64_t size; };
struct radv_ps5_bo { struct radeon_winsys_bo base; bool sparse; struct radv_ps5_memory memory; };
#define radv_ps5_bo(p) ((struct radv_ps5_bo *)(p))
BO_BIND_FUNCTION
static struct radv_ps5_granules threaded;
static pthread_mutex_t ownership_lock=PTHREAD_MUTEX_INITIALIZER;
static bool owned[256];
static void *stress(void *arg) {
   (void)arg;
   for(unsigned n=0;n<5000;n++) {
      uint32_t first=radv_ps5_granules_take(&threaded,1,1);assert(first!=UINT32_MAX);
      pthread_mutex_lock(&ownership_lock);assert(!owned[first]);owned[first]=true;pthread_mutex_unlock(&ownership_lock);
      sched_yield();
      pthread_mutex_lock(&ownership_lock);assert(owned[first]);owned[first]=false;pthread_mutex_unlock(&ownership_lock);
      radv_ps5_granules_give(&threaded,first,1);
   }
   return NULL;
}
int main(int argc,char **argv) {
   assert(argc==2);const char *test=argv[1];struct radv_ps5_memory out;
   assert(radv_ps5_granules_init(&radv_ps5_region,RADV_PS5_REGION_BASE,RADV_PS5_REGION_BYTES,RADV_PS5_LARGE_BYTES));
   assert(radv_ps5_granules_init(&radv_ps5_window_replay,RADV_PS5_WINDOW_REPLAY_BASE,RADV_PS5_WINDOW_REPLAY_BYTES,RADV_PS5_LARGE_BYTES));
   radv_ps5_window_replay_ready=true;
   if(!strcmp(test,"alloc-overflow")) { assert(!radv_ps5_memory_alloc(UINT64_MAX,1,false,&out));assert(!allocations&&!maps&&!out.cpu); }
   else if(!strcmp(test,"alloc-narrow")) { assert(!radv_ps5_memory_alloc((UINT64_C(1)<<53)+16384,1,false,&out));assert(!allocations&&!maps); }
   else if(!strcmp(test,"align-overflow")) { assert(!radv_ps5_memory_alloc(16384,UINT64_MAX,false,&out));assert(!allocations&&!maps); }
   else if(!strcmp(test,"replay-overflow")) { assert(!radv_ps5_memory_alloc_replayable(UINT64_MAX,1,true,0,&out));assert(!allocations&&!maps); }
   else if(!strcmp(test,"reserve-overflow")) { assert(!radv_ps5_vrange_reserve(UINT64_MAX,true,false,0,&out));assert(!reservations&&!maps&&!out.cpu); }
   else if(!strcmp(test,"reserve-narrow")) { assert(!radv_ps5_vrange_reserve((UINT64_C(1)<<53)+1,false,false,0,&out));assert(!maps); }
   else if(!strcmp(test,"placed-overlap")) {
      struct radv_ps5_memory m={.cpu=(void*)(uintptr_t)RADV_PS5_REGION_BASE,.physical=0,.bytes=32768};
      assert(!radv_ps5_memory_map_at(&m,m.cpu));assert(!maps);
      assert(!radv_ps5_memory_map_at(&m,m.cpu+16384));assert(!maps);
      assert(!radv_ps5_memory_map_at(&m,m.cpu-16384));assert(!maps);
      assert(radv_ps5_memory_map_at(&m,m.cpu+32768));assert(maps==1);
   } else if(!strcmp(test,"placed-overflow")) {
      struct radv_ps5_memory m={.cpu=(void*)(uintptr_t)RADV_PS5_REGION_BASE,.physical=0,.bytes=32768};
      assert(!radv_ps5_memory_map_at(&m,(void*)(uintptr_t)(UINTPTR_MAX-16383)));assert(!maps);
   } else if(!strcmp(test,"sparse-physical-overflow")) {
      struct radv_ps5_memory m={.physical=INT64_MAX-16383,.bytes=65536};
      assert(!radv_ps5_vrange_bind((void*)(uintptr_t)RADV_PS5_REGION_BASE,16384,&m,16384));assert(!maps);
   } else if(!strcmp(test,"sparse-address-overflow")) {
      assert(!radv_ps5_vrange_unbind((void*)(uintptr_t)(UINTPTR_MAX-16383),32768));assert(!maps);
   } else if(!strcmp(test,"bo-range")) {
      struct radv_ps5_bo parent={.base.size=65536,.sparse=true,.memory={.cpu=(void*)(uintptr_t)RADV_PS5_REGION_BASE,.bytes=RADV_PS5_LARGE_BYTES}};
      struct radv_ps5_bo source={.base.size=32768,.memory={.bytes=RADV_PS5_LARGE_BYTES,.physical=0}};
      assert(radv_ps5_buffer_virtual_bind(NULL,&parent.base,65536,16384,&source.base,0)==VK_ERROR_UNKNOWN);assert(!maps);
      assert(radv_ps5_buffer_virtual_bind(NULL,&parent.base,0,16384,&source.base,32768)==VK_ERROR_UNKNOWN);assert(!maps);
      assert(radv_ps5_buffer_virtual_bind(NULL,&parent.base,0,16384,&source.base,16384)==VK_SUCCESS);assert(maps==1);
      assert(radv_ps5_buffer_virtual_bind(NULL,&parent.base,49152,16384,NULL,0)==VK_SUCCESS);assert(maps==2);
   } else if(!strcmp(test,"absolute-alignment")) {
      struct radv_ps5_granules g;assert(radv_ps5_granules_init(&g,3*16384,16*16384,16384));
      assert(radv_ps5_granules_take(&g,1,4)==1);
      assert(radv_ps5_granules_take_top(&g,1,4)==13);
      assert(!radv_ps5_memory_alloc_replayable(16384,UINT64_C(1)<<30,true,0,&out));assert(!allocations&&!maps);
   } else if(!strcmp(test,"valid")) {
      assert(radv_ps5_memory_alloc(1,1,false,&out));assert(out.bytes==16384&&out.cpu);
      assert(radv_ps5_memory_alloc_replayable(32768,65536,true,0,&out));assert(out.bytes==RADV_PS5_LARGE_BYTES);
      assert(radv_ps5_vrange_reserve(32768,false,false,0,&out));assert(out.bytes==RADV_PS5_LARGE_BYTES);
      assert(radv_ps5_vrange_bind(out.cpu,16384,&(struct radv_ps5_memory){.bytes=32768,.physical=0},16384));
   } else if(!strcmp(test,"bitmap")) {
      struct radv_ps5_granules g;assert(radv_ps5_granules_init(&g,0,127,1));bool expected[127]={0};
      srand(73);
      for(unsigned trial=0;trial<10000;trial++) {
         unsigned count=1+rand()%20,alignment=1u<<(rand()%5),op=rand()%4;uint32_t want=UINT32_MAX;
         if(op==2) { unsigned first=rand()%127;count=MIN2(count,127-first);radv_ps5_granules_give(&g,first,count);memset(expected+first,0,count);continue; }
         if(op==3) {
            unsigned first=rand()%127;count=MIN2(count,127-first);bool free=true;for(unsigned i=first;i<first+count;i++)free&=!expected[i];
            assert(radv_ps5_granules_take_at(&g,first,count)==free);if(free)memset(expected+first,1,count);continue;
         }
         for(unsigned first=0;first+count<=127;first+=alignment) {
            bool free=true;for(unsigned i=first;i<first+count;i++)free&=!expected[i];
            if(free) {want=first;if(!op)break;}
         }
         uint32_t got=op?radv_ps5_granules_take_top(&g,count,alignment):radv_ps5_granules_take(&g,count,alignment);
         assert(got==want);if(got!=UINT32_MAX)memset(expected+got,1,count);
      }
      free(g.used);pthread_mutex_destroy(&g.lock);
      assert(radv_ps5_granules_init(&threaded,0,256,1));pthread_t threads[8];
      for(unsigned i=0;i<8;i++)assert(!pthread_create(threads+i,NULL,stress,NULL));
      for(unsigned i=0;i<8;i++)assert(!pthread_join(threads[i],NULL));
      assert(radv_ps5_granules_free(&threaded,0,256));
   } else if(!strcmp(test,"hotpath")) {
      struct radv_ps5_granules g;assert(radv_ps5_granules_init(&g,0,8192,1));
      for(unsigned i=0;i<4096;i++)assert(radv_ps5_granules_take(&g,1,1)==i);
      printf("search bitmap reads: %llu\n",(unsigned long long)bitmap_reads);
      assert(bitmap_reads<10000);
   } else abort();
   return 0;
}
'''

HOST_ADAPTERS = r'''
#define RADV_PS5_WINDOW_GRANULE UINT64_C(0x10000)
#define PROT_READ 1
#define PROT_WRITE 2
#define MAP_PRIVATE 4
#define MAP_ANONYMOUS 8
#define MAP_NORESERVE 16
#define MAP_FIXED_NOREPLACE 32
#define MAP_FAILED ((void *)-1)
static struct radv_ps5_granules radv_ps5_window;
static void *test_mmap(void *at,uint64_t bytes,int prot,int flags,int fd,int offset) {
   (void)bytes;(void)prot;(void)flags;(void)fd;(void)offset;maps++;return at?at:(void*)(uintptr_t)RADV_PS5_REGION_BASE;
}
static int test_mprotect(void *at,uint64_t bytes,int prot) { (void)at;(void)bytes;(void)prot;maps++;return 0; }
#define mmap test_mmap
#define mprotect test_mprotect
#define munmap sceKernelMunmap
'''
HOST_MAIN = r'''
int main(int argc,char **argv) {
   assert(argc==2);const char *test=argv[1];struct radv_ps5_memory out;
   assert(radv_ps5_granules_init(&radv_ps5_window,RADV_PS5_WINDOW_BASE,RADV_PS5_WINDOW_BYTES,RADV_PS5_WINDOW_GRANULE));
   if(!strcmp(test,"host-overflow")) { assert(!radv_ps5_memory_alloc(UINT64_MAX,1,false,&out));assert(!maps&&!out.cpu); }
   else if(!strcmp(test,"host-narrow")) { assert(!radv_ps5_memory_alloc((UINT64_C(1)<<48)+16384,1,true,&out));assert(!maps&&!out.cpu); }
   else if(!strcmp(test,"host-align-overflow")) { assert(!radv_ps5_memory_alloc(16384,UINT64_MAX,false,&out));assert(!maps); }
   else if(!strcmp(test,"host-replay-overflow")) { assert(!radv_ps5_memory_alloc_replayable(UINT64_MAX,1,false,RADV_PS5_REGION_BASE,&out));assert(!maps&&!out.cpu); }
   else if(!strcmp(test,"host-reserve-overflow")) { assert(!radv_ps5_vrange_reserve(UINT64_MAX,false,false,0,&out));assert(!maps&&!out.cpu); }
   else if(!strcmp(test,"host-replay-alignment")) {
      assert(!radv_ps5_memory_alloc_replayable(16384,65536,false,RADV_PS5_REGION_BASE+16384,&out));assert(!maps);
      assert(!radv_ps5_memory_alloc_replayable(16384,262144,true,RADV_PS5_WINDOW_BASE+65536,&out));assert(!maps);
   } else if(!strcmp(test,"host-valid")) {
      assert(radv_ps5_memory_alloc(1,1,false,&out));assert(out.bytes==16384&&out.cpu);
      assert(radv_ps5_memory_alloc(32768,65536,true,&out));assert(out.bytes==65536&&out.cpu);
      assert(radv_ps5_memory_alloc_replayable(32768,65536,true,RADV_PS5_WINDOW_BASE+65536,&out));assert(out.cpu==(void*)(uintptr_t)(RADV_PS5_WINDOW_BASE+65536));
   } else abort();
   return 0;
}
'''

def main():
    p=argparse.ArgumentParser();p.add_argument('--source-root',type=Path,default=ROOT);p.add_argument('--only');p.add_argument('--host',action='store_true');args=p.parse_args()
    text=(args.source_root/'src/amd/vulkan/winsys/ps5/radv_ps5_platform.c').read_text();console=text.split('#else\n\n/* --------------------------------------------------------------- host model */')[0]
    struct=re.search(r'struct radv_ps5_granules \{.*?\n\};',text,re.S).group()
    code=PRELUDE+struct+'\nstatic uint64_t bitmap_reads;\nstatic uint64_t read_bitmap(const struct radv_ps5_granules *g,unsigned word) { bitmap_reads++;return g->used[word]; }\n'
    for name in ['init','mark','take','free','take_top','take_at','give']:
        source=function(text,'radv_ps5_granules_'+name)
        if name in ('take','free','take_top'):source=re.sub(r'g->used\[([^\]]+)\]',r'read_bitmap(g,\1)',source)
        code+=source
    code+='\nstatic struct radv_ps5_granules radv_ps5_region,radv_ps5_window_replay;\nstatic bool radv_ps5_window_replay_ready;\n'
    for name in ['window_contains','memory_request_valid','memory_alloc','map_fixed','memory_alloc_window_replay','memory_alloc_replayable','vrange_unbind','vrange_bind','vrange_reserve_window','vrange_reserve','memory_map_at']:
        code+=function(console,'radv_ps5_'+name)
    cases=['alloc-overflow','alloc-narrow','align-overflow','replay-overflow','reserve-overflow','reserve-narrow','placed-overlap','placed-overflow','sparse-physical-overflow','sparse-address-overflow','bo-range','absolute-alignment','valid','bitmap','hotpath']
    main_source=MAIN.replace('BO_BIND_FUNCTION',function((args.source_root/'src/amd/vulkan/winsys/ps5/radv_ps5_bo.c').read_text(),'radv_ps5_buffer_virtual_bind'))
    if args.host:
        code=code[:code.index('\nstatic struct radv_ps5_granules radv_ps5_region,')]+HOST_ADAPTERS
        code+=function(console,'radv_ps5_window_contains')+function(console,'radv_ps5_memory_request_valid')
        host=text.split('/* --------------------------------------------------------------- host model */')[1]
        for name in ['memory_alloc','memory_alloc_replayable','vrange_reserve']:code+=function(host,'radv_ps5_'+name)
        main_source=HOST_MAIN
        cases=['host-overflow','host-narrow','host-align-overflow','host-replay-overflow','host-reserve-overflow','host-replay-alignment','host-valid']
    with tempfile.TemporaryDirectory(prefix='ps5-allocator-') as tmp:
        src=Path(tmp)/'test.c';exe=Path(tmp)/'test';src.write_text(code+main_source)
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O1','-g','-fsanitize=undefined','-pthread','-I'+str(ROOT/'src/amd/vulkan/winsys/ps5'),str(src),'-o',str(exe)],check=True)
        failed=[]
        for case in [args.only] if args.only else cases:
            result=subprocess.run([str(exe),case],capture_output=True,text=True,timeout=20)
            print(('PASS' if result.returncode==0 else 'FAIL')+' '+case,flush=True)
            if result.stdout:print(result.stdout.strip(),flush=True)
            if result.returncode:failed.append(case);print(result.stderr.strip(),flush=True)
        if failed:raise SystemExit(1)
if __name__=='__main__':main()
