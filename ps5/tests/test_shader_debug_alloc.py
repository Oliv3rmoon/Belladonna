#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fault-inject production binary debug decoding (legacy and RTLD adapters)."""
import argparse, os, re, subprocess, tempfile
from pathlib import Path
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--source-root', type=Path, default=Path(__file__).resolve().parents[2])
p.add_argument('--cache-only', action='store_true')
p.add_argument('--malformed-only', action='store_true')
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
#define RADV_BINARY_TYPE_LEGACY 0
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
 uint32_t code_size, exec_size, ir_size, disasm_size, stats_size, debug_info_size;
 unsigned char data[0];
};
struct radv_shader_binary_rtld { struct radv_shader_binary base; unsigned elf_size, llvm_ir_size; unsigned char data[0]; };
struct ac_info { int gfx_level; };
struct radv_compiler_info { struct ac_info *ac; };
static const struct amd_stats stats = {42};
static const struct ac_shader_debug_info di = {71};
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
layout_start = src.index('struct radv_shader_binary_layout {')
layout_end = src.index('\nstatic bool\nradv_shader_binary_upload(', layout_start)
code += src[layout_start:layout_end]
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
 union {max_align_t align; unsigned char data[128];} legacy_storage={0};
 struct radv_shader_binary_legacy *legacy=(void *)legacy_storage.data;
 legacy->stats_size=sizeof(stats);legacy->ir_size=3;legacy->disasm_size=4;legacy->debug_info_size=sizeof(di);
 struct radv_shader_binary_layout layout=radv_shader_binary_get_layout(legacy);
 memcpy(layout.stats,&stats,sizeof(stats));memcpy(layout.ir,"ir",3);
 memcpy(layout.disasm,"asm",4);memcpy(layout.debug_info,&di,sizeof(di));
 run(&ci,&legacy->base,4,false);
 struct {struct radv_shader_binary_rtld header; char data[16];} rtld_storage={.header={.base.type=RADV_BINARY_TYPE_RTLD,.llvm_ir_size=2}};
 struct radv_shader_binary_rtld *rtld=&rtld_storage.header;strcpy((char *)rtld->data,"ir");
 run(&ci,&rtld->base,2,true);
 reset(0);struct radv_shader_debug_info empty={0};legacy->stats_size=legacy->ir_size=legacy->disasm_size=legacy->debug_info_size=0;
 assert(radv_parse_binary_debug_info(&ci,&legacy->base,&empty)==VK_SUCCESS&&!attempted&&!live);
 open_fail=true;assert(radv_parse_binary_debug_info(&ci,&rtld->base,&empty)==VK_ERROR_OUT_OF_HOST_MEMORY&&!rtld_open);open_fail=false;
 section_fail=true;assert(radv_parse_binary_debug_info(&ci,&rtld->base,&empty)==VK_ERROR_UNKNOWN&&rtld_open==rtld_closed&&!live);section_fail=false;
 puts("PASS: debug allocation rollback, success/empty and RTLD resource cleanup");
}
'''

code += r'''
struct radv_device { struct radv_compiler_info compiler_info; };
struct radv_shader { struct radv_shader_debug_info dbg; unsigned char hash[32]; };
struct blob_reader { const unsigned char *current,*end; bool overrun; };
static unsigned shader_live, shader_create_calls;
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
 (void)d;(void)r;(void)block;(void)dbg;shader_create_calls++;
 /* Model the full-binary read performed by the production shader hash. */
 volatile unsigned char checksum=0;
 for(size_t i=0;i<b->total_size;i++)checksum^=((const unsigned char *)b)[i];
 (void)checksum;*out=raw_calloc(sizeof(**out));assert(*out);shader_live++;
}
static void radv_shader_unref(struct radv_device *d,struct radv_shader *s){
 (void)d;radv_shader_debug_info_finish(&s->dbg);raw_free(s);assert(shader_live);shader_live--;
}
'''
cache = (a.source_root/'src/amd/vulkan/radv_pipeline_cache.c').read_text()
start = cache.index('struct radv_shader *\nradv_shader_deserialize(')
if 'static bool\nradv_shader_binary_has_valid_layout(' in cache:
    start = cache.index('static bool\nradv_shader_binary_has_valid_layout(')
end = cache.index('\nstatic struct vk_pipeline_cache_object *', start)
code += cache[start:end]
code += r'''
static unsigned rejected;
static void reject_cache(const void *data,size_t size,const void *key,size_t key_size,bool overrun) {
 unsigned char *copy=raw_calloc(size?size:1);
 if(size)memcpy(copy,data,size);
 struct ac_info ac={0};struct radv_device device={.compiler_info.ac=&ac};
 struct blob_reader reader={.current=copy,.end=copy+size,.overrun=overrun};
 unsigned before=shader_create_calls;
 reset(0);
 assert(!radv_shader_deserialize(&device,key,key_size,&reader));
 assert(shader_create_calls==before&&!live&&!shader_live&&!attempted);
 raw_free(copy);rejected++;
}
static void malformed_cases(void) {
 struct radv_shader_binary_legacy binary={.base.total_size=sizeof(binary)};
 unsigned char hash[32]={17};
 /* Exact allocations make reads beyond each truncated extent visible to ASan. */
 for(size_t n=0;n<sizeof(binary);n++)
  reject_cache(&binary,n,hash,sizeof(hash),false);
 for(size_t n=0;n<sizeof(binary.base);n++) {
  binary.base.total_size=n;
  reject_cache(&binary,sizeof(binary),hash,sizeof(hash),false);
 }
 binary.base.total_size=sizeof(binary)+1;
 reject_cache(&binary,sizeof(binary),hash,sizeof(hash),false);
 binary.base.total_size=UINT32_MAX;
 reject_cache(&binary,sizeof(binary),hash,sizeof(hash),false);
 binary.base.total_size=sizeof(binary);
 for(size_t n=0;n<=64;n++) if(n!=sizeof(hash))
  reject_cache(&binary,sizeof(binary),hash,n,false);
 reject_cache(&binary,sizeof(binary),NULL,sizeof(hash),false);
 reject_cache(&binary,sizeof(binary),hash,sizeof(hash),true);
 /* A fully present blob can still have a short typed header or invalid sections. */
 for(size_t n=sizeof(binary.base);n<sizeof(binary);n++) {
  binary.base.total_size=n;
  reject_cache(&binary,n,hash,sizeof(hash),false);
 }
 binary.base.total_size=sizeof(binary);
 binary.base.type=UINT32_MAX;reject_cache(&binary,sizeof(binary),hash,sizeof(hash),false);binary.base.type=0;
 uint32_t *sizes[]={&binary.stats_size,&binary.code_size,&binary.ir_size,&binary.disasm_size,&binary.debug_info_size};
 for(unsigned i=0;i<sizeof(sizes)/sizeof(sizes[0]);i++) {
  *sizes[i]=UINT32_MAX;reject_cache(&binary,sizeof(binary),hash,sizeof(hash),false);*sizes[i]=0;
 }
 binary.exec_size=1;reject_cache(&binary,sizeof(binary),hash,sizeof(hash),false);binary.exec_size=0;
 printf("PASS: %u malformed cache extents/keys rejected before shader creation or allocation\n",rejected);
}
static void section_cases(void) {
 union {max_align_t align; unsigned char data[256];} storage={0};
 struct radv_shader_binary_legacy *bin=(void *)storage.data;
 unsigned char hash[32]={17};struct ac_info ac={0};struct radv_device device={.compiler_info.ac=&ac};
 bin->base.type=RADV_BINARY_TYPE_LEGACY;
 bin->stats_size=sizeof(stats);bin->code_size=bin->exec_size=4;
 bin->ir_size=3;bin->disasm_size=4;bin->debug_info_size=sizeof(di);
 size_t n=sizeof(*bin)+sizeof(stats)+4+3+4+sizeof(di);bin->base.total_size=n;
 size_t ir=sizeof(*bin)+sizeof(stats)+4,disasm=ir+3;
 memcpy(storage.data+ir,"ir",3);memcpy(storage.data+disasm,"asm",4);
 reset(0);struct blob_reader reader={.current=storage.data,.end=storage.data+n};
 struct radv_shader *s=radv_shader_deserialize(&device,hash,sizeof(hash),&reader);
 assert(s&&reader.current==reader.end&&!reader.overrun);
 assert(!strcmp(s->dbg.ir_string,"ir")&&!strcmp(s->dbg.disasm_string,"asm")&&s->dbg.debug_info_count==1);
 radv_shader_unref(&device,s);assert(!live&&!shader_live);
 storage.data[ir+2]='x';reject_cache(storage.data,n,hash,sizeof(hash),false);storage.data[ir+2]=0;
 storage.data[disasm+3]='x';reject_cache(storage.data,n,hash,sizeof(hash),false);storage.data[disasm+3]=0;
 /* Keep the total size consistent while corrupting the fixed-record lengths. */
 bin->stats_size--;bin->code_size++;reject_cache(storage.data,n,hash,sizeof(hash),false);bin->stats_size++;bin->code_size--;
 bin->debug_info_size--;bin->code_size++;reject_cache(storage.data,n,hash,sizeof(hash),false);
 memset(&storage,0,sizeof(storage));
 struct radv_shader_binary_rtld *rtld=(void *)storage.data;
 rtld->base.type=RADV_BINARY_TYPE_RTLD;rtld->elf_size=4;rtld->llvm_ir_size=2;
 n=sizeof(*rtld)+4+2+1;rtld->base.total_size=n;memcpy(rtld->data,"ELF!ir",7);
 reset(0);reader=(struct blob_reader){.current=storage.data,.end=storage.data+n};
 s=radv_shader_deserialize(&device,hash,sizeof(hash),&reader);
 assert(s&&!strcmp(s->dbg.ir_string,"ir")&&reader.current==reader.end);radv_shader_unref(&device,s);assert(!live&&!shader_live);
 storage.data[n-1]='x';reject_cache(storage.data,n,hash,sizeof(hash),false);storage.data[n-1]=0;
 rtld->base.total_size--;reject_cache(storage.data,n-1,hash,sizeof(hash),false);rtld->base.total_size++;
 rtld->elf_size=UINT32_MAX;reject_cache(storage.data,n,hash,sizeof(hash),false);rtld->elf_size=4;
 rtld->llvm_ir_size=UINT32_MAX;reject_cache(storage.data,n,hash,sizeof(hash),false);
 /* LLVM always reserves a trailing byte, including when IR output is absent. */
 rtld->llvm_ir_size=0;rtld->base.total_size=sizeof(*rtld)+4+1;
 reset(0);reader=(struct blob_reader){.current=storage.data,.end=storage.data+rtld->base.total_size};
 s=radv_shader_deserialize(&device,hash,sizeof(hash),&reader);
 assert(s&&!s->dbg.ir_string&&reader.current==reader.end);radv_shader_unref(&device,s);assert(!live&&!shader_live);
 puts("PASS: legacy/RTLD valid section layouts, bounded strings, fixed records and overflow rejection");
}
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
 if(argc>1&&!strcmp(argv[1],"malformed-only")){malformed_cases();return 0;}
 if(argc==1){decode_cases();}
 cache_cases();
 malformed_cases();
 section_cases();
 return 0;
}
'''
with tempfile.TemporaryDirectory() as td:
    td=Path(td); (td/'test.c').write_text(code)
    subprocess.run([os.environ.get('CC','cc'),'-std=c11','-Wall','-Wextra','-Werror','-DUSE_LIBELF','-fsanitize=address,undefined','-fno-omit-frame-pointer',str(td/'test.c'),'-o',str(td/'test')],check=True)
    subprocess.run([str(td/'test')] + (['malformed-only'] if a.malformed_only else ['cache-only'] if a.cache_only else []),check=True)
