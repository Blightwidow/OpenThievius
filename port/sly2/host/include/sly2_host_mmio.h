/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The console's memory-mapped registers for a 64-bit host. Sly 2's SDK (matched C) reads and writes the hardware at fixed
   addresses: the timers, IPU, GIF, VIF, DMA channels, DMA controller and interrupt controller at 0x10000000-0x1000FFFF, the
   vector units' memories at 0x11000000 and the GS at 0x12000000. A 64-bit macOS host cannot map those addresses, so staging
   rewrites each cast of such a constant, `(volatile u32 *)0x1000F590`, to `(volatile u32 *)SLY2_MMIO(0x1000F590)`: the same
   place in one block of host memory (sly2_host_mmio, a zero-filled global, so SLY2_MMIO of a constant is a constant the
   data tables can hold too). The device model (mmio.cpp, sly2_host_mmio.h's controls in mmio.h) gives the block its
   behaviour. C and C++. */
#ifndef SLY2_HOST_MMIO_H
#define SLY2_HOST_MMIO_H

#define SLY2_HOST_MMIO_BASE 0x10000000u
#define SLY2_HOST_MMIO_SIZE 0x02002000u /* up to the end of the GS's privileged registers (0x12001000 and its page) */

#ifdef __cplusplus
extern "C" {
#endif
extern char sly2_host_mmio[SLY2_HOST_MMIO_SIZE];
#ifdef __cplusplus
}
#endif

#define SLY2_MMIO(ADDRESS) ((void *)(sly2_host_mmio + ((ADDRESS) - SLY2_HOST_MMIO_BASE)))
#endif
