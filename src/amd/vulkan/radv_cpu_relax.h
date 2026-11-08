/* SPDX-License-Identifier: MIT */
#ifndef RADV_CPU_RELAX_H
#define RADV_CPU_RELAX_H

/* A spin-loop hint, not a memory-ordering or GPU-completion operation. */
static inline void
radv_cpu_relax(void)
{
#if defined(__i386__) || defined(__x86_64__)
   __builtin_ia32_pause();
#elif defined(__aarch64__)
   __asm__ volatile("yield" ::: "memory");
#else
   __atomic_signal_fence(__ATOMIC_SEQ_CST);
#endif
}

#endif
