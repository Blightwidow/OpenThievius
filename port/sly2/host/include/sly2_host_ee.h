/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The host's version of the macros through which sly2-decomp's code names the console's addresses (its include/ee.h and
   include/alloc.h define each one as the plain cast, under #ifndef, so a host port defines them first). Staging appends an
   include of this header to the staged types.h, which every source reads before ee.h.
   EE_REGISTER: the same place in the host's register block (sly2_host_mmio.h).
   DMA_ADDRESS: the DMA address of a host pointer (dma_address.h), 31 bits that fit a tag.
   EE_UNCACHED: the host has no uncached alias, so the pointer itself.
   EE_PHYSICAL: the DMA address of a host pointer (a value wider than 32 bits can only be one); a 32-bit value is retail's own
   physical address and is masked as retail does.
   sly2_host_narrow_pointer: a pointer the decompilation keeps in an `int` (a 32-bit address on the console). A host pointer does not fit,
   so it stops and names the site instead of handing on half an address; staging uses it where a source casts a pointer to int.
   EE_MEMORY_END: the end of the host heap (heap.h), where the allocators' stack starts. C and C++. */
#ifndef SLY2_HOST_EE_H
#define SLY2_HOST_EE_H

#include "sly2_host_dma.h"
#include "sly2_host_mmio.h"

#ifdef __cplusplus
extern "C" {
#endif
void *sly2_host_heap_end(void);
void sly2_host_narrow_trap(const void *pointer);
#ifdef __cplusplus
}
#endif

#define EE_REGISTER(type, address) (*(type *)SLY2_MMIO(address))
#define DMA_ADDRESS(pointer) ((__INTPTR_TYPE__)sly2_host_dma_address((const void *)(pointer)))
#define EE_UNCACHED(pointer) ((__UINTPTR_TYPE__)(pointer))
static inline __UINTPTR_TYPE__ sly2_host_physical(__UINTPTR_TYPE__ address) {
    if (address >> 32) {
        return (__UINTPTR_TYPE__)sly2_host_dma_address((const void *)address);
    }
    return address & 0x0FFFFFFF;
}
static inline int sly2_host_narrow_pointer(const void *pointer) {
    if ((__UINTPTR_TYPE__)pointer >> 32) {
        sly2_host_narrow_trap(pointer);
    }
    return (int)(__UINTPTR_TYPE__)pointer;
}
#define EE_PHYSICAL(address) sly2_host_physical((__UINTPTR_TYPE__)(address))
#define EE_MEMORY_END ((char *)sly2_host_heap_end())
#endif
