/* Copyright 2026 Valve Corporation
 * SPDX-License-Identifier: MIT
 */

#ifndef AC_CMDBUF_BASE_H
#define AC_CMDBUF_BASE_H

#include <stdint.h>
#include <stdbool.h>

struct ac_cmdbuf {
   uint32_t cdw;         /* Number of used dwords. */
   uint32_t max_dw;      /* Maximum number of dwords. */
   uint32_t reserved_dw; /* Number of dwords reserved. */
   uint32_t *buf;        /* The base pointer of the chunk. */

   bool context_roll;
#ifdef RADV_PS5
   /* Failed recording still advances logical counters for packet bookkeeping,
    * but no emitter may access the retained physical command storage. */
   bool recording_failed;
#endif
};

static inline bool
ac_cmdbuf_recording_failed(const struct ac_cmdbuf *cs)
{
#ifdef RADV_PS5
   return cs->recording_failed;
#else
   (void)cs;
   return false;
#endif
}

#endif
