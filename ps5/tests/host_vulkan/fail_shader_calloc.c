/* SPDX-License-Identifier: MIT
 * Linux/glibc-only, process-local fault injector. The caller PC must be
 * verified from disassembly of the exact library SHA before every build. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
extern void *__libc_calloc(size_t, size_t);
static uintptr_t target;
static unsigned fail_at, attempts, failures;
static __thread int inspecting;
__attribute__((constructor)) static void setup(void)
{
   const char *value = getenv("BELLADONNA_FAIL_CALLOC_PC");
   if (value) target = strtoull(value, NULL, 16);
}
void belladonna_oom_arm(unsigned ordinal)
{
   fail_at = ordinal;
   attempts = failures = 0;
}
unsigned belladonna_oom_fired(void) { return failures; }
void *calloc(size_t n, size_t size)
{
   if (target && fail_at && !failures && !inspecting) {
      inspecting = 1;
      Dl_info info;
      void *caller = __builtin_return_address(0);
      if (dladdr(caller, &info) && info.dli_fname &&
          strstr(info.dli_fname, "libvulkan_radeon.so") &&
          (uintptr_t)caller - (uintptr_t)info.dli_fbase == target && ++attempts == fail_at) {
         failures++;
         inspecting = 0;
         static const char message[] = "INJECTED: verified shader calloc returned NULL\n";
         write(STDERR_FILENO, message, sizeof(message) - 1);
         return NULL;
      }
      inspecting = 0;
   }
   return __libc_calloc(n, size);
}
