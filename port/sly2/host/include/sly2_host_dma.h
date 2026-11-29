/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The DMA address of a host pointer, for the sources staging rewrites (port/sly2/host/dma_address.h says what it is). A DMA
   tag holds its buffer's address in 31 bits and the transfer calls take a tag address as a 32-bit integer, so where the game
   writes a pointer into a tag it goes through the DMA_ADDRESS macro of sly2-decomp's include/ee.h, which sly2_host_ee.h defines as
   this. C and C++. */
#ifndef SLY2_HOST_DMA_H
#define SLY2_HOST_DMA_H

#ifdef __cplusplus
extern "C" {
#endif
unsigned int sly2_host_dma_address(const void *pointer);
#ifdef __cplusplus
}
#endif

#define SLY2_DMA_ADDRESS(POINTER) ((__UINT64_TYPE__)sly2_host_dma_address((const void *)(POINTER)))
#endif
