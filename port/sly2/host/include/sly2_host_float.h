/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The PS2's vector-unit float arithmetic on raw bit patterns, for the host versions of Sly 2's shared
   helpers (ps2inline.h, vu0inline.h). The model is port/common/ps2_float.h: no NaN, infinity or denormal,
   every result truncated toward zero, an overflow clamped to the largest magnitude, a division by zero
   giving that magnitude with the sign of the operands. The functions are implemented in C++
   (ps2_float_c.cpp) and callable from C and C++, which the game's sources are. C and C++. */
#ifndef SLY2_HOST_FLOAT_H
#define SLY2_HOST_FLOAT_H
#include "types.h"

#if !defined(__BYTE_ORDER__) || __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "the host helpers lay a quadword out as four little-endian words"
#endif

#define SLY2_HOST_ONE 0x3F800000u /* 1.0f */

#ifdef __cplusplus
extern "C" {
#endif
u32 sly2_host_fadd(u32 first, u32 second);
u32 sly2_host_fsub(u32 first, u32 second);
u32 sly2_host_fmul(u32 first, u32 second);
u32 sly2_host_fdiv(u32 first, u32 second);  /* a division by zero gives the largest magnitude */
u32 sly2_host_fsqrt(u32 value);             /* the square root of the magnitude */
u32 sly2_host_fmax(u32 first, u32 second);
u32 sly2_host_fmin(u32 first, u32 second);
#ifdef __cplusplus
}
#endif
#endif
