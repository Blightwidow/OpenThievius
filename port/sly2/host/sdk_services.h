/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of the small SDK calls of Sly 2 that reach the IOP, the OSD configuration and the graphics
   synchroniser, which the retail executable makes through syscall stubs. The design (docs/port/DESIGN.md) replaces the
   IOP's clients, the sound, memory card, pad and CD APIs, with native services; the SIF layer under them has no IOP to
   talk to, so these answer as a machine without one. What each returns comes from how the matched C uses it.
   C and C++. */
#ifndef SLY2_HOST_SDK_SERVICES_H
#define SLY2_HOST_SDK_SERVICES_H

#include <stdlib.h>

/* glibc's stdlib.h declares _Exit so, and every other declaration has to agree */
#if defined(__GLIBC__) && defined(__cplusplus)
#define SLY2_HOST_THROWS_NOTHING noexcept
#else
#define SLY2_HOST_THROWS_NOTHING
#endif

#ifdef __cplusplus
extern "C" {
#endif

/* SIF: no IOP. A caller that checks the result takes the failure path: `if (sceSifSetDma(...) != 0)` means a transfer
   was queued, and `while (sceSifDmaStat(id) >= 0)` waits while one is. The two registers the IOP handshake reads and
   writes are plain storage (all zero at start). */
unsigned sceSifSetDma(void *transfers, int count); /* queues nothing: 0 */
int sceSifDmaStat(unsigned id);                    /* no such transfer: -1 */
void sceSifStopDma(void);
int sceSifGetReg(int reg);
void sceSifSetReg(int reg, int value);

/* The OSD configuration word. Its layout, from the decompilation's reading of it: bit 4 the legacy language flag, bits
   13 to 15 a revision, bits 16 to 20 the language. It is stored as written, which is what makes the SDK's
   PatchIsNeeded (write a revision, read it back, restore) answer that no kernel patch is needed. It starts as revision 1
   and the port's language; sly2_host_set_osd_language changes the language field (the numbering is retail's, not named
   here). */
void GetOsdConfigParam(unsigned *config);
void SetOsdConfigParam(unsigned *config);
void sly2_host_set_osd_language(int language);
int sly2_host_osd_language(void);

/* The graphics synchroniser's interrupt mask register, 0xFF00 (everything masked) at reset, and the video mode the game
   asked for, which the renderer reads. */
unsigned GsGetIMR(void);
int GsPutIMR(int mask); /* the previous mask */
void SetGsCrt(int interlace, int mode, int frame);
typedef struct Sly2HostGsCrt {
    int valid; /* 1 once the game has set a mode */
    int interlace;
    int mode;
    int frame;
} Sly2HostGsCrt;
Sly2HostGsCrt sly2_host_gs_crt(void);

/* The SDK's file calls (open at 0x237EA8 under its address name, sceRead, sceClose), which on the console go through the IOP's file server.
   The only file the game opens that way is the console's ROM version, `rom0:ROMVER` (checkModelVersion, ReadRomVersion). The host
   answers it with the version of a console with no display timing offsets, 14 characters then zeros; every other path fails with -1. */
int func_00237EA8(const char *path, int flags);
int sceRead(int fd, void *buffer, int size);
int sceClose(int fd);

/* Leaving the program, and the SDK's kernel-patching calls (installing and reading syscall handlers, rebuilding the
   TLB, the debug link): nothing to do on a host, and no handler to read. */
void _Exit(int status) SLY2_HOST_THROWS_NOTHING;
void _InitTLB(void);
void RFU116_SetSyscall(int number, int handler);
void RFU116_SetSyscall_2(int number, int handler);
void RFU116_SetSyscall_3(int number, int handler);
void RFU116_SetSyscall_4(int number, int handler);
int RFU091(int number);
int RFU091_2(int number);
int RFU091_3(int number);
int Deci2Call(int function, int *arguments); /* no debug link: -1 */

#ifdef __cplusplus
}
#endif
#endif
