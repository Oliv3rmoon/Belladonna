#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Execute production ring claim/retirement with deterministic platform failures.

The queue structure and platform completion/allocator boundaries are modeled;
no GPU work runs. --source-root and --only fallback reproduce the baseline bug.
"""
import argparse
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def function(text, name):
    match = re.search(r"static (?:void|uint32_t \*)\n" + name + r"\(", text)
    if not match:
        raise RuntimeError("missing production function " + name)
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
#include "radv_ps5_platform.h"
#define OS_TIMEOUT_INFINITE UINT64_MAX
#define align(v,a) (((v)+(a)-1)&~((a)-1))
struct radv_ps5_in_flight {
   uint64_t seq;
   uint32_t start, end;
   struct radv_ps5_memory dedicated;
};
struct radv_ps5_queue {
   struct radv_ps5_memory ring;
   uint32_t ring_head;
   struct radv_ps5_in_flight in_flight[RADV_PS5_MAX_IN_FLIGHT];
   uint32_t in_flight_first, in_flight_count;
   bool lost;
};
static struct {
   uint32_t before[16];
   uint32_t words[RADV_PS5_RING_WORDS];
   uint32_t after[16];
} storage;
static struct radv_ps5_queue queue;
static uint64_t completed, waited[16];
static unsigned allocs, frees, waits, fail_wait;
static bool alloc_ok;
static uint32_t *dedicated_raw;
static uint64_t dedicated_words;
static bool radv_ps5_queue_is_lost(struct radv_ps5_queue *q) { return q->lost; }
static uint64_t radv_ps5_queue_poll(struct radv_ps5_queue *q) { (void)q; return completed; }
bool radv_ps5_memory_alloc(uint64_t bytes, uint64_t alignment, bool window, struct radv_ps5_memory *out) {
   allocs++;
   assert(alignment==RADV_PS5_LARGE_BYTES && window && bytes%4==0);
   *out=(struct radv_ps5_memory){.physical=-1};
   if (!alloc_ok) return false;
   assert(!dedicated_raw);
   dedicated_words=bytes/4;
   dedicated_raw=calloc(dedicated_words+2,sizeof(uint32_t)); assert(dedicated_raw);
   dedicated_raw[0]=dedicated_raw[dedicated_words+1]=0xfeedbeef;
   *out=(struct radv_ps5_memory){.cpu=(uint8_t *)(dedicated_raw+1),.bytes=bytes,.physical=42};
   return true;
}
void radv_ps5_memory_free(struct radv_ps5_memory *memory) {
   if (!memory->cpu) return;
   assert(memory->cpu==(uint8_t *)(dedicated_raw+1));
   assert(dedicated_raw[0]==0xfeedbeef && dedicated_raw[dedicated_words+1]==0xfeedbeef);
   free(dedicated_raw); dedicated_raw=NULL; frees++;
   *memory=(struct radv_ps5_memory){.physical=-1};
}
static bool radv_ps5_queue_wait_seq(struct radv_ps5_queue *q, uint64_t seq, uint64_t timeout) {
   assert(timeout==OS_TIMEOUT_INFINITE && waits<16);
   /* The claim must not modify command storage before the wait succeeds. */
   for (unsigned i=0;i<RADV_PS5_RING_WORDS;i++) assert(storage.words[i]==0x12345678);
   waited[waits++]=seq;
   if (fail_wait==waits) { q->lost=true; return false; }
   if (completed<seq) completed=seq;
   return true;
}
'''

TESTS = r'''
static void setup(void) {
   assert(!dedicated_raw);
   queue=(struct radv_ps5_queue){.ring={.cpu=(uint8_t *)storage.words,.bytes=RADV_PS5_RING_BYTES}};
   allocs=frees=waits=fail_wait=0; completed=0; alloc_ok=false;
   for (unsigned i=0;i<16;i++) storage.before[i]=storage.after[i]=0xcafebabe;
   for (unsigned i=0;i<RADV_PS5_RING_WORDS;i++) storage.words[i]=0x12345678;
}
static struct radv_ps5_in_flight *record(unsigned i) {
   return &queue.in_flight[(queue.in_flight_first+i)%RADV_PS5_MAX_IN_FLIGHT];
}
static void add(uint64_t seq, uint32_t start, uint32_t end) {
   *record(queue.in_flight_count++)=(struct radv_ps5_in_flight){.seq=seq,.start=start,.end=end,.dedicated={.physical=-1}};
}
static void check_write(uint32_t *p,uint32_t count) {
   assert(p);
   for (uint32_t i=0;i<count;i++) p[i]=0xaabbccdd;
   for (unsigned i=0;i<16;i++) assert(storage.before[i]==0xcafebabe && storage.after[i]==0xcafebabe);
   if ((uintptr_t)p>=(uintptr_t)storage.words && (uintptr_t)p<(uintptr_t)(storage.words+RADV_PS5_RING_WORDS)) {
      unsigned start=(unsigned)(p-storage.words);
      assert(start+count<=RADV_PS5_RING_WORDS);
      for (unsigned i=0;i<RADV_PS5_RING_WORDS;i++)
         assert(storage.words[i]==(i>=start && i<start+count?0xaabbccdd:0x12345678));
   }
}
static void run(const char *name) {
   setup();
   const uint32_t half=RADV_PS5_RING_WORDS/2, full=RADV_PS5_RING_WORDS;
   uint32_t *p;
   if (!strcmp(name,"small") || !strcmp(name,"half")) {
      uint32_t n=!strcmp(name,"small")?1:half;
      p=radv_ps5_queue_claim(&queue,n,1);
      assert(p==storage.words && !allocs && !waits && queue.in_flight_count==1);
      assert(record(0)->end==n); check_write(p,n);
   } else if (!strcmp(name,"fallback") || !strcmp(name,"full")) {
      uint32_t n=!strcmp(name,"fallback")?half+1:full;
      p=radv_ps5_queue_claim(&queue,n,1);
      assert(p==storage.words && allocs==1 && !waits && queue.in_flight_count==1);
      assert(record(0)->seq==1 && record(0)->end==n && !record(0)->dedicated.cpu);
      check_write(p,n);
   } else if (!strcmp(name,"too-large")) {
      p=radv_ps5_queue_claim(&queue,full+1,1);
      assert(!p && allocs==1 && !waits && !queue.in_flight_count && !queue.ring_head);
   } else if (!strcmp(name,"dedicated") || !strcmp(name,"dedicated-large")) {
      uint32_t n=!strcmp(name,"dedicated")?half+1:full+1;
      alloc_ok=true; p=radv_ps5_queue_claim(&queue,n,1);
      assert(p==(uint32_t *)record(0)->dedicated.cpu && allocs==1 && !waits && queue.in_flight_count==1);
      assert(!queue.ring_head); check_write(p,n);
      radv_ps5_queue_retire(&queue); assert(!frees && queue.in_flight_count==1);
      completed=1; radv_ps5_queue_retire(&queue); radv_ps5_queue_retire(&queue);
      assert(frees==1 && !queue.in_flight_count);
   } else if (!strcmp(name,"wrap") || !strcmp(name,"wait-failure") || !strcmp(name,"second-wait-failure")) {
      queue.ring_head=full-16; queue.in_flight_first=RADV_PS5_MAX_IN_FLIGHT-1;
      add(1,0,32); add(2,half,half+32); add(3,full-32,full);
      if (!strcmp(name,"wait-failure")) fail_wait=1;
      if (!strcmp(name,"second-wait-failure")) fail_wait=2;
      p=radv_ps5_queue_claim(&queue,half+1,4);
      assert(allocs==1);
      if (fail_wait) {
         assert(!p && queue.lost && waits==fail_wait && queue.in_flight_count==3);
         assert(queue.ring_head==full-16 && record(0)->seq==1 && record(2)->seq==3);
      } else {
         assert(p==storage.words && waits==2 && waited[0]==1 && waited[1]==2);
         assert(queue.in_flight_count==2 && record(0)->seq==3 && record(1)->seq==4);
         assert(record(1)->start==0 && record(1)->end==half+1); check_write(p,half+1);
      }
   } else if (!strcmp(name,"no-overlap")) {
      queue.ring_head=half+32; add(1,0,32);
      p=radv_ps5_queue_claim(&queue,16,2);
      assert(p==storage.words+half+32 && !waits && !allocs && queue.in_flight_count==2);
      check_write(p,16);
   } else if (!strcmp(name,"mixed")) {
      queue.in_flight_first=RADV_PS5_MAX_IN_FLIGHT-1;
      alloc_ok=true; p=radv_ps5_queue_claim(&queue,half+1,1); assert(p);
      alloc_ok=false; add(2,0,32);
      p=radv_ps5_queue_claim(&queue,half+1,3);
      assert(p==storage.words && waits==1 && waited[0]==2 && frees==1);
      assert(queue.in_flight_count==1 && record(0)->seq==3); check_write(p,half+1);
   } else if (!strcmp(name,"slots-full") || !strcmp(name,"slots-full-failure")) {
      for (unsigned i=0;i<RADV_PS5_MAX_IN_FLIGHT;i++) add(i+1,full-16,full);
      if (!strcmp(name,"slots-full-failure")) fail_wait=1;
      p=radv_ps5_queue_claim(&queue,half+1,RADV_PS5_MAX_IN_FLIGHT+1);
      assert(waits==1 && waited[0]==1);
      if (fail_wait) assert(!p && !allocs && queue.in_flight_count==RADV_PS5_MAX_IN_FLIGHT);
      else {
         assert(p==storage.words && allocs==1 && queue.in_flight_count==RADV_PS5_MAX_IN_FLIGHT);
         assert(record(RADV_PS5_MAX_IN_FLIGHT-1)->seq==RADV_PS5_MAX_IN_FLIGHT+1); check_write(p,half+1);
      }
   } else { assert(false); }
   assert(!dedicated_raw);
   if (!p)
      for (unsigned i=0;i<RADV_PS5_RING_WORDS;i++) assert(storage.words[i]==0x12345678);
   for (unsigned i=0;i<16;i++) assert(storage.before[i]==0xcafebabe && storage.after[i]==0xcafebabe);
}
int main(int argc,char **argv) { assert(argc==2); run(argv[1]); puts(argv[1]); return 0; }
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, default=ROOT)
    parser.add_argument('--only')
    args = parser.parse_args()
    path = args.source_root / 'src/amd/vulkan/winsys/ps5'
    header = (path / 'radv_ps5_winsys.h').read_text()
    constants = '\n'.join(re.findall(r'^#define RADV_PS5_(?:RING_BYTES|RING_WORDS|MAX_IN_FLIGHT) .*$', header, re.M))
    text = (path / 'radv_ps5_cs.c').read_text()
    source = constants + '\n' + PRELUDE + function(text, 'radv_ps5_queue_retire') + function(text, 'radv_ps5_queue_claim') + TESTS
    cases = ['small', 'half', 'fallback', 'full', 'too-large', 'dedicated', 'dedicated-large', 'wrap',
             'wait-failure', 'second-wait-failure', 'no-overlap', 'mixed', 'slots-full', 'slots-full-failure']
    if args.only:
        if args.only not in cases:
            parser.error('unknown case')
        cases = [args.only]
    with tempfile.TemporaryDirectory(prefix='radv-ring-claim-') as tmp:
        c = Path(tmp) / 'test.c'
        binary = Path(tmp) / 'test'
        c.write_text(source)
        command = shlex.split(os.environ.get('CC', 'clang')) + ['-std=c11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                  '-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-I' + str(path), str(c), '-o', str(binary)]
        subprocess.run(command, check=True)
        for case in cases:
            subprocess.run([str(binary), case], check=True)
    print(f'PASS: {len(cases)} production ring claim/retirement cases (ASan/UBSan)')


if __name__ == '__main__':
    main()
