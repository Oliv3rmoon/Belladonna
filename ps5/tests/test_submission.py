#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile production submission functions with real Mesa dynarrays and fault injection.

--source-root permits testing an older checkout; --only piece-oom reproduces
the old unchecked dynarray append without requiring newer helper functions.
Native queue claims, waits, and submissions are observed stubs, not GPU tests.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def function(text, name, required=True):
    match = re.search(r"static (?:bool|void|VkResult|uint32_t \*|uint32_t|uint64_t)\n" + name + r"\(", text)
    if not match:
        if not required:
            return ""
        raise RuntimeError("Missing production function " + name)
    start = text.index("{", match.start())
    end, depth = start + 1, 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[match.start():end] + "\n"


PRELUDE = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "util/macros.h"
static unsigned alloc_calls, fail_alloc, live_allocations;
static void *test_malloc(size_t size) {
   alloc_calls++;
   if (fail_alloc && alloc_calls == fail_alloc) return NULL;
   void *p = malloc(size);
   if (p) live_allocations++;
   return p;
}
static void *test_realloc(void *old, size_t size) {
   alloc_calls++;
   if (fail_alloc && alloc_calls == fail_alloc) return NULL;
   const bool initial = old == NULL;
   void *p = realloc(old, size);
   if (p && initial) live_allocations++;
   return p;
}
static void test_free(void *p) {
   if (p) { assert(live_allocations); live_allocations--; free(p); }
}
#define malloc test_malloc
#define realloc test_realloc
#define free test_free
#include "util/u_dynarray.h"
#undef malloc
#undef realloc
#undef free
unsigned util_dynarray_is_data_stack_allocated;
void *reralloc_size(const void *ctx, void *ptr, size_t bytes) {
   (void)ctx; (void)ptr; (void)bytes; assert(false); return NULL;
}
void ralloc_free(void *p) { (void)p; assert(false); }
typedef int VkResult;
#define VK_SUCCESS 0
#define VK_ERROR_OUT_OF_HOST_MEMORY -1
#define VK_ERROR_OUT_OF_DEVICE_MEMORY -2
#define VK_ERROR_DEVICE_LOST -4
#define VK_ERROR_FEATURE_NOT_PRESENT -8
#define AMD_IP_GFX 0
#define OS_TIMEOUT_INFINITE UINT64_MAX
#define p_atomic_set(p,v) (*(p)=(v))
#define G_03093C_OFFCHIP_GRANULARITY_GFX103(v) ((v) & 3)
#define G_03093C_OFFCHIP_BUFFERING_GFX103(v) ((v) >> 2)
#define PKT3_RELEASE_MEM 0x49
#define PKT3(op,n,p) (0xc0000000u | ((n)<<16) | ((op)<<8) | (p))
struct ac_cmdbuf { uint32_t *buf; uint32_t cdw, max_dw; };
struct radv_ps5_cs_chunk { uint32_t *words; uint32_t cdw, max_dw; bool starts_submission; };
struct radv_ps5_cs {
   struct ac_cmdbuf base;
   struct util_dynarray chunks;
   uint32_t words_in_chunks;
   bool buf_starts_submission;
   VkResult status;
};
#define radv_ps5_cs(p) ((struct radv_ps5_cs *)(p))
struct radv_ps5_queue {
   int submit_lock;
   uint64_t submitted_seq, tess_factor_ring_va;
   uint32_t tess_factor_ring_size;
   bool hs_offchip_param_set, lost;
   volatile uint32_t *marker;
};
struct radv_ps5_winsys {
   struct radv_ps5_queue *queue;
   struct {uint32_t hs_offchip_param;} info;
};
struct radv_ps5_ctx {
   struct radv_ps5_winsys *ws;
   uint64_t tess_factor_ring_va;
   uint32_t tess_factor_ring_size;
   bool queue_used[1][1];
};
struct radeon_winsys_ctx { int unused; };
struct vk_sync_wait {int unused;};
struct vk_sync_signal {int unused;};
struct radv_winsys_submit_info {
   unsigned ip_type, queue_index;
   struct ac_cmdbuf **cs_array, **initial_preamble_cs, **continue_preamble_cs, **postamble_cs;
   unsigned cs_count, initial_preamble_count, continue_preamble_count, postamble_count;
};
static unsigned locks, claims, waits_called, tf_calls, hs_calls, submits, signals, loss_checks, lose_at;
static bool wait_ok=true, claim_ok=true, claim_lost;
static int tf_result, hs_result, wait_submit_result, fail_submit;
static uint64_t depends, signaled, tick;
static uint32_t *claim_words;
static uint32_t claimed_count, submit_lengths[16], submit_offsets[16];
static void simple_mtx_lock(int *p) { assert(!*p); *p=1; locks++; }
static void simple_mtx_unlock(int *p) { assert(*p); *p=0; }
static bool radv_ps5_queue_is_lost(struct radv_ps5_queue *q) {
   loss_checks++;
   if (lose_at && loss_checks==lose_at) q->lost=true;
   return q->lost;
}
static void radv_ps5_queue_set_lost(struct radv_ps5_queue *q) { q->lost=true; }
static bool radv_ps5_queue_wait_seq(struct radv_ps5_queue *q, uint64_t seq, uint64_t timeout) {
   assert(q->submit_lock && seq==q->submitted_seq && timeout==OS_TIMEOUT_INFINITE);
   waits_called++; return wait_ok;
}
static int radv_ps5_set_tess_factor_ring(uint64_t va, uint32_t size) {
   assert(va && size); tf_calls++; return tf_result;
}
static int radv_ps5_set_hs_offchip_param(uint32_t gran, uint32_t buffers) {
   assert(gran==2 && buffers==9); hs_calls++; return hs_result;
}
static VkResult radv_ps5_sync_wait_submitted(uint32_t n, const struct vk_sync_wait *w, uint64_t *out) {
   (void)n; (void)w; *out=depends; return wait_submit_result;
}
static void radv_ps5_sync_signal_seq(uint32_t n, const struct vk_sync_signal *s, uint64_t seq) {
   (void)n; (void)s; signals++; signaled=seq;
}
static uint64_t os_time_get_nano(void) {return ++tick;}
static uint32_t *radv_ps5_queue_claim(struct radv_ps5_queue *q, uint32_t count, uint64_t seq) {
   assert(q->submit_lock && seq==q->submitted_seq+1); claims++; claimed_count=count;
   if (claim_lost) {q->lost=true; return NULL;}
   if (!claim_ok) return NULL;
   assert(!claim_words); claim_words=calloc(count,sizeof(uint32_t)); assert(claim_words);
   return claim_words;
}
static int radv_ps5_submit(uint32_t *words, uint32_t count, volatile uint32_t *marker, uint32_t seq) {
   (void)marker; assert(seq==8 && submits<16);
   submit_offsets[submits]=(uint32_t)(words-claim_words);
   submit_lengths[submits]=count;
   submits++; return (int)submits==fail_submit ? -55 : 0;
}
static void radv_ps5_record_submission(struct radv_ps5_queue *q, uint32_t count, uint32_t parts,
  uint32_t nw, uint32_t ns, uint32_t index, uint64_t dep) {
   (void)nw; (void)ns; (void)index;
   assert(q->submit_lock && count==claimed_count && parts>=submits && dep==depends);
}
static void radv_ps5_note_submission(uint32_t n, uint64_t a, uint64_t b) {(void)n;(void)a;(void)b;}
'''

TESTS = r'''
static uint32_t marker, value=0xa0a0a0a0;
static struct radv_ps5_queue queue;
static struct radv_ps5_winsys ws;
static struct radv_ps5_ctx ctx;
static struct radv_ps5_cs main_cs, pre, cont, post;
static struct ac_cmdbuf *mains[1], *pres[1], *conts[1], *posts[1];
static struct radv_winsys_submit_info info;
static void init_cs(struct radv_ps5_cs *cs) {
   *cs=(struct radv_ps5_cs){.base={&value,1,1}};
}
static void setup(void) {
   queue=(struct radv_ps5_queue){.submitted_seq=7,.marker=&marker};
   ws=(struct radv_ps5_winsys){.queue=&queue,.info={.hs_offchip_param=(9<<2)|2}};
   ctx=(struct radv_ps5_ctx){.ws=&ws};
   init_cs(&main_cs); init_cs(&pre); init_cs(&cont); init_cs(&post);
   mains[0]=&main_cs.base; pres[0]=&pre.base; conts[0]=&cont.base; posts[0]=&post.base;
   info=(struct radv_winsys_submit_info){.cs_array=mains,.cs_count=1};
}
static VkResult submit(void) {
   VkResult r=radv_ps5_cs_submit((struct radeon_winsys_ctx *)&ctx,&info,0,NULL,0,NULL);
   assert(!queue.submit_lock && live_allocations==0);
   return r;
}
static void plan_tests(void) {
#if HAS_PLAN
   struct radv_ps5_unit u[3]={{0}};
   struct util_dynarray units;
   util_dynarray_init_from_stack(&units,u,sizeof(u)); units.size=sizeof(u);
   uint32_t count=123; unsigned parts=123;
   const uint64_t room=RADV_PS5_SUBMIT_MAX_DW-RADV_PS5_COMPLETION_WORDS;
   u[0].words=room-3; u[1].words=1; u[2].words=2;
   assert(radv_ps5_plan_units(&units,3,&count,&parts));
   assert(parts==2 && u[1].starts_part && !u[2].starts_part);
   assert(count==room+6+RADV_PS5_COMPLETION_WORDS);
   u[0].words=room-2;
   assert(!radv_ps5_plan_units(&units,3,&count,&parts));
   assert(!radv_ps5_plan_units(&units,room+1,&count,&parts));
   u[0].words=UINT64_MAX;
   assert(!radv_ps5_plan_units(&units,0,&count,&parts));
   const unsigned n=(unsigned)(UINT32_MAX/room)+2;
   struct radv_ps5_unit *many=calloc(n,sizeof(*many)); assert(many);
   for(unsigned i=0;i<n;i++) many[i].words=room;
   util_dynarray_init_from_stack(&units,many,n*sizeof(*many)); units.size=n*sizeof(*many);
   assert(!radv_ps5_plan_units(&units,0,&count,&parts));
   free(many);
#else
   assert(!"baseline has no isolated planning helper");
#endif
}
int main(int argc,char **argv) {
   assert(argc==2); setup(); const char *test=argv[1];
   if (!strcmp(test,"piece-oom")) {
      struct util_dynarray pieces; util_dynarray_init(&pieces,NULL); fail_alloc=1;
#if PIECES_RETURNS_BOOL
      assert(!radv_ps5_stream_pieces(&main_cs,&pieces));
#else
      radv_ps5_stream_pieces(&main_cs,&pieces);
#endif
      assert(!pieces.size && !pieces.data && !live_allocations);
   } else if (!strcmp(test,"piece-order")) {
      struct radv_ps5_cs_chunk saved[]={{&value,1,1,false},{NULL,0,0,false},{NULL,0,0,true}};
      util_dynarray_init_from_stack(&main_cs.chunks,saved,sizeof(saved));main_cs.chunks.size=sizeof(saved);
      main_cs.buf_starts_submission=true;
      struct util_dynarray pieces;util_dynarray_init(&pieces,NULL);
      radv_ps5_stream_pieces(&main_cs,&pieces);
      assert(util_dynarray_num_elements(&pieces,struct radv_ps5_cs_chunk)==3);
      struct radv_ps5_cs_chunk *p=pieces.data;
      assert(p[0].words==&value && p[0].cdw==1 && !p[0].starts_submission);
      assert(!p[1].cdw && p[1].starts_submission);
      assert(p[2].words==&value && p[2].starts_submission);
      util_dynarray_fini(&pieces); assert(!live_allocations);
   } else if (!strcmp(test,"count-64bit")) {
      struct radv_ps5_cs_chunk saved[]={{NULL,UINT32_MAX,UINT32_MAX,false}};
      util_dynarray_init_from_stack(&main_cs.chunks,saved,sizeof(saved));main_cs.chunks.size=sizeof(saved);
      main_cs.base.cdw=UINT32_MAX;main_cs.words_in_chunks=UINT32_MAX;
      const uint64_t counted=radv_ps5_count_streams(mains,1);
      assert(counted==UINT64_C(2)*UINT32_MAX);
   } else if (!strcmp(test,"plan-boundaries")) {
      plan_tests();
   } else if (!strcmp(test,"short-submit-stack")) {
      uint32_t tail=0x12345678, end=0x87654321;
      pre.base.buf=&tail; post.base.buf=&end;
      info.initial_preamble_cs=pres;info.initial_preamble_count=1;
      info.postamble_cs=posts;info.postamble_count=1;
      fail_alloc=1;
      assert(submit()==VK_SUCCESS && alloc_calls==0);
      assert(claims==1 && submits==1 && signals==1);
      assert(claimed_count==3+RADV_PS5_COMPLETION_WORDS);
      assert(claim_words[0]==tail && claim_words[1]==value && claim_words[2]==end);
      assert(claim_words[claimed_count-3]==8);
   } else if (!strcmp(test,"heap-fallback")) {
      struct radv_ps5_cs_chunk saved[9];
      uint32_t data[9];
      for(unsigned i=0;i<ARRAY_SIZE(saved);i++) {
         data[i]=i;
         saved[i]=(struct radv_ps5_cs_chunk){&data[i],1,1,true};
      }
      main_cs.buf_starts_submission=true;
      util_dynarray_init_from_stack(&main_cs.chunks,saved,sizeof(saved));main_cs.chunks.size=sizeof(saved);
      assert(submit()==VK_SUCCESS && alloc_calls==2);
      assert(claims==1 && submits==1 && signals==1);
      assert(claimed_count==ARRAY_SIZE(saved)+1+RADV_PS5_COMPLETION_WORDS);
      assert(!memcmp(claim_words,data,sizeof(data)) && claim_words[ARRAY_SIZE(saved)]==value);
   } else if (!strcmp(test,"oom-partial-pieces")) {
      struct radv_ps5_cs_chunk saved[16];
      for(unsigned i=0;i<ARRAY_SIZE(saved);i++)
         saved[i]=(struct radv_ps5_cs_chunk){&value,1,1,false};
      util_dynarray_init_from_stack(&main_cs.chunks,saved,sizeof(saved));main_cs.chunks.size=sizeof(saved);
      fail_alloc=2;
      assert(submit()==VK_ERROR_OUT_OF_HOST_MEMORY);
      assert(!claims && !submits && !signals && queue.submitted_seq==7 && !queue.lost);
   } else if (!strncmp(test,"oom-",4)) {
      const unsigned room=RADV_PS5_SUBMIT_MAX_DW-RADV_PS5_COMPLETION_WORDS;
      uint32_t *data=calloc(room,sizeof(*data)); assert(data);
      struct radv_ps5_cs_chunk saved[8];
      for(unsigned i=0;i<ARRAY_SIZE(saved);i++)
         saved[i]=(struct radv_ps5_cs_chunk){&value,1,1,true};
      saved[0]=(struct radv_ps5_cs_chunk){data,room,room,true};
      main_cs.buf_starts_submission=true;
      util_dynarray_init_from_stack(&main_cs.chunks,saved,sizeof(saved));main_cs.chunks.size=sizeof(saved);
      fail_alloc=(unsigned)atoi(test+4);
      assert(submit()==VK_ERROR_OUT_OF_HOST_MEMORY);
      assert(!claims && !submits && !signals && queue.submitted_seq==7 && !queue.lost);
      free(data);
   } else if (!strncmp(test,"invalid-",8)) {
      pre.status=cont.status=post.status=VK_ERROR_OUT_OF_HOST_MEMORY;
      if (!strcmp(test+8,"main")) main_cs.status=VK_ERROR_OUT_OF_HOST_MEMORY;
      if (!strcmp(test+8,"pre")) {info.initial_preamble_cs=pres;info.initial_preamble_count=1;}
      if (!strcmp(test+8,"continue")) {info.continue_preamble_cs=conts;info.continue_preamble_count=1;}
      if (!strcmp(test+8,"post")) {info.postamble_cs=posts;info.postamble_count=1;}
      assert(submit()==VK_ERROR_OUT_OF_HOST_MEMORY);
      assert(!locks && !claims && !submits && !signals);
   } else if (!strncmp(test,"tess-",5)) {
      ctx.tess_factor_ring_va=0x100000;ctx.tess_factor_ring_size=4096;
      if (!strcmp(test+5,"drain")) wait_ok=false;
      if (!strcmp(test+5,"set")) tf_result=-1;
      if (!strcmp(test+5,"offchip")) hs_result=-1;
      if (!strcmp(test+5,"success")) {
         assert(submit()==VK_SUCCESS);
         assert(queue.tess_factor_ring_va==ctx.tess_factor_ring_va && queue.tess_factor_ring_size==4096);
         assert(queue.hs_offchip_param_set && waits_called==1 && tf_calls==1 && hs_calls==1);
      } else {
         assert(submit()==VK_ERROR_DEVICE_LOST);
         assert(!claims && !submits && !signals && queue.lost && !queue.hs_offchip_param_set);
         if (hs_result) assert(queue.tess_factor_ring_va==ctx.tess_factor_ring_va && tf_calls==1 && hs_calls==1);
         else assert(queue.tess_factor_ring_va==0 && queue.tess_factor_ring_size==0 && !hs_calls);
         if (!wait_ok) assert(!tf_calls);
      }
   } else if (!strcmp(test,"claim-oom") || !strcmp(test,"claim-lost")) {
      claim_ok=false;claim_lost=!strcmp(test,"claim-lost");
      assert(submit()==(claim_lost?VK_ERROR_DEVICE_LOST:VK_ERROR_OUT_OF_DEVICE_MEMORY));
      assert(claims==1 && !submits && !signals && queue.submitted_seq==7);
   } else if (!strcmp(test,"wait-error")) {
      wait_submit_result=VK_ERROR_DEVICE_LOST;
      assert(submit()==VK_ERROR_DEVICE_LOST); assert(!locks && !claims && !submits && !signals);
   } else if (!strcmp(test,"lost-queue")) {
      queue.lost=true;
      assert(submit()==VK_ERROR_DEVICE_LOST);assert(!claims && !submits && !signals);
   } else if (!strncmp(test,"lost-at-",8)) {
      lose_at=(unsigned)atoi(test+8);
      assert(submit()==VK_ERROR_DEVICE_LOST);
      assert(queue.lost && !signals && !ctx.queue_used[0][0]);
      assert(claims==(lose_at>=3) && submits==(lose_at==5));
      assert(queue.submitted_seq==(lose_at>=4?8:7));
   } else if (!strcmp(test,"empty-submit")) {
      info.cs_count=0;depends=9;
      assert(submit()==VK_SUCCESS);assert(!claims && !submits && signals==1 && signaled==9);
   } else if (!strcmp(test,"multipart") || !strcmp(test,"multipart-failure")) {
      const uint32_t first=RADV_PS5_SUBMIT_MAX_DW-RADV_PS5_COMPLETION_WORDS-1;
      uint32_t *data=malloc((size_t)first*4);assert(data);
      for(unsigned i=0;i<first;i++) data[i]=i;
      struct radv_ps5_cs_chunk saved[]={{data,first,first,false},{NULL,0,0,true}};
      util_dynarray_init_from_stack(&main_cs.chunks,saved,sizeof(saved));main_cs.chunks.size=sizeof(saved);
      uint32_t tail[]={0x12345678,0x87654321};main_cs.base=(struct ac_cmdbuf){tail,2,2};
      info.initial_preamble_cs=pres;info.initial_preamble_count=1;
      info.postamble_cs=posts;info.postamble_count=1;
      if(!strcmp(test,"multipart-failure")) fail_submit=2;
      assert(submit()==(fail_submit?VK_ERROR_DEVICE_LOST:VK_SUCCESS));
      assert(claims==1 && submits==2 && queue.submitted_seq==8);
      assert(submit_offsets[0]==0 && submit_lengths[0]==first+1);
      assert(submit_offsets[1]==first+1 && submit_lengths[1]==1+2+1+RADV_PS5_COMPLETION_WORDS);
      assert(claim_words[0]==value && claim_words[first+1]==value);
      assert(!memcmp(claim_words+1,data,(size_t)first*4));
      assert(!memcmp(claim_words+first+2,tail,sizeof(tail)) && claim_words[first+4]==value);
      assert(claim_words[claimed_count-3]==8);
      if(fail_submit) assert(queue.lost && !signals && !ctx.queue_used[0][0]);
      else assert(!queue.lost && signals==1 && signaled==8 && ctx.queue_used[0][0]);
      free(data);
   } else {assert(false);}
   free(claim_words); puts(test);return 0;
}
'''

CASES = ("piece-oom", "piece-order", "count-64bit", "plan-boundaries", "short-submit-stack", "heap-fallback",
         "oom-1", "oom-2", "oom-3", "oom-partial-pieces",
         "invalid-main", "invalid-pre", "invalid-continue", "invalid-post", "tess-drain", "tess-set",
         "tess-offchip", "tess-success", "claim-oom", "claim-lost", "wait-error", "lost-queue",
         "empty-submit", "multipart", "multipart-failure", "lost-at-2", "lost-at-3", "lost-at-4", "lost-at-5")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--source", type=Path, help="alternate cs.c; use current root's unchanged utility headers")
    parser.add_argument("--only", choices=CASES)
    args = parser.parse_args()
    text = (args.source or args.source_root / "src/amd/vulkan/winsys/ps5/radv_ps5_cs.c").read_text()
    source = PRELUDE
    for name in ("RADV_PS5_SUBMIT_MAX_DW", "RADV_PS5_COMPLETION_WORDS", "RADV_PS5_COMPLETION_EVENT", "RADV_PS5_COMPLETION_GCR"):
        source += re.search(r"^#define " + name + r" .*", text, re.M)[0] + "\n"
    source += re.search(r"struct radv_ps5_unit \{.*?\n\};", text, re.S)[0] + "\n"
    source += "#define HAS_PLAN " + str(int("radv_ps5_plan_units(" in text)) + "\n"
    source += "#define PIECES_RETURNS_BOOL " + str(int("static bool\nradv_ps5_stream_pieces" in text)) + "\n"
    for name in ("radv_ps5_cs_words", "radv_ps5_completion_words", "radv_ps5_stream_pieces", "radv_ps5_count_streams",
                 "radv_ps5_validate_streams", "radv_ps5_plan_units", "radv_ps5_copy_streams", "radv_ps5_prepare_tess",
                 "radv_ps5_cs_submit"):
        source += function(text, name, name not in {"radv_ps5_validate_streams", "radv_ps5_plan_units", "radv_ps5_prepare_tess"})
    source += TESTS
    failed = []
    with tempfile.TemporaryDirectory(prefix="belladonna-submission-") as temp:
        src, exe = Path(temp) / "test.c", Path(temp) / "test"
        src.write_text(source)
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", str(args.source_root / "src"),
                        str(src), "-o", str(exe)], check=True)
        for case in (args.only,) if args.only else CASES:
            result = subprocess.run([str(exe), case], capture_output=True, text=True, timeout=15)
            print(f"{case}: {'PASS' if result.returncode == 0 else 'FAIL'}", flush=True)
            if result.returncode:
                failed.append(case)
                print(result.stderr.strip(), flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
