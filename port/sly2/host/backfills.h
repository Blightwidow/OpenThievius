/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of assembly functions of Sly 2's game and SDK code that touch the EE's hardware, where the matched C
   cannot stand in. They depend on the decompilation's data (the game clock) or on hardware a host does not have, and
   are port-only: they are not the decompilation and retire when an equivalent function is decompiled. C and C++. */
#ifndef SLY2_HOST_BACKFILLS_H
#define SLY2_HOST_BACKFILLS_H

#ifdef __cplusplus
extern "C" {
#endif

/* The game clock's start-up (0x14CFE0, in the whole file of InitClock). Retail reads the CPU's cycle counter into the
   clock at +0x50, reads it again through sly2_host_count_register into +0x48 (the tick count MarkClockTick differences), sets the
   nine rate factors at +0x18, `rateCopy` at +0xC and `rate` at +0x8 to 1.0, and calls InitClock. The host reads the
   counter through sly2_host_count_register. The two tick fields are written at retail's offsets because the decompilation's
   CLOCK type does not hold them yet (MarkClockTick reads +0x48 the same way), so the clock object must be at least
   0x58 bytes. */
void StaticInitClock(void);

/* The IOP's start-up (0x1A7630, the third step of the game's start-up table, still assembly in the decompilation; its near-miss draft
   resets the IOP, loads the IOP modules of the SDK by SIF DMA and waits for them). The sound, pad, memory card and CD libraries
   answer natively on a host and nothing runs on an IOP, so there is nothing to reset or load. */
void StartupIop(void);

/* Handlers of hardware nothing raises on a host: the MPEG output queue's write into the IPU's DMA channel, and the SIF command
   callback. The renderer, a host MPEG decoder and the IOP replacement stand in for them, so they do nothing. */
void CbWrite__15CQueueOutputIpuiPv(void *queue, unsigned size, void *source);
void func_00242E48(void *command);

/* Entries of the constructor list (constructor_list.cpp) whose source file the staging leaves out (it carries assembly of its own), so
   no host code exists for the file's static initialiser. Each does nothing here:
   - expl__static_initialization_and_destruction_0_thunk (the explosion file's) and InitStaticBitmapB_thunk (the palette file's) also build static records and a 256-entry
     palette that the emitters and the bitmap code read later; those stay zero until their file is staged. */
void expl__static_initialization_and_destruction_0_thunk(void);
void InitStaticBitmapB_thunk(void);

/* The inverse of an affine matrix (0x11C318, vector unit code: the decompilation has no C for it). Both are 4 x 4 float matrices in rows
   of four floats: the first three rows hold the linear part (the fourth float of each is 0), the fourth row the translation (its fourth
   float is 1). The linear part's inverse is the transposed cofactors (the cross products of its rows) divided by the determinant, the
   inverse's translation is the negated translation carried through it; the inverse's fourth column is 0, 0, 0, 1. A singular matrix
   divides by zero as the vector unit does (an infinity of the sign of the numerator, or not a number). */
void InvertMatrix4Affine(float *inverse, const float *matrix);
/* Inversion of a square matrix of floats (0x11C500: the decompilation has a draft that does not match retail's instructions). `count` is
   the matrix's size and `stride` its row length in floats; `source` is left alone and the inverse is written to `inverse` with the same
   stride. Gauss-Jordan elimination with the largest pivot of the column; it gives up when the pivot is smaller than 0.0001 in magnitude
   (the draft's threshold), leaving `inverse` partly written. Returns 1 for an inverse, 0 for none. The wider declarations some callers
   write (four ints) are retyped by the staging (port/tools/stage_sly2.py TYPED_EDITS). */
int FInvertMatrix__FiPfT1(int stride, int count, float *source, float *inverse);

/* The four side planes of a camera's view frustum (0x14DA08). `matrix` holds three rows of four floats (the camera's axes), `planes` receives
   four rows. Each plane normal is a cross product of one axis with a normalised mix of two others: row 0 is axis 2 x unit(axis 0 + axis 1 * horizontal),
   row 1 is unit(axis 0 - axis 1 * horizontal) x axis 2, row 2 is unit(axis 0 + axis 2 * vertical) x axis 1, row 3 is axis 1 x unit(axis 0 - axis 2 * vertical).
   The fourth lane of a row is what the vector unit leaves there: the cross product writes x, y and z only. */
void BuildFrustrum(float horizontal, float vertical, const float *matrix, float *planes);

/* A vector as angles and a length (0x11EFB0). `vector` is a quadword whose first three floats are x, y and z (the fourth is ignored);
   each of the three results is written only when its pointer is not null. Yaw is the angle of (x, y) from the x axis, atan2(y, x), pitch is
   atan2(z, length of (x, y)), and both go through RadNormalize (0x11CF60) before they are stored; distance is the length of (x, y, z). */
void ConvertOffsetToSpherical(__int128 vector, float *yaw, float *pitch, float *distance);

/* the same for callers that take the inverse as a return value (backfills.cpp defines MATRIX4 and the function) */
struct MATRIX4;
struct MATRIX4 InvertMatrix4AffineByValue(const struct MATRIX4 *matrix);

/* Three functions of the C library that retail has in hand-written assembly: strncmp (0x233470), strncpy (0x233638) and strcmp (0x2401D8), told by
   their callers and by what they do. */
int func_00233470(const char *first, const char *second, int count);
char *func_00233638(char *to, const char *from, int count);
int func_002401D8(const char *first, const char *second);

/* The rotation about an axis by an angle in radians (0x11B500). The game returns the three rows by value: retail through a hidden address in
   the first argument register, a host in another, so the staging gives that form its own name and the pointer form here calls it
   (that name is not declared here: the build takes every function a host header declares as one the host defines).
   LoadRotateMatrixSinCos (0x11B480, assembly in the decompilation) builds the rows from the sine and cosine in the first lanes. */
struct MATRIX3Q;
void *LoadRotateMatrixRad(void *matrix, __int128 axis, float radians);
struct MATRIX3Q LoadRotateMatrixSinCos(__int128 sine, __int128 cosine, __int128 axis);

#ifdef __cplusplus
}
#endif
#endif
