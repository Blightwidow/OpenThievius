// SPDX-License-Identifier: AGPL-3.0-or-later
// Retail names the two slot heaps inside the sound system object (B_003DD040) under symbols of their own, B_003DD05C (the emitters', 0x1C in) and
// B_003DD074 (the stream emitters', 0x34 in), and PvAllocAmb, FreeAmb, PvAllocStreamAmb and FreeStreamAmb reach them through those symbols. On a host the
// object's pointer fields are 8 bytes wide, so the heaps sit elsewhere in it (the constructor and ResetSnd reach them as members): the symbols are the
// same memory as the members, not zeroed placeholders no one ever initialised. The offsets are fixed here and checked against the class.

#include "sndsystem.h"

#include <cstddef>

static_assert(offsetof(SNDSYSTEM, heapAmb) == 40, "SNDSYSTEM::heapAmb moved: update the alias of B_003DD05C");
static_assert(offsetof(SNDSYSTEM, heapStreamAmb) == 80, "SNDSYSTEM::heapStreamAmb moved: update the alias of B_003DD074");
static_assert(sizeof(SNDSYSTEM) <= 0x1000, "B_003DD040 is defined here with 0x1000 bytes");

// The object itself: the aliases below are offsets from a symbol defined in this file (Mach-O cannot offset an undefined one).
extern "C" {
alignas(64) unsigned char B_003DD040[0x1000];
}

#if defined(__APPLE__)
#define SLY2_SYMBOL(name) "_" #name
#else
#define SLY2_SYMBOL(name) #name
#endif
#define SLY2_DATA_ALIAS(name, target, offset) \
    __asm__(".globl " SLY2_SYMBOL(name) "\n.set " SLY2_SYMBOL(name) ", " SLY2_SYMBOL(target) "+" #offset)
SLY2_DATA_ALIAS(B_003DD05C, B_003DD040, 40);
SLY2_DATA_ALIAS(B_003DD074, B_003DD040, 80);
