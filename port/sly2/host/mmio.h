/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The device model behind include/sly2_host_mmio.h: the registers are host memory that the game reads and writes as it does
   the console's, and a device thread gives them their behaviour.

   DMA: when the game sets STR (bit 8) in a channel's CHCR, the device runs the channel's handler (the port's: a GIF
   channel handler feeds the renderer) and then finishes the transfer as the console does: STR clears, the channel's
   interrupt status bit in D_STAT (0x1000E010) sets, and the channel's DMAC interrupt is raised for the kernel model
   (sly2_host_raise_dmac). With no handler a transfer finishes at once and moves nothing. The ten channels are at 0x10008000
   (VIF0), 0x10009000 (VIF1), 0x1000A000 (GIF), 0x1000B000 (from IPU), 0x1000B400 (to IPU), 0x1000C000 (SIF0), 0x1000C400
   (SIF1), 0x1000C800 (SIF2), 0x1000D000 (from SPR) and 0x1000D400 (to SPR).

   GS: the status register (CSR at 0x12001000) starts with a revision byte (the game only records it), and the privileged
   registers the game writes (PMODE, DISPFB, DISPLAY, BGCOLOR) are read back with sly2_host_mmio_read64 for the display. C and C++. */
#ifndef SLY2_HOST_MMIO_CONTROLS_H
#define SLY2_HOST_MMIO_CONTROLS_H

#include <stdint.h>

#include "sly2_host_mmio.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SLY2_HOST_DMA_CHANNELS 10

typedef struct Sly2DmaTransfer {
    int channel;
    uint32_t control;  /* CHCR */
    uint32_t address;  /* MADR */
    uint32_t quadwords; /* QWC */
    uint32_t tag_address; /* TADR */
} Sly2DmaTransfer;
typedef void (*Sly2DmaHandler)(void *context, const Sly2DmaTransfer *transfer);

/* the port's controls */
void sly2_host_mmio_reset(void);                 /* the registers as the console powers up (and the handlers kept) */
void sly2_host_mmio_start(void);                 /* start the device thread; a second call does nothing */
void sly2_host_mmio_stop(void);
void sly2_host_dma_set_handler(int channel, Sly2DmaHandler handler, void *context);
uint32_t sly2_host_mmio_read32(uint32_t address);
uint64_t sly2_host_mmio_read64(uint32_t address);
void sly2_host_mmio_write32(uint32_t address, uint32_t value);
void sly2_host_mmio_write64(uint32_t address, uint64_t value);
int sly2_host_dma_transfers(int channel);        /* how many transfers the device has finished on a channel */

#ifdef __cplusplus
}
#endif
#endif
