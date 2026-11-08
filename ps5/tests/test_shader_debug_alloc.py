#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fault-inject production binary debug decoding (legacy and RTLD adapters)."""
import argparse, os, re, subprocess, tempfile
from pathlib import Path
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--source-root', type=Path, default=Path(__file__).resolve().parents[2])
p.add_argument('--cache-only', action='store_true')
a = p.parse_args()
src = (a.source_root/'src/amd/vulkan/radv_shader.c').read_text()
def function(name):
    m = re.search(r'(?:VkResult|void)\n'+name+r'\(', src)
    assert m, name
    start = src.index('{', m.start()); end = start+1; depth = 1
    while depth:
        depth += (src[end]=='{')-(src[end]=='}'); end += 1
    return src[m.start():end]+'\n'
code = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int VkResult;
#define VK_SUCCESS 0
#define VK_ERROR_OUT_OF_HOST_MEMORY -1
#define VK_ERROR_UNKNOWN -13
#define RADV_BINARY_TYPE_RTLD 1
struct amd_stats { uint32_t value; };
struct ac_shader_debug_info { uint32_t value; };
struct radv_shader_debug_info {
 bool dump_shader; uint32_t stages; char *spirv; uint32_t spirv_size;
 char *nir_string, *disasm_string, *ir_string, *args_string;
 struct amd_stats *statistics; struct ac_shader_debug_info *debug_info;
 uint32_t debug_info_count;
};
struct radv_shader_binary { int type; uint32_t total_size; };
struct radv_shader_binary_legacy {
 struct radv_shader_binary base;
 size_t stats_size, ir_size, disasm_size, debug_info_size;
};
struct radv_shader_binary_rtld { struct radv_shader_binary base; size_t llvm_ir_size, elf_size; char data[16]; };
struct ac_info { int gfx_level; };
struct radv_compiler_info { struct ac_info *ac; };
struct radv_shader_binary_layout { const void *stats; const char *ir, *disasm; const void *debug_info; };
static const struct amd_stats stats = {42};
static const struct ac_shader_debug_info di = {71};
static struct radv_shader_binary_layout radv_shader_binary_get_layout(const struct radv_shader_binary_legacy *b) {
 (void)b; return (struct radv_shader_binary_layout){&stats,"ir","asm",&di};
}
static unsigned attempted, fail_at, live, rtld_open, rtld_closed;
static void *raw_calloc(size_t n) {return calloc(1,n);}
static void raw_free(void *p) {free(p);}
static bool open_fail, section_fail;
struct ac_rtld_binary { int unused; };
static bool radv_open_rtld_binary(int gfx, const struct radv_shader_binary *b, struct ac_rtld_binary *r) {
 (void)gfx; (void)b; (void)r; if(open_fail) return false; rtld_open++; return true;
}
static bool ac_rtld_get_section_by_name(struct ac_rtld_binary *r,const char *n,const char **data,size_t *size) {
 (void)r;(void)n; *data="asm"; *size=3; return !section_fail;
}
static void ac_rtld_close(struct ac_rtld_binary *r) {(void)r;rtld_closed++;}
static void *tracked_malloc(size_t n) {
 if (++attempted==fail_at) return NULL;
 void *p=malloc(n); assert(p);live++;return p;
}
static void *tracked_calloc(size_t n,size_t s) {void *p=tracked_malloc(n*s);if(p)memset(p,0,n*s);return p;}
static char *tracked_strdup(const char *s) {size_t n=strlen(s)+1;void *p=tracked_malloc(n);if(p)memcpy(p,s,n);return p;}
static void tracked_free(void *p) {if(p){assert(live);live--;free(p);}}
#define malloc tracked_malloc
#define calloc tracked_calloc
#define strdup tracked_strdup
#define free tracked_free
void radv_shader_debug_info_finish(struct radv_shader_debug_info *dbg);
'''
code += function('radv_parse_binary_debug_info') + function('radv_shader_debug_info_finish')
code += r'''
static void reset(unsigned fail) {assert(!live);attempted=0;fail_at=fail;rtld_open=rtld_closed=0;}
static void run(const struct radv_compiler_info *ci,const struct radv_shader_binary *binary,unsigned allocations,bool rtld) {
 for(unsigned fail=0;fail<=allocations;fail++) {
  reset(fail);
  char spirv[]="input", nir[]="nir-input", args[]="arg-input";
  struct radv_shader_debug_info dbg={.dump_shader=true,.stages=7,.spirv=spirv,.spirv_size=sizeof(spirv),.nir_string=nir,.args_string=args};
  VkResult r=radv_parse_binary_debug_info(ci,binary,&dbg);
  assert(r==(fail?VK_ERROR_OUT_OF_HOST_MEMORY:VK_SUCCESS));
  assert(dbg.dump_shader && dbg.stages==7);
  assert(dbg.spirv==spirv&&dbg.spirv_size==sizeof(spirv)&&dbg.nir_string==nir&&dbg.args_string==args);
  if(fail) {assert(!dbg.statistics&&!dbg.ir_string&&!dbg.disasm_string&&!dbg.debug_info&&!dbg.debug_info_count);}
  else {
   assert(!strcmp(dbg.ir_string,"ir")&&!strcmp(dbg.disasm_string,"asm"));
   if(!rtld) assert(dbg.statistics->value==42&&dbg.debug_info->value==71&&dbg.debug_info_count==1);
  }
  if(rtld)assert(rtld_open==1&&rtld_closed==1);
  dbg.spirv=dbg.nir_string=dbg.args_string=NULL;
  radv_shader_debug_info_finish(&dbg);assert(!live);
  printf("type=%s fail_at=%u allocations=%u result=%d live=%u\n",rtld?"rtld":"legacy",fail,attempted,r,live);
 }
}
static void decode_cases(void) {
 struct ac_info ac={0};struct radv_compiler_info ci={&ac};
 struct radv_shader_binary_legacy legacy={.stats_size=sizeof(stats),.ir_size=3,.disasm_size=4,.debug_info_size=sizeof(di)};
 run(&ci,&legacy.base,4,false);
 struct radv_shader_binary_rtld rtld={.base.type=RADV_BINARY_TYPE_RTLD,.llvm_ir_size=3};strcpy(rtld.data,"ir");
 run(&ci,&rtld.base,2,true);
 reset(0);struct radv_shader_debug_info empty={0};legacy.stats_size=legacy.ir_size=legacy.disasm_size=legacy.debug_info_size=0;
 assert(radv_parse_binary_debug_info(&ci,&legacy.base,&empty)==VK_SUCCESS&&!attempted&&!live);
 open_fail=true;assert(radv_parse_binary_debug_info(&ci,&rtld.base,&empty)==VK_ERROR_OUT_OF_HOST_MEMORY&&!rtld_open);open_fail=false;
 section_fail=true;assert(radv_parse_binary_debug_info(&ci,&rtld.base,&empty)==VK_ERROR_UNKNOWN&&rtld_open==rtld_closed&&!live);
 puts("PASS: debug allocation rollback, success/empty and RTLD resource cleanup");
}
'''

code += r'''
struct radv_device { struct radv_compiler_info compiler_info; };
struct radv_shader { struct radv_shader_debug_info dbg; unsigned char hash[32]; };
struct blob_reader { const unsigned char *current,*end; bool overrun; };
static unsigned shader_live;
static const void *blob_read_bytes(struct blob_reader *b,size_t n) {
 if(n>(size_t)(b->end-b->current)){b->overrun=true;return NULL;}
 const void *r=b->current;b->current+=n;return r;
}
static void blob_skip_bytes(struct blob_reader *b,size_t n){(void)blob_read_bytes(b,n);}
static void blob_copy_bytes(struct blob_reader *b,void *p,size_t n){const void *s=blob_read_bytes(b,n);if(s&&n)memcpy(p,s,n);}
static uint32_t blob_read_uint32(struct blob_reader *b){uint32_t v=0;blob_copy_bytes(b,&v,4);return v;}
static const char *blob_read_string(struct blob_reader *b){
 const char *s=(const char *)b->current;const char *end=memchr(s,0,b->end-b->current);
 if(!end){b->overrun=true;return NULL;}b->current=(const unsigned char *)end+1;return s;
}
static void radv_shader_create_uncached(struct radv_device *d,const struct radv_shader_binary *b,
 bool r,void *block,void *dbg,struct radv_shader **out){
 (void)d;(void)b;(void)r;(void)block;(void)dbg;*out=raw_calloc(sizeof(**out));assert(*out);shader_live++;
}
static void radv_shader_unref(struct radv_device *d,struct radv_shader *s){
 (void)d;radv_shader_debug_info_finish(&s->dbg);raw_free(s);assert(shader_live);shader_live--;
}
'''
cache = (a.source_root/'src/amd/vulkan/radv_pipeline_cache.c').read_text()
start = cache.index('struct radv_shader *\nradv_shader_deserialize(')
end = cache.index('\nstatic struct vk_pipeline_cache_object *', start)
code += cache[start:end]
code += r'''
static void cache_cases(void) {
 union {max_align_t align; unsigned char data[256];} storage={0};
 struct radv_shader_binary_legacy binary={.base.total_size=sizeof(binary)};
 memcpy(storage.data,&binary,sizeof(binary));
 uint32_t spirv_size=4;size_t n=sizeof(binary);
 memcpy(storage.data+n,&spirv_size,4);n+=4;
 memcpy(storage.data+n,"abcd",4);n+=4;
 memcpy(storage.data+n,"nir",4);n+=4;
 memcpy(storage.data+n,"args",5);n+=5;
 unsigned char hash[32]={17};struct ac_info ac={0};struct radv_device device={.compiler_info.ac=&ac};
 for(unsigned fail=0;fail<=3;fail++) {
  reset(fail);struct blob_reader reader={.current=storage.data,.end=storage.data+n};
  struct radv_shader *shader=radv_shader_deserialize(&device,hash,sizeof(hash),&reader);
  assert(!!shader==!fail);
  if(shader){
   assert(reader.current==reader.end&&!reader.overrun);
   assert(!memcmp(shader->hash,hash,sizeof(hash))&&shader->dbg.spirv_size==4);
   assert(!memcmp(shader->dbg.spirv,"abcd",4)&&!strcmp(shader->dbg.nir_string,"nir")&&!strcmp(shader->dbg.args_string,"args"));
   radv_shader_unref(&device,shader);
  }
  assert(!live&&!shader_live);
  printf("cache_debug fail_at=%u allocations=%u live=%u shaders=%u\n",fail,attempted,live,shader_live);
 }
 for(size_t cut=sizeof(binary)+1;cut<n;cut++) {
  reset(0);struct blob_reader reader={.current=storage.data,.end=storage.data+cut};
  assert(!radv_shader_deserialize(&device,hash,sizeof(hash),&reader));
  assert(!live&&!shader_live);
 }
 puts("PASS: cached SPIR-V/NIR/argument allocation rollback and truncated debug tails");
}
int main(int argc,char **argv) {
 (void)argv;if(argc==1)decode_cases();cache_cases();return 0;
}
'''
with tempfile.TemporaryDirectory() as td:
    td=Path(td); (td/'test.c').write_text(code)
    subprocess.run([os.environ.get('CC','cc'),'-std=c11','-Wall','-Wextra','-Werror','-DUSE_LIBELF','-fsanitize=address,undefined','-fno-omit-frame-pointer',str(td/'test.c'),'-o',str(td/'test')],check=True)
    subprocess.run([str(td/'test')] + (['cache-only'] if a.cache_only else []),check=True)
