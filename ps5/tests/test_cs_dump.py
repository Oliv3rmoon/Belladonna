#!/usr/bin/env python3
"""Compile and exercise the production PS5 command-stream diagnostic functions."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source-root", type=Path, default=Path(__file__).resolve().parents[2])
args = parser.parse_args()
text = (args.source_root / "src/amd/vulkan/winsys/ps5/radv_ps5_cs.c").read_text()

def function(name):
    match = re.search(r"static (?:void|const char \*)\n" + name + r"\(", text)
    if not match:
        return ""
    start = text.index("{", match.start())
    end, depth = start + 1, 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[match.start():end] + "\n"

source = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define MIN2(a,b) ((a) < (b) ? (a) : (b))
struct ac_cmdbuf { uint32_t *buf; uint32_t cdw, max_dw; };
struct radv_ps5_cs_chunk { uint32_t *words; uint32_t cdw, max_dw; bool starts_submission; };
struct array { struct radv_ps5_cs_chunk *data; unsigned count; };
struct radv_ps5_cs {
 struct ac_cmdbuf base; int status, ip_type; bool is_secondary;
 struct array chunks; uint32_t words_in_chunks; bool buf_starts_submission;
};
#define radv_ps5_cs(p) ((struct radv_ps5_cs *)(p))
#define util_dynarray_num_elements(a,t) ((a)->count)
#define util_dynarray_foreach(a,t,p) for (t *p = (a)->data; p != (a)->data + (a)->count; p++)
enum radv_cs_dump_type { RADV_CS_DUMP_TYPE_PREAMBLE_IBS, RADV_CS_DUMP_TYPE_MAIN_IBS,
 RADV_CS_DUMP_TYPE_POSTAMBLE_IBS, RADV_CS_DUMP_TYPE_CTX_ROLLS };
'''
source += "\n".join(re.findall(r"^#define RADV_PS5_DUMP_MAX_\w+ .*", text, re.MULTILINE)) + "\n"
source += function("radv_ps5_cs_dump_chunk")
source += function("radv_ps5_cs_dump")
source += r'''
static char output[131072];
static const char *dump(struct radv_ps5_cs *cs, int type, const int *traces, int count) {
 FILE *f = tmpfile(); assert(f);
 radv_ps5_cs_dump(&cs->base, f, traces, count, type);
 assert(!ferror(f)); rewind(f);
 size_t n = fread(output, 1, sizeof(output)-1, f); assert(!ferror(f));
 assert(n < sizeof(output)-1); output[n] = 0; fclose(f); return output;
}
int main(void) {
 uint32_t a[] = {0x12345678, 0xabcdef01}, b[] = {0xdeadbeef};
 struct radv_ps5_cs_chunk chunks[70] = {{a, 2, 2, true}};
 struct radv_ps5_cs cs = {.base = {b, 1, 1}, .status = -2, .ip_type = 0,
  .is_secondary = true, .chunks = {chunks, 1}, .words_in_chunks = 2,
  .buf_starts_submission = true};
 int traces[20]; for (int i=0;i<20;i++) traces[i]=100+i;
 const char *s = dump(&cs, RADV_CS_DUMP_TYPE_MAIN_IBS, traces, 20);
 assert(strstr(s, "Main PS5 command stream"));
 assert(strstr(s, "status=-2") && strstr(s, "secondary=1"));
 assert(strstr(s, "12345678") && strstr(s, "abcdef01") && strstr(s, "deadbeef"));
 assert(strstr(s, "starts-submission") && strstr(s, "current"));
 assert(strstr(s, "4 trace IDs omitted"));
 assert(strstr(dump(&cs, RADV_CS_DUMP_TYPE_PREAMBLE_IBS, NULL, 0), "Preamble"));
 assert(strstr(dump(&cs, RADV_CS_DUMP_TYPE_POSTAMBLE_IBS, NULL, 0), "Postamble"));
 s = dump(&cs, RADV_CS_DUMP_TYPE_CTX_ROLLS, NULL, 0);
 assert(strstr(s, "context-roll analysis is unavailable"));
 assert(!strstr(s, "12345678"));
 assert(strstr(dump(&cs, 999, NULL, 0), "unknown dump type"));
 uint32_t *large = calloc(6000, sizeof(uint32_t)); assert(large);
 cs.chunks.count = 0; cs.words_in_chunks = 0;
 cs.base = (struct ac_cmdbuf){large, 6000, 6000};
 s = dump(&cs, RADV_CS_DUMP_TYPE_MAIN_IBS, NULL, 0);
 assert(strstr(s, "1904 dwords omitted")); assert(strlen(s) < 60000);
 /* The word budget is shared across saved chunks and the current chunk. */
 chunks[0] = (struct radv_ps5_cs_chunk){large, 3000, 6000, true};
 chunks[1] = (struct radv_ps5_cs_chunk){large, 3000, 6000, false};
 cs.chunks.count = 2; cs.base = (struct ac_cmdbuf){b, 1, 1};
 s = dump(&cs, RADV_CS_DUMP_TYPE_MAIN_IBS, NULL, 0);
 assert(strstr(s, "1904 dwords omitted") && strstr(s, "1 dwords omitted"));
 assert(!strstr(s, "deadbeef")); assert(strlen(s) < 60000);
 memset(chunks, 0, sizeof(chunks)); cs.chunks.count = 0;
 /* Bad recorded counts and absent storage must not be dereferenced. */
 cs.base = (struct ac_cmdbuf){(uint32_t *)(uintptr_t)1, 2, 1};
 assert(strstr(dump(&cs, RADV_CS_DUMP_TYPE_MAIN_IBS, NULL, 0), "invalid storage"));
 cs.base = (struct ac_cmdbuf){NULL, 1, 1};
 assert(strstr(dump(&cs, RADV_CS_DUMP_TYPE_MAIN_IBS, NULL, 0), "invalid storage"));
 cs.base = (struct ac_cmdbuf){NULL, 0, 0}; cs.chunks.count = 70;
 s = dump(&cs, RADV_CS_DUMP_TYPE_MAIN_IBS, NULL, 0);
 assert(strstr(s, "6 saved chunks omitted")); assert(strlen(s) < 12000);
 cs.chunks.count = 0;
 s = dump(&cs, RADV_CS_DUMP_TYPE_MAIN_IBS, NULL, 1);
 assert(strstr(s, "trace IDs unavailable"));
 assert(strstr(s, "dwords=0"));
 free(large);
 puts("PASS: command dumps, split markers, trace bounds, output caps, invalid storage and dump modes");
}
'''
with tempfile.TemporaryDirectory(prefix="belladonna-cs-dump-") as tmp:
    src, exe = Path(tmp) / "test.c", Path(tmp) / "test"
    src.write_text(source)
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
