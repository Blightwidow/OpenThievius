/* SPDX-License-Identifier: AGPL-3.0-or-later */
#ifndef SLY1_HOST_ABI64_H
#define SLY1_HOST_ABI64_H

/* Host-only aliases for 64-bit (LP64) builds of the PS2 C++ source. It is host_abi.h with
 * pointer-wide address integers: an `sptr` or `uptr` holds a whole host pointer. Used to measure
 * what the staged sources still need for 64-bit pointers (port/tools/width_debt.py --staged);
 * nothing links against it yet. */
#define COMMON_H
typedef signed char s8;
typedef unsigned char u8;
typedef signed short s16;
typedef unsigned short u16;
typedef signed int s32;
typedef unsigned int u32;
typedef signed long long s64;
typedef unsigned long long u64;
typedef float f32;
typedef long sptr;
typedef unsigned long uptr;

/* Sly uses mode(TI) values for 16-byte copies. */
#define mode(x) vector_size(16)

#endif
