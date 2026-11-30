/* SPDX-License-Identifier: MIT */
/* Exercise the actual Mesa monotonic condition helper against the host clock. */
#include "util/cnd_monotonic.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>

static uint64_t
monotonic_ns(void)
{
   struct timespec now;
   assert(timespec_get(&now, TIME_MONOTONIC) == TIME_MONOTONIC);
   return (uint64_t)now.tv_sec * 1000000000 + now.tv_nsec;
}

int
main(void)
{
   struct u_cnd_monotonic cond;
   mtx_t mutex;
   assert(mtx_init(&mutex, mtx_plain) == thrd_success);
   assert(u_cnd_monotonic_init(&cond) == thrd_success);
   mtx_lock(&mutex);
   const uint64_t start = monotonic_ns();
   const uint64_t deadline = start + 10000000;
   const struct timespec until = {deadline / 1000000000, deadline % 1000000000};
   /* Spurious wakes are allowed: continue until the absolute deadline. */
   unsigned waits = 0;
   while (monotonic_ns() < deadline) {
      assert(++waits < 100);
      const int result = u_cnd_monotonic_timedwait(&cond, &mutex, &until);
      assert(result == thrd_success || result == thrd_timedout);
   }
   mtx_unlock(&mutex);
   u_cnd_monotonic_destroy(&cond);
   mtx_destroy(&mutex);
   puts("PASS: Mesa monotonic condition helper compiled and waited on host clock");
}
