/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The game's heap for a 64-bit host. Retail's allocator (src/memcard-memory) is a bump allocator over the main memory from the end of the
   program's image to the console's 32 MiB, written in 32-bit integers: the software heap grows up from the start of that range and
   the stack heap down from its end. Staging types the allocator (stage_sly2.py, TYPED_EDITS) so it hands out pointers, and its start-up
   (InitHeap) takes the range from here: one block of host memory, registered with the DMA (dma_address.h) so everything the game
   allocates can be named in a tag. The allocator's own state (its cursors and the stack of saved tops) is not in the decompilation's data
   yet, so it is defined here, as pointer-wide integers. C and C++. */
#ifndef SLY2_HOST_HEAP_H
#define SLY2_HOST_HEAP_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* 64 MiB: retail has 28 (the console's 32 less the image and what lies below the heap) and fills them, a host's records are up to twice as large
   and the allocator does not check */
#define SLY2_HOST_HEAP_SIZE 0x04000000u
#define SLY2_HOST_HEAP_SAVED_TOPS 64

void *sly2_host_heap_begin(void); /* the block, made (zero-filled, 16-byte aligned) and registered on first use */
void *sly2_host_heap_end(void);   /* begin + SLY2_HOST_HEAP_SIZE */
/* For a build that checks memory (SLY2_SANITIZE, sly2_host_build.py); nothing in others. The allocator says what it hands out and gets the bytes to
   leave free behind it, which nobody may touch; and what it takes back, which nobody may touch until it is handed out again. */
int sly2_host_heap_allocated(void *memory, int size);
void sly2_host_heap_freed(void *from, void *to);
void sly2_host_heap_slot_taken(void *slot, int size); /* a slot of a pool, whose neighbours are other slots */
void sly2_host_heap_reset(void);  /* forget the block: the next call makes a new one (the old stays mapped, so stale pointers do not fault) */

#ifdef __cplusplus
}
#endif
#endif
