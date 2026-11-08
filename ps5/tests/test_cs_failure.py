#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Actual common emission macros, RADV reservation, PS5 recording, and draw packet.

Compile with/without RADV_PS5. Negative controls accept a previous source root.
No GPU execution is involved; allocation failures and GFX12 workarounds are adapters.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile
from test_cs_recording import PRELUDE
from test_submission import function
ROOT=Path(__file__).resolve().parents[2]
def macro(text,name):
 lines=text.splitlines();start=next(i for i,l in enumerate(lines) if re.match(r'#define '+re.escape(name)+r'(?:\(|\s)',l));end=start+1
 while lines[end-1].endswith('\\'):end+=1
 return '\n'.join(lines[start:end])+'\n'
def reservation(text):
 start=text.index('static inline unsigned\nradeon_check_space');end=text.index('\n}',start)+2;return text[start:end]+'\n'
ADAPTERS=r'''
#define VK_ERROR_FEATURE_NOT_PRESENT -8
#define PKT3_NOP_PAD 0xffff1000u
#define PKT3_NOP 0x10
#define PKT3_DRAW_INDEX_AUTO 0x2d
#define V_0287F0_DI_SRC_SEL_AUTO_INDEX 2
#define PKT3(op,n,p) (0xc0000000u|((op)<<8)|((n)<<16)|(p))
#define PKT3_RESET_FILTER_CAM_S(v) ((v)<<2)
struct radv_ps5_winsys {struct {struct {unsigned ib_pad_dw_mask;} ip[1];} info;};
struct radeon_winsys {void (*cs_grow)(struct ac_cmdbuf *,size_t);};
struct radv_cmd_stream {struct ac_cmdbuf *b;};
struct radv_device {int unused;};
struct radv_cmd_state {struct {bool enabled;} cond_render;};
struct radv_cmd_buffer {struct radv_cmd_stream *cs;struct radv_cmd_state state;};
static unsigned workaround_calls,side_effects;
static const struct radv_device *radv_cmd_buffer_device(struct radv_cmd_buffer *c) {(void)c;return NULL;}
static void radv_gfx12_emit_wa(const struct radv_device*d,struct radv_cmd_state*s,struct radv_cmd_stream*c) {(void)d;(void)s;(void)c;workaround_calls++;}
#define radeon_begin(cs) ac_cmdbuf_begin((cs)->b)
#define radeon_emit(v) ac_cmdbuf_emit(v)
#define radeon_end() ac_cmdbuf_end()
'''
TESTS=r'''
#undef malloc
#undef free
static unsigned value_once(void) {side_effects++;return 0x1234;}
static const void *pointer_once(void) {side_effects++;return NULL;}
int main(int argc,char **argv) {
 assert(argc==2);const char *test=argv[1];
 struct radv_ps5_cs cs={0};util_dynarray_init(&cs.chunks,NULL);assert(radv_ps5_cs_alloc(&cs,20*1024));
 struct radv_ps5_winsys psws={.info.ip[0].ib_pad_dw_mask=7};cs.ws=&psws;
 struct radeon_winsys ws={.cs_grow=radv_ps5_cs_grow};struct radv_cmd_stream stream={.b=&cs.base};struct radv_cmd_buffer cmd={.cs=&stream};
 uint32_t *old=cs.base.buf;for(unsigned i=0;i<cs.base.max_dw;i++)old[i]=0xabcdef01;
 if(!strcmp(test,"valid-multidraw-oom")||!strcmp(test,"metadata-oom")) {
  fail_words=!strcmp(test,"valid-multidraw-oom");fail_metadata=!strcmp(test,"metadata-oom");
  unsigned end=radeon_check_space(&ws,&cs.base,4096+128*(2048-1));
  assert(cs.status==VK_ERROR_OUT_OF_HOST_MEMORY);
  // Valid advertised limits:2048 multi-draws,8 multiview views,actual3-word draw packets.
  for(unsigned draw=0;draw<2048;draw++)for(unsigned view=0;view<8;view++)radv_cs_emit_draw_packet(&cmd,3,0);
  assert(cs.base.cdw==2048*8*3&&cs.base.cdw<=end&&workaround_calls==2048*8);
  for(unsigned i=0;i<cs.base.max_dw;i++)assert(old[i]==0xabcdef01);
  assert(radv_ps5_cs_finalize(&cs.base)==VK_ERROR_OUT_OF_HOST_MEMORY);
  radv_ps5_cs_pad(&cs.base,3);assert(cs.base.cdw==2048*8*3);
  radv_ps5_cs_split(&cs.base);assert(cs.status==VK_ERROR_OUT_OF_HOST_MEMORY);
 } else if(!strcmp(test,"discard-array-and-side-effects")) {
  fail_words=true;radeon_check_space(&ws,&cs.base,50000);
  unsigned end=radeon_check_space(&ws,&cs.base,100002);
  {ac_cmdbuf_begin(&cs.base);ac_cmdbuf_emit(value_once());ac_cmdbuf_emit_array(pointer_once(),100000);ac_cmdbuf_emit(value_once());ac_cmdbuf_end();}
  assert(side_effects==3&&cs.base.cdw==end&&old[0]==0xabcdef01);
  {ac_cmdbuf_begin(&cs.base);ac_cmdbuf_emit(1);ac_cmdbuf_end();radeon_check_space(&ws,&cs.base,1);ac_cmdbuf_begin_again(&cs.base);ac_cmdbuf_emit(2);assert(ac_cmdbuf_packets_added());ac_cmdbuf_end();}
  assert(cs.base.cdw==1&&old[0]==0xabcdef01);
 } else if(!strcmp(test,"oversized-reservations")) {
  fail_words=true;unsigned attempts=word_attempts;
  radv_ps5_cs_grow(&cs.base,UINT32_MAX-16u); // Accepted arithmetic boundary; allocator must fail before any huge allocation.
  assert(word_attempts==attempts+1&&cs.status==VK_ERROR_OUT_OF_HOST_MEMORY&&cs.base.buf==old);
  const size_t counts[]={UINT32_MAX-15u,UINT32_MAX,SIZE_MAX};
  for(unsigned i=0;i<3;i++) {radv_ps5_cs_reset(&cs.base);attempts=word_attempts;radv_ps5_cs_grow(&cs.base,counts[i]);assert(cs.status==VK_ERROR_OUT_OF_HOST_MEMORY&&cs.base.buf==old&&word_attempts==attempts);radeon_check_space(&ws,&cs.base,3);radv_cs_emit_draw_packet(&cmd,3,0);assert(old[0]==0xabcdef01);}
 } else if(!strcmp(test,"logical-counter-wrap")) {
  fail_words=true;radeon_check_space(&ws,&cs.base,50000);radeon_check_space(&ws,&cs.base,UINT32_MAX);
  {ac_cmdbuf_begin(&cs.base);ac_cmdbuf_emit_array(NULL,UINT32_MAX);ac_cmdbuf_end();}
  assert(cs.base.cdw==UINT32_MAX);
  {ac_cmdbuf_begin(&cs.base);ac_cmdbuf_emit(value_once());ac_cmdbuf_end();}
  assert(cs.base.cdw==0&&side_effects==1&&old[0]==0xabcdef01);
  assert(radeon_check_space(&ws,&cs.base,3)==3);radv_cs_emit_draw_packet(&cmd,9,0);
  assert(cs.base.cdw==3&&old[0]==0xabcdef01&&cs.status==VK_ERROR_OUT_OF_HOST_MEMORY);
 } else if(!strcmp(test,"reset-recovery")) {
  fail_words=true;radeon_check_space(&ws,&cs.base,50000);radv_cs_emit_draw_packet(&cmd,3,0);
  radv_ps5_cs_reset(&cs.base);fail_words=false;unsigned end=radeon_check_space(&ws,&cs.base,3);radv_cs_emit_draw_packet(&cmd,5,0);
  assert(radv_ps5_cs_finalize(&cs.base)==VK_SUCCESS&&cs.base.cdw==end&&old[1]==5);
 } else if(!strcmp(test,"secondary-failure")) {
  struct radv_ps5_cs child={.status=VK_ERROR_FEATURE_NOT_PRESENT};
  radv_ps5_cs_execute_secondary(&cs.base,&child.base,false);assert(cs.status==child.status);
  radeon_check_space(&ws,&cs.base,50000);for(unsigned i=0;i<8000;i++)radv_cs_emit_draw_packet(&cmd,7,0);
  assert(cs.status==child.status&&old[0]==0xabcdef01);
 } else if(!strcmp(test,"gfx12-header-discard")) {
  fail_words=true;radeon_check_space(&ws,&cs.base,50000);
  {ac_cmdbuf_begin(&cs.base);__ac_gfx12_begin_regs(header);ac_cmdbuf_emit(value_once());ac_cmdbuf_emit(value_once());__ac_gfx12_end_regs(header,0x69);ac_cmdbuf_end();}
  assert(side_effects==2&&cs.base.cdw==3&&old[0]==0xabcdef01);
 } else if(!strcmp(test,"successful-packets")) {
  radeon_check_space(&ws,&cs.base,8);radv_cs_emit_draw_packet(&cmd,42,0);
  uint32_t payload[]={0x1111,0x2222};
  {ac_cmdbuf_begin(&cs.base);ac_cmdbuf_emit_array(payload,2);ac_cmdbuf_emit(value_once());ac_cmdbuf_end();}
  assert(cs.base.cdw==6&&old[0]==PKT3(PKT3_DRAW_INDEX_AUTO,1,0)&&old[1]==42&&old[2]==2&&old[3]==0x1111&&old[4]==0x2222&&old[5]==0x1234&&side_effects==1);
  {ac_cmdbuf_begin(&cs.base);ac_cmdbuf_end();radeon_check_space(&ws,&cs.base,3);ac_cmdbuf_begin_again(&cs.base);ac_cmdbuf_emit(0x44);assert(ac_cmdbuf_packets_added());ac_cmdbuf_end();}
  assert(old[6]==0x44&&cs.base.cdw==7);
 } else abort();
 radv_ps5_cs_free_chunks(&cs);util_dynarray_fini(&cs.chunks);words_free(cs.base.buf);assert(live_words==0);return 0;
}
'''
def main():
 p=argparse.ArgumentParser();p.add_argument('--source-root',type=Path,default=ROOT);p.add_argument('--non-ps5',action='store_true');a=p.parse_args();r=a.source_root
 s=(r/'src/amd/vulkan/winsys/ps5/radv_ps5_cs.c').read_text();h=(r/'src/amd/vulkan/winsys/ps5/radv_ps5_winsys.h').read_text();common=(r/'src/amd/common/ac_cmdbuf.h').read_text();base=(r/'src/amd/common/ac_cmdbuf_base.h').read_text()
 pre=re.sub(r'struct ac_cmdbuf \{[^}]*\};',lambda _:base,PRELUDE)
 pre=pre.replace('static unsigned live_words;', 'static unsigned live_words,word_attempts;').replace('if (fail_words) return NULL;', 'word_attempts++; if (fail_words) return NULL;')
 code=pre+ADAPTERS
 for name in ('radv_ps5_cs_chunk','radv_ps5_cs'):code+=re.search(r'struct '+name+r' \{.*?\n\};',h,re.S)[0]+'\n'
 for name in ('RADV_PS5_CS_MAX_CHUNK_DW','RADV_PS5_SPLIT_DUE_DW'):code+=re.search(r'^#define '+name+r' .*',s,re.M)[0]+'\n'
 for name in ('ac_cmdbuf_begin','ac_cmdbuf_begin_again','ac_cmdbuf_emit','ac_cmdbuf_emit_array','ac_cmdbuf_packets_added','ac_cmdbuf_end','__ac_gfx12_begin_regs','__ac_gfx12_end_regs'):code+=macro(common,name)
 if a.non_ps5:
  # Only common macros + actual reservation in this build; PS5 winsys itself is not built without RADV_PS5.
  code+=reservation((r/'src/amd/vulkan/radv_cs.h').read_text())
  code+='''\n#undef malloc\n#undef free\nint main(void) { uint32_t data[8]={0};struct ac_cmdbuf cs={.buf=data,.max_dw=8,.reserved_dw=8}; ac_cmdbuf_begin(&cs);ac_cmdbuf_emit(0x1234);uint32_t p[]={2,3};ac_cmdbuf_emit_array(p,2);ac_cmdbuf_end();assert(cs.cdw==3&&data[0]==0x1234&&data[1]==2&&data[2]==3);return 0;}\n'''
  cases=['successful-packets']
 else:
  for name in ('radv_ps5_cs_alloc','radv_ps5_cs_free_chunks','radv_ps5_cs_grow','radv_ps5_cs_words','radv_ps5_cs_append','radv_ps5_cs_split_due','radv_ps5_cs_split','radv_ps5_cs_reset','radv_ps5_cs_emit_nops','radv_ps5_cs_pad','radv_ps5_cs_finalize','radv_ps5_cs_execute_secondary'):code+=function(s,name)
  code+=reservation((r/'src/amd/vulkan/radv_cs.h').read_text())+function((r/'src/amd/vulkan/radv_cmd_buffer.c').read_text(),'radv_cs_emit_draw_packet')+TESTS
  cases=['valid-multidraw-oom','metadata-oom','discard-array-and-side-effects','oversized-reservations','logical-counter-wrap','reset-recovery','secondary-failure','gfx12-header-discard','successful-packets']
 with tempfile.TemporaryDirectory(prefix='cs-failure-') as tmp:
  src=Path(tmp)/'test.c';exe=Path(tmp)/'test';src.write_text(code)
  subprocess.run([os.environ.get('CC','cc'),'-std=c11','-Wall','-Wextra','-Werror','-Wno-unused-function','-Wno-unused-variable','-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',str(ROOT/'src')]+([] if a.non_ps5 else ['-DRADV_PS5'])+[str(src),'-o',str(exe)],check=True)
  failed=False
  for case in cases:
   r=subprocess.run([str(exe),case],capture_output=True,text=True,timeout=10);print(('FAIL ' if r.returncode else 'PASS ')+case,flush=True)
   if r.returncode:failed=True;print(r.stderr,flush=True)
  raise SystemExit(failed)
if __name__=='__main__':main()
