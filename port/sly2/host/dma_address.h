/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The DMA's view of memory for a 64-bit host. A DMA tag holds its buffer's address in a 31-bit field, and the game's
   transfer calls take a tag address as a 32-bit integer, so a host pointer cannot go in. Every region of host memory a
   transfer may read is registered once (the game's heap, the data and bss of the program, and the host's scratchpad), and
   each gets a range of 31-bit synthetic addresses below 0x70000000 in registration order; sly2_host_dma_address turns a
   pointer into one and sly2_host_dma_pointer turns it back. A pointer outside every region is a trap that names it, not
   a wrong address. The scratchpad answers at 0x70000000 as on the console, and bit 31 of an address names it in a tag.

   The device side (the GIF channel's handler) walks a source chain in these addresses and hands each run of quadwords to a
   sink, which is where the renderer connects. The tag ids are the EE's: 0 refe, 1 cnt, 2 next, 3 ref, 4 refs, 5 call, 6 ret,
   7 end (public hardware documentation). C and C++. */
#ifndef SLY2_HOST_DMA_ADDRESS_H
#define SLY2_HOST_DMA_ADDRESS_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define SLY2_HOST_SCRATCHPAD_ADDRESS 0x70000000u
#define SLY2_HOST_SCRATCHPAD_SIZE 0x4000u

/* the port's controls */
void sly2_host_dma_reset_regions(void);                           /* forget every registered region (the scratchpad stays) */
uint32_t sly2_host_dma_register_region(const void *base, size_t size); /* its first synthetic address; registering the same region again gives it back */
void sly2_host_dma_register_image(void);                          /* the program's own data and bss; done once on first use */
void *sly2_host_scratchpad(void);

/* the translation */
uint32_t sly2_host_dma_address(const void *pointer);              /* 0 for NULL; traps for a pointer in no region */
void *sly2_host_dma_pointer(uint32_t address);                    /* NULL for 0 or an address in no region */

/* the GIF channel */
typedef void (*Sly2GifSink)(void *context, const void *data, uint32_t quadwords);
/* called when a DMA transfer that fed the sink has been read to its end (after the last tag), on the thread that ran it: what a GS
   FINISH waits for, since the game may reuse the chain's memory as soon as its waiter wakes */
char *sly2_host_vu1_memory(void);                                /* VU1's 16 KiB of data memory, what the EE reads at 0x1100C000 */
void sly2_host_vif_set_interrupt(void (*interrupt)(void));       /* called in the middle of the stream, after a VIF code with the interrupt bit */
void sly2_host_gif_set_transfer_end(void (*done)(void *context), void *context);
void sly2_host_gif_attach(Sly2GifSink sink, void *context);       /* the GIF channel (2) feeds the sink; NULL detaches */
int sly2_host_gif_transfers(void);                                /* chains and runs the GIF channel has delivered */

#ifdef __cplusplus
}
#endif
#endif
