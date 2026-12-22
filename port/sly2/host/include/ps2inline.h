/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of Sly 2's shared EE helpers: the same names and signatures as include/ps2inline.h of
   sly2-decomp, which wraps one MIPS or MMI instruction each in inline assembly for the EE compiler. Here
   each is plain C over a quadword's four little-endian words. What each computes is written in sly2-decomp's
   header; this is written from those descriptions and the public instruction semantics, not copied.

   A quadword (QW, include/types.h) is words 0 to 3 = lanes x, y, z, w. A float or word that retail holds in a
   general register is its 32 bits sign-extended to 64 (mfc1), so the upper half of a result that retail built
   from such registers carries that extension; lanes retail leaves undefined are zero here. The port's staging
   puts this file where the decompilation's helper header was (port/tools/stage_sly2.py). C and C++. */
#ifndef SLY2_PS2INLINE_H
#define SLY2_PS2INLINE_H
#include <stdint.h>
#include "sly2_host_float.h"

/* The copies below use the compiler's builtin and this header includes no system header: a staged source declares memset and
   memcpy itself, with 32-bit sizes, and <string.h> after that clashes. */
static inline void Sly2HostUnpack(QW quad, u32 words[4]) { __builtin_memcpy(words, &quad, 16); }

static inline QW Sly2HostPack(const u32 words[4])
{
    QW quad;
    __builtin_memcpy(&quad, words, 16);
    return quad;
}

static inline u32 Sly2HostBitsOf(float value)
{
    u32 bits;
    __builtin_memcpy(&bits, &value, 4);
    return bits;
}

static inline float Sly2HostFloatOf(u32 bits)
{
    float value;
    __builtin_memcpy(&value, &bits, 4);
    return value;
}

/* the upper word of a 32-bit value held in a 64-bit general register (mfc1, lw: sign extension) */
static inline u32 Sly2HostSignWord(u32 bits) { return (bits & 0x80000000u) ? 0xFFFFFFFFu : 0u; }

/* lane 0 (x) of a quadword as a float */
static inline float LaneX(QW q)
{
    u32 words[4];
    Sly2HostUnpack(q, words);
    return Sly2HostFloatOf(words[0]);
}

/* lane 2 (z) of a quadword as a float */
static inline float LaneZ(QW q)
{
    u32 words[4];
    Sly2HostUnpack(q, words);
    return Sly2HostFloatOf(words[2]);
}

/* word 2 of a quadword */
static inline u32 LaneWordZ(QW q)
{
    u32 words[4];
    Sly2HostUnpack(q, words);
    return words[2];
}

/* lane 2 (z) as a float (retail keeps it in a general register; on the host there is no difference) */
static inline float LaneZInGeneralRegister(QW q) { return LaneZ(q); }

/* lane 1 (y) as a float */
static inline float LaneYInGeneralRegister(QW q)
{
    u32 words[4];
    Sly2HostUnpack(q, words);
    return Sly2HostFloatOf(words[1]);
}

/* the word's bits as a float */
static inline float FloatFromWord(u32 word) { return Sly2HostFloatOf(word); }

/* prot3w: rotate the three low words, word 1 lands in word 0 */
static inline QW RotateWords3(QW q)
{
    u32 words[4], rotated[4];
    Sly2HostUnpack(q, words);
    rotated[0] = words[1];
    rotated[1] = words[2];
    rotated[2] = words[0];
    rotated[3] = words[3];
    return Sly2HostPack(rotated);
}

/* pextlw: interleave the low words of two registers, `low` in word 0 and `high` in word 1; words 2 and 3 are the
   words above them in the registers, the sign extensions */
static inline QW InterleaveLowWords(float high, float low)
{
    u32 high_bits = Sly2HostBitsOf(high), low_bits = Sly2HostBitsOf(low);
    u32 words[4] = {low_bits, high_bits, Sly2HostSignWord(low_bits), Sly2HostSignWord(high_bits)};
    return Sly2HostPack(words);
}

/* pcpyld: `high`'s low doubleword above `low`'s low doubleword */
static inline QW JoinLowDoublewords(float high, QW low)
{
    u32 low_words[4], words[4];
    u32 high_bits = Sly2HostBitsOf(high);
    Sly2HostUnpack(low, low_words);
    words[0] = low_words[0];
    words[1] = low_words[1];
    words[2] = high_bits;
    words[3] = Sly2HostSignWord(high_bits);
    return Sly2HostPack(words);
}

/* lanes x, y, z of a quadword from three floats (mfc1 x3, pextlw, pcpyld); the upper word of the last register is
   the sign extension of z */
static inline QW VectorFromFloats3(float x, float y, float z)
{
    u32 z_bits = Sly2HostBitsOf(z);
    u32 words[4] = {Sly2HostBitsOf(x), Sly2HostBitsOf(y), z_bits, Sly2HostSignWord(z_bits)};
    return Sly2HostPack(words);
}

/* pand: the 128-bit AND of two quadwords */
static inline QW QuadAnd(QW first, QW second)
{
    u32 a[4], b[4], both[4];
    int lane;
    Sly2HostUnpack(first, a);
    Sly2HostUnpack(second, b);
    for (lane = 0; lane < 4; ++lane) {
        both[lane] = a[lane] & b[lane];
    }
    return Sly2HostPack(both);
}

/* mfc1 into a quadword: a float in the low word of a general register, sign-extended to its doubleword; the upper
   doubleword is not written by retail and is zero here */
static inline QW QuadFromFloat(float value)
{
    u32 bits = Sly2HostBitsOf(value);
    u32 words[4] = {bits, Sly2HostSignWord(bits), 0u, 0u};
    return Sly2HostPack(words);
}

/* sqrt.s: the square root of a float, of its magnitude, truncated (the PS2 FPU has no denormals, infinities or NaNs) */
static inline float Sqrt(float x) { return Sly2HostFloatOf(sly2_host_fsqrt(Sly2HostBitsOf(x))); }

/* sync: a memory barrier */
static inline void MemoryBarrier(void) { __atomic_thread_fence(__ATOMIC_SEQ_CST); }

/* ei: enable interrupts; a host has none to enable */
static inline void EnableInterrupts(void) {}

/* multu: unsigned 32 x 32 to 64 bits, high word and low word */
static inline void MultiplyUnsignedWide(u32 left, u32 right, u32 *high, u32 *low)
{
    uint64_t product = (uint64_t)left * (uint64_t)right;
    *high = (u32)(product >> 32);
    *low = (u32)product;
}

/* mfc0 Count: the EE's cycle counter, 294.912 MHz (callers mask it to 32 bits). A host reads the monotonic clock
   (port/sly2/host/kernel.cpp), so the game's clock sees real time. */
#ifdef __cplusplus
extern "C" {
#endif
uint64_t sly2_host_count_register(void);
#ifdef __cplusplus
}
#endif
static inline uint64_t ReadCountRegister(void) { return sly2_host_count_register(); }

/* an empty scheduling barrier and the global pointer register, which a host has none of (the reads give 0) */
static inline void SchedulingBarrier(void) {}
static inline u32 ReadGlobalPointer(void) { return 0; }
static inline u32 ReadGlobalPointerClobber(void) { return 0; }

#endif
