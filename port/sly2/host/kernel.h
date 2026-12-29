/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of the EE kernel calls Sly 2's matched C makes: threads, semaphores, interrupt handlers, the cycle
   counter. The retail executable calls them through 16-byte syscall stubs (the `system` blockers of sly2-decomp);
   on a host those stubs are replaced by these functions, which keep the C names the game declares for them.

   Scheduling is deterministic. One guest thread holds the token and the others wait for it; the token changes hands
   only inside a kernel call: when the running thread blocks, exits or yields, or when a call makes a thread of higher
   priority ready (as on the EE a lower number is a higher priority, threads of one priority run in FIFO order). Code
   that spins without calling the kernel is never preempted. An interrupt raised with sly2_host_raise_* runs its
   handlers on the guest thread at its next kernel call (at once when raised from a guest thread, or when no guest
   thread runs); handlers may call the i* functions, which never switch threads.

   The first thread that calls into the kernel becomes the main thread (sly2_host_adopt_main_thread chooses its
   priority). Return values: an id or 0 on success, a negative number on failure; the numbers are the port's, not
   retail's, and callers are expected to test the sign only. ExitThread ends the calling host thread (pthread_exit). */
#ifndef SLY2_HOST_KERNEL_H
#define SLY2_HOST_KERNEL_H
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* The fields every copy of the game's ThreadParam and SemaParam starts with (each source file declares its own
   copy; the leading members agree). */
typedef struct Sly2HostThreadParam {
    int attr;
    void *entry; /* void (*)(void *argument) */
    void *stack;
    int stackSize;
    void *gp;
    int initPriority;
} Sly2HostThreadParam;

/* The EE's semaphore parameter block (public kernel documentation: count, max count, initial count, waiting threads, attribute,
   option). The decompilation's SDK files name the second and third words the other way round (initCount, maxCount), but the
   game's own NewSema(initial, maximum) writes the maximum at +4 and the initial count at +8, and so do the kernel's own
   semaphores (the bind semaphore of sceSifBindRpc starts empty with room for one). */
typedef struct Sly2HostSemaParam {
    int count;
    int maxCount;
    int initCount;
} Sly2HostSemaParam;

enum {
    SLY2_HOST_INTC_NONE = 0,
    SLY2_HOST_CAUSES = 32,
    SLY2_HOST_LOWEST_PRIORITY = 127,
    SLY2_HOST_DEFAULT_MAIN_PRIORITY = 64
};

/* the port's own controls */
/* Each guest thread's stack, as the thread starts (and the main thread's as it is adopted), is passed to the registrar, which
   makes it memory the DMA can name: the game builds short DMA chains in local variables. Pass sly2_host_dma_register_region
   (dma_address.h) to do that; none, the start state, registers nothing. Set it before the first thread starts. */
typedef unsigned (*Sly2HostStackRegistrar)(const void *base, size_t size);
void sly2_host_set_stack_registrar(Sly2HostStackRegistrar registrar);
int sly2_host_adopt_main_thread(int priority); /* the calling thread becomes the main thread; fails once adopted */
void sly2_host_raise_intc(int cause);          /* an INTC interrupt (cause 0..31) */
void sly2_host_deliver_intc(int cause);        /* its handlers run now, in this thread: for a device that waits for them */
void sly2_host_raise_dmac(int channel);        /* a DMAC interrupt (channel 0..31) */

/* threads */
int CreateThread(void *param);
int DeleteThread(int thread);
int StartThread(int thread, void *argument);
/* The SDK's thread start (func_002355E0 at 0x2355E0, a near miss in the decompilation, still assembly in src/): it checks the thread is dormant, clears the register block
   the thread starts with, and starts it with `argument` (the callers pass the thread's own object). The host kernel starts its
   threads with their argument and keeps no register block, so this is StartThread. */
int func_002355E0(int thread, void *argument);
void ExitThread(void);
void ExitDeleteThread(void);
int TerminateThread(int thread);
int iTerminateThread(int thread);
int ChangeThreadPriority(int thread, int priority); /* the old priority; thread 0 is the caller */
int iChangeThreadPriority(int thread, int priority);
int RotateThreadReadyQueue(int priority);
int iRotateThreadReadyQueue(int priority);
int GetThreadId(void);
int SleepThread(void);
int WakeupThread(int thread);
int iWakeupThread(int thread);
int SuspendThread(int thread);
int ResumeThread(int thread);
int ReleaseWaitThread(int thread);
int iReleaseWaitThread(int thread);

/* semaphores */
int CreateSema(void *param);
int DeleteSema(int semaphore);
int SignalSema(int semaphore);
int iSignalSema(int semaphore);
int WaitSema(int semaphore);
int PollSema(int semaphore);
int ReferSemaStatus(int semaphore, void *status); /* six ints: count, max, initial count, waiters, attribute, option */

/* interrupt handlers */
int AddIntcHandler(int cause, int (*handler)(int), int next);
int RemoveIntcHandler(int cause, int handler);
int EnableIntc(int cause);
int DisableIntc(int cause);
int AddDmacHandler(int channel, int (*handler)(int), int next);
int RemoveDmacHandler(int channel, int handler);
int EnableDmac(int channel);
int DisableDmac(int channel);

/* critical sections: retail's address-named pair, which the decompilation has not named. A section is
   `was = DIntr(); ...; if (was) EIntr();` (26 sources): the first disables interrupts and returns 1
   when they were enabled, the second enables them and returns 1 when they were enabled, so a nested section's inner
   pair leaves interrupts off. An interrupt raised while they are disabled stays pending until they are enabled. */
int DIntr(void);
int EIntr(void);

/* more address-named SDK functions the decompilation has not named (kernel.cpp says what each is) */
int func_00235518(int microseconds); /* blocks the caller for a time while others run; fails with 0x80008008 with interrupts off */
int DisableIntcSafe(int cause);        /* DisableIntc under a critical section */
void _sceSDC(void *start, void *end);     /* data cache operations: nothing on a host */
void func_00234F48(void *start, void *end);
void func_00235078(void *start, void *end);
void func_0023B170(void *start, int size);
void func_00239728(unsigned destination, void *source, int size); /* kernel patching: nothing on a host */
void func_00239910(unsigned destination, void *source, int size);
void func_0023B228(unsigned destination, void *source, int size);
void InitTLB32MB(void);
void func_00239A40(unsigned address, int value);

/* the machine */
uint64_t sly2_host_count_register(void); /* the CPU cycle counter, 294.912 MHz */
void FlushCache(int mode);    /* the host has no caches to flush */
void iFlushCache(int mode);   /* the same, from an interrupt handler */
int GetMemorySize(void);

/* the port's diagnostics: one line per guest thread (id, state, priority, entry, the semaphore it waits on and that semaphore's
   count) to a stdio stream; what a run that does not stop is waiting for */
void sly2_host_dump_threads(void *stdio_stream);

#ifdef __cplusplus
}
#endif
#endif
