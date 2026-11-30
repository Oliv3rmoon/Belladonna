#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Production chunk recording with allocation fault injection and wide counters."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile
from test_submission import function
ROOT = Path(__file__).resolve().parents[2]
PRELUDE = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include "util/macros.h"
static bool fail_words, fail_metadata;
static unsigned live_words;
static void *words_alloc(size_t n) {
   if (fail_words) return NULL;
   void *p=malloc(n); if(p) live_words++; return p;
}
static void words_free(void *p) { if(p) {assert(live_words); live_words--; free(p);} }
static void *metadata_alloc(void *p,size_t n) {return fail_metadata?NULL:realloc(p,n);}
#define realloc metadata_alloc
#include "util/u_dynarray.h"
#undef realloc
unsigned util_dynarray_is_data_stack_allocated;
void *reralloc_size(const void *ctx,void *p,size_t n) {(void)ctx;(void)p;(void)n;abort();}
void ralloc_free(void *p) {(void)p;abort();}
typedef int VkResult;
#define VK_SUCCESS 0
#define VK_ERROR_OUT_OF_HOST_MEMORY -1
struct ac_cmdbuf {uint32_t *buf; uint32_t cdw,max_dw,reserved_dw;bool recording_failed;};
enum amd_ip_type {AMD_IP_GFX};
#define radv_ps5_cs(p) ((struct radv_ps5_cs *)(p))
#define malloc words_alloc
#define free words_free
'''
TESTS = r'''
#undef malloc
#undef free
int main(int argc,char **argv) {
 assert(argc==2); const char *test=argv[1];
 struct radv_ps5_cs cs={0}; util_dynarray_init(&cs.chunks,NULL);
 assert(radv_ps5_cs_alloc(&cs,4));
 const uint32_t first[]={1,2,3,4}, next[]={5,6,7};
 radv_ps5_cs_append(&cs,first,4);
 uint32_t *old=cs.base.buf;
 if(!strcmp(test,"words-oom")||!strcmp(test,"metadata-oom")) {
   fail_words=!strcmp(test,"words-oom"); fail_metadata=!strcmp(test,"metadata-oom");
   radv_ps5_cs_append(&cs,next,3);
   assert(cs.status==VK_ERROR_OUT_OF_HOST_MEMORY);
   assert(cs.base.buf==old && cs.base.max_dw==4 && cs.base.cdw==0);
   assert(!memcmp(old,first,sizeof(first)));
   assert(util_dynarray_num_elements(&cs.chunks,struct radv_ps5_cs_chunk)==0);
   radv_ps5_cs_append(&cs,NULL,UINT32_MAX); /* sticky failure must not read */
   assert(!memcmp(old,first,sizeof(first)));
 } else if(!strcmp(test,"success")) {
   radv_ps5_cs_append(&cs,next,3);
   assert(cs.status==VK_SUCCESS && cs.words_in_chunks==4 && cs.base.cdw==3);
   assert(util_dynarray_num_elements(&cs.chunks,struct radv_ps5_cs_chunk)==1);
   assert(!memcmp(old,first,sizeof(first)) && !memcmp(cs.base.buf,next,sizeof(next)));
   radv_ps5_cs_split(&cs.base);
   assert(cs.split_at==7 && cs.buf_starts_submission);
 } else if(!strcmp(test,"wide-counter")) {
   cs.words_in_chunks=(uint64_t)UINT32_MAX-1;
   const uint64_t expected=(uint64_t)cs.words_in_chunks+cs.base.cdw;
   assert(radv_ps5_cs_words(&cs)==expected);
   radv_ps5_cs_split(&cs.base);
   assert(cs.split_at==expected);
   assert(!radv_ps5_cs_split_due(&cs.base));
   cs.words_in_chunks+=RADV_PS5_SPLIT_DUE_DW;
   assert(!radv_ps5_cs_split_due(&cs.base));
   radv_ps5_cs_append(&cs,next,1);
   assert(radv_ps5_cs_split_due(&cs.base));
 } else abort();
 radv_ps5_cs_free_chunks(&cs); util_dynarray_fini(&cs.chunks); words_free(cs.base.buf);
 assert(live_words==0); puts(test); return 0;
}
'''
def main():
 p=argparse.ArgumentParser();p.add_argument('--source-root',type=Path,default=ROOT);a=p.parse_args()
 base=a.source_root/'src/amd/vulkan/winsys/ps5'
 s=(base/'radv_ps5_cs.c').read_text();h=(base/'radv_ps5_winsys.h').read_text()
 code=PRELUDE
 for name in ('radv_ps5_cs_chunk','radv_ps5_cs'):
  code+=re.search(r'struct '+name+r' \{.*?\n\};',h,re.S)[0]+'\n'
 for name in ('RADV_PS5_CS_MAX_CHUNK_DW','RADV_PS5_SPLIT_DUE_DW'):
  code+=re.search(r'^#define '+name+r' .*',s,re.M)[0]+'\n'
 for name in ('radv_ps5_cs_alloc','radv_ps5_cs_free_chunks','radv_ps5_cs_grow','radv_ps5_cs_words','radv_ps5_cs_append','radv_ps5_cs_split_due','radv_ps5_cs_split'):
  code+=function(s,name)
 code+=TESTS
 with tempfile.TemporaryDirectory(prefix='belladonna-recording-') as tmp:
  src=Path(tmp)/'test.c';exe=Path(tmp)/'test';src.write_text(code)
  subprocess.run([os.environ.get('CC','cc'),'-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',str(ROOT/'src'),str(src),'-o',str(exe)],check=True)
  failed=False
  for case in ('words-oom','metadata-oom','success','wide-counter'):
   r=subprocess.run([str(exe),case],capture_output=True,text=True,timeout=10)
   print(('FAIL ' if r.returncode else 'PASS ')+case,flush=True)
   if r.returncode: failed=True;print(r.stderr,flush=True)
  raise SystemExit(failed)
if __name__=='__main__':main()
