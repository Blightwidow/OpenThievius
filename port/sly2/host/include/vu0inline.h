/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of Sly 2's shared VU0 helpers: the same names and signatures as include/vu0inline.h of
   sly2-decomp, which wraps VU0 macro instructions in inline assembly. Each is written from the operation that
   header describes and the public VU0 instruction semantics, over a quadword's four little-endian words (lanes
   x, y, z, w) and the PS2 float model (sly2_host_float.h: truncation, no NaN, infinity or denormal).

   VU0's accumulator and its Q register, which have no C form, are locals here. vf0 is (0, 0, 0, 1). A lane an
   instruction does not write keeps whatever its register held on the console, so correct code never reads it;
   it is zero here. The rules of ps2inline.h apply. C and C++. */
#ifndef SLY2_VU0INLINE_H
#define SLY2_VU0INLINE_H
#include "ps2inline.h"

#define SLY2_HOST_ZERO_LANES {0u, 0u, 0u, 0u}

/* the lane-wise sum of two quadwords (vadd.xyzw) */
static inline QW VectorAdd(QW first, QW second)
{
    u32 a[4], b[4], sum[4];
    int lane;
    Sly2HostUnpack(first, a);
    Sly2HostUnpack(second, b);
    for (lane = 0; lane < 4; ++lane) {
        sum[lane] = sly2_host_fadd(a[lane], b[lane]);
    }
    return Sly2HostPack(sum);
}

/* the lane-wise difference (vsub.xyzw) */
static inline QW VectorSub(QW first, QW second)
{
    u32 a[4], b[4], difference[4];
    int lane;
    Sly2HostUnpack(first, a);
    Sly2HostUnpack(second, b);
    for (lane = 0; lane < 4; ++lane) {
        difference[lane] = sly2_host_fsub(a[lane], b[lane]);
    }
    return Sly2HostPack(difference);
}

/* x*x + y*y + z*z in lane x, formed as (x*x + y*y) + 1.0 * (z*z) as retail's accumulator chain does. Lanes y and z
   hold the squares of y and z, which vmul.xyz writes; lane w is not written. */
static inline QW SquaredLength(QW v)
{
    u32 a[4], out[4] = SLY2_HOST_ZERO_LANES;
    Sly2HostUnpack(v, a);
    out[1] = sly2_host_fmul(a[1], a[1]);
    out[2] = sly2_host_fmul(a[2], a[2]);
    out[0] = sly2_host_fadd(sly2_host_fadd(sly2_host_fmul(a[0], a[0]), out[1]),
                            sly2_host_fmul(SLY2_HOST_ONE, out[2]));
    return Sly2HostPack(out);
}

/* the square root of the magnitude of lane x, in lane x (vsqrt, vaddq.x with vf0's x of zero) */
static inline QW SqrtX(QW v)
{
    u32 a[4], out[4] = SLY2_HOST_ZERO_LANES;
    Sly2HostUnpack(v, a);
    out[0] = sly2_host_fadd(0u, sly2_host_fsqrt(a[0]));
    return Sly2HostPack(out);
}

/* every lane of `v` times 1 / lane x of `divisor` (vdiv into Q with vf0's w of 1.0, then vmulq.xyzw); a zero
   divisor makes Q the largest magnitude with the sign of the operands */
static inline QW ScaleByReciprocalX(QW v, QW divisor)
{
    u32 a[4], d[4], scaled[4], q;
    int lane;
    Sly2HostUnpack(v, a);
    Sly2HostUnpack(divisor, d);
    q = sly2_host_fdiv(SLY2_HOST_ONE, d[0]);
    for (lane = 0; lane < 4; ++lane) {
        scaled[lane] = sly2_host_fmul(a[lane], q);
    }
    return Sly2HostPack(scaled);
}

/* every lane of `v` times lane x of `s` (vmulx.xyzw) */
static inline QW VectorScaleX(QW v, QW s)
{
    u32 a[4], factor[4], scaled[4];
    int lane;
    Sly2HostUnpack(v, a);
    Sly2HostUnpack(s, factor);
    for (lane = 0; lane < 4; ++lane) {
        scaled[lane] = sly2_host_fmul(a[lane], factor[0]);
    }
    return Sly2HostPack(scaled);
}

/* lanes x and y of `first` times those of `second` (vmul.xy); lanes z and w are not written */
static inline QW VectorMultiplyXy(QW first, QW second)
{
    u32 a[4], b[4], product[4] = SLY2_HOST_ZERO_LANES;
    Sly2HostUnpack(first, a);
    Sly2HostUnpack(second, b);
    product[0] = sly2_host_fmul(a[0], b[0]);
    product[1] = sly2_host_fmul(a[1], b[1]);
    return Sly2HostPack(product);
}

/* lane x plus lane y, in lane x (vaddy.x); the other lanes are not written */
static inline QW SumXyInX(QW v)
{
    u32 a[4], sum[4] = SLY2_HOST_ZERO_LANES;
    Sly2HostUnpack(v, a);
    sum[0] = sly2_host_fadd(a[0], a[1]);
    return Sly2HostPack(sum);
}

/* x*x' + y*y' in lane x (vmul.xy then vaddy.x); lane y holds y*y', lanes z and w are not written */
static inline QW DotProductXy(QW first, QW second)
{
    u32 a[4], b[4], products[4] = SLY2_HOST_ZERO_LANES;
    Sly2HostUnpack(first, a);
    Sly2HostUnpack(second, b);
    products[0] = sly2_host_fmul(a[0], b[0]);
    products[1] = sly2_host_fmul(a[1], b[1]);
    products[0] = sly2_host_fadd(products[0], products[1]);
    return Sly2HostPack(products);
}

/* x*x + y*y in lane x, the squared length in the xy plane */
static inline QW SquaredLengthXy(QW v) { return DotProductXy(v, v); }

/* a point through a 4x3 matrix given as rows: row0 * v.x + row1 * v.y + row2 * v.z + row3 * 1 in xyz, accumulated
   in that order (vmulax, vmadday, vmaddaz, vmaddw with vf0's w); lane w is not written */
static inline QW TransformPoint(QW v, QW row0, QW row1, QW row2, QW row3)
{
    u32 a[4], r0[4], r1[4], r2[4], r3[4], point[4] = SLY2_HOST_ZERO_LANES;
    int lane;
    Sly2HostUnpack(v, a);
    Sly2HostUnpack(row0, r0);
    Sly2HostUnpack(row1, r1);
    Sly2HostUnpack(row2, r2);
    Sly2HostUnpack(row3, r3);
    for (lane = 0; lane < 3; ++lane) {
        u32 accumulator = sly2_host_fmul(r0[lane], a[0]);
        accumulator = sly2_host_fadd(accumulator, sly2_host_fmul(r1[lane], a[1]));
        accumulator = sly2_host_fadd(accumulator, sly2_host_fmul(r2[lane], a[2]));
        point[lane] = sly2_host_fadd(accumulator, sly2_host_fmul(r3[lane], SLY2_HOST_ONE));
    }
    return Sly2HostPack(point);
}

/* the zero vector (vsub.xyzw of vf0 from itself) */
static inline QW VectorZero(void)
{
    u32 zero[4] = SLY2_HOST_ZERO_LANES;
    return Sly2HostPack(zero);
}

/* a + b * s.x in every lane: vadda.xyzw puts a + vf0 in the accumulator, so lane w gains 1; vmaddx.xyzw adds b * s.x */
static inline QW ScaleAddX(QW a, QW b, QW s)
{
    u32 av[4], bv[4], sv[4], sum[4];
    const u32 vf0[4] = {0u, 0u, 0u, SLY2_HOST_ONE};
    int lane;
    Sly2HostUnpack(a, av);
    Sly2HostUnpack(b, bv);
    Sly2HostUnpack(s, sv);
    for (lane = 0; lane < 4; ++lane) {
        sum[lane] = sly2_host_fadd(sly2_host_fadd(av[lane], vf0[lane]), sly2_host_fmul(bv[lane], sv[0]));
    }
    return Sly2HostPack(sum);
}

/* a + b * sb.x + c * sc.x in every lane (vadda.xyzw, vmaddax.xyzw, vmaddx.xyzw); lane w gains 1 from vf0 */
static inline QW ScaleAddTwoX(QW a, QW b, QW sb, QW c, QW sc)
{
    u32 av[4], bv[4], sbv[4], cv[4], scv[4], sum[4];
    const u32 vf0[4] = {0u, 0u, 0u, SLY2_HOST_ONE};
    int lane;
    Sly2HostUnpack(a, av);
    Sly2HostUnpack(b, bv);
    Sly2HostUnpack(sb, sbv);
    Sly2HostUnpack(c, cv);
    Sly2HostUnpack(sc, scv);
    for (lane = 0; lane < 4; ++lane) {
        u32 accumulator = sly2_host_fadd(av[lane], vf0[lane]);
        accumulator = sly2_host_fadd(accumulator, sly2_host_fmul(bv[lane], sbv[0]));
        sum[lane] = sly2_host_fadd(accumulator, sly2_host_fmul(cv[lane], scv[0]));
    }
    return Sly2HostPack(sum);
}

/* a float's bits into lane x of a vector (qmtc2.ni of a general register); the other lanes are the upper bits of
   the register, the sign extension in word 1 and zero above */
static inline QW VectorFromFloat(float value)
{
    return QuadFromFloat(value);
}

/* a 32-bit word into lane x (qmtc2.ni); retail's general register holds it sign-extended, as for a float */
static inline QW VectorFromWord(u32 word)
{
    u32 words[4] = {word, Sly2HostSignWord(word), 0u, 0u};
    return Sly2HostPack(words);
}

/* per-lane maximum of x, y and z (vmax.xyz); lane w is not written */
static inline QW VectorMaxXyz(QW first, QW second)
{
    u32 a[4], b[4], maximum[4] = SLY2_HOST_ZERO_LANES;
    int lane;
    Sly2HostUnpack(first, a);
    Sly2HostUnpack(second, b);
    for (lane = 0; lane < 3; ++lane) {
        maximum[lane] = sly2_host_fmax(a[lane], b[lane]);
    }
    return Sly2HostPack(maximum);
}

/* per-lane minimum of x, y and z (vmini.xyz); lane w is not written */
static inline QW VectorMiniXyz(QW first, QW second)
{
    u32 a[4], b[4], minimum[4] = SLY2_HOST_ZERO_LANES;
    int lane;
    Sly2HostUnpack(first, a);
    Sly2HostUnpack(second, b);
    for (lane = 0; lane < 3; ++lane) {
        minimum[lane] = sly2_host_fmin(a[lane], b[lane]);
    }
    return Sly2HostPack(minimum);
}

/* x*x' + y*y' + z*z' in lane x, formed as (x*x' + y*y') + 1.0 * (z*z'); lanes y and z hold the products of y and z,
   lane w is not written */
static inline QW DotProduct(QW first, QW second)
{
    u32 a[4], b[4], products[4] = SLY2_HOST_ZERO_LANES;
    Sly2HostUnpack(first, a);
    Sly2HostUnpack(second, b);
    products[1] = sly2_host_fmul(a[1], b[1]);
    products[2] = sly2_host_fmul(a[2], b[2]);
    products[0] = sly2_host_fadd(sly2_host_fadd(sly2_host_fmul(a[0], b[0]), products[1]),
                                 sly2_host_fmul(SLY2_HOST_ONE, products[2]));
    return Sly2HostPack(products);
}

/* the cross product first x second in xyz (vopmula.xyz then vopmsub.xyz): each lane is one product minus another,
   (first.y * second.z) - (second.y * first.z) and so on; lane w is not written */
static inline QW CrossProduct(QW first, QW second)
{
    u32 f[4], s[4], product[4] = SLY2_HOST_ZERO_LANES;
    Sly2HostUnpack(first, f);
    Sly2HostUnpack(second, s);
    product[0] = sly2_host_fsub(sly2_host_fmul(f[1], s[2]), sly2_host_fmul(s[1], f[2]));
    product[1] = sly2_host_fsub(sly2_host_fmul(f[2], s[0]), sly2_host_fmul(s[2], f[0]));
    product[2] = sly2_host_fsub(sly2_host_fmul(f[0], s[1]), sly2_host_fmul(s[0], f[1]));
    return Sly2HostPack(product);
}

/* v rotated by three rows, no translation: row0 * v.x + row1 * v.y + row2 * v.z in xyz (vmulax, vmadday, vmaddz);
   lane w is not written */
static inline QW TransformVector(QW v, QW row0, QW row1, QW row2)
{
    u32 a[4], r0[4], r1[4], r2[4], out[4] = SLY2_HOST_ZERO_LANES;
    int lane;
    Sly2HostUnpack(v, a);
    Sly2HostUnpack(row0, r0);
    Sly2HostUnpack(row1, r1);
    Sly2HostUnpack(row2, r2);
    for (lane = 0; lane < 3; ++lane) {
        u32 accumulator = sly2_host_fmul(r0[lane], a[0]);
        accumulator = sly2_host_fadd(accumulator, sly2_host_fmul(r1[lane], a[1]));
        out[lane] = sly2_host_fadd(accumulator, sly2_host_fmul(r2[lane], a[2]));
    }
    return Sly2HostPack(out);
}

/* the three rows of a 3x3 matrix each dotted with `v`, in lanes xyz (a matrix applied transposed): the products of
   each row with v are formed over all four lanes, then through the accumulator lane x gets (p0.x + p0.y) + 1.0 * p0.z,
   lane y (p1.y + p1.x) + 1.0 * p1.z and lane z (p2.z + p2.x) + 1.0 * p2.y; lane w is not written */
static inline QW RowDots(QW row0, QW row1, QW row2, QW v)
{
    u32 r0[4], r1[4], r2[4], a[4], p0[4], p1[4], p2[4], result[4] = SLY2_HOST_ZERO_LANES;
    int lane;
    Sly2HostUnpack(row0, r0);
    Sly2HostUnpack(row1, r1);
    Sly2HostUnpack(row2, r2);
    Sly2HostUnpack(v, a);
    for (lane = 0; lane < 4; ++lane) {
        p0[lane] = sly2_host_fmul(r0[lane], a[lane]);
        p1[lane] = sly2_host_fmul(r1[lane], a[lane]);
        p2[lane] = sly2_host_fmul(r2[lane], a[lane]);
    }
    result[0] = sly2_host_fadd(sly2_host_fadd(p0[0], p0[1]), sly2_host_fmul(SLY2_HOST_ONE, p0[2]));
    result[1] = sly2_host_fadd(sly2_host_fadd(p1[1], p1[0]), sly2_host_fmul(SLY2_HOST_ONE, p1[2]));
    result[2] = sly2_host_fadd(sly2_host_fadd(p2[2], p2[0]), sly2_host_fmul(SLY2_HOST_ONE, p2[1]));
    return Sly2HostPack(result);
}

/* a * scaleA.x + b * scaleB.x in every lane (vmulax.xyzw, vmaddx.xyzw) */
static inline QW BlendX(QW scaleA, QW a, QW scaleB, QW b)
{
    u32 sa[4], av[4], sb[4], bv[4], sum[4];
    int lane;
    Sly2HostUnpack(scaleA, sa);
    Sly2HostUnpack(a, av);
    Sly2HostUnpack(scaleB, sb);
    Sly2HostUnpack(b, bv);
    for (lane = 0; lane < 4; ++lane) {
        sum[lane] = sly2_host_fadd(sly2_host_fmul(av[lane], sa[0]), sly2_host_fmul(bv[lane], sb[0]));
    }
    return Sly2HostPack(sum);
}

/* lane x as a 32-bit word (qmfc2.ni) */
/* The holder forms of the helpers above: the same values, the quadword a member of a struct (retail's reason is the stack home GCC then
   keeps for the VU temporary, which does not exist on a host). */
typedef struct VectorHolder { QW m_q; } VectorHolder;

static inline VectorHolder VectorHolderFromFloat(float value)
{
    VectorHolder holder;
    holder.m_q = VectorFromFloat(value);
    return holder;
}

static inline VectorHolder VectorHolderFromWord(u32 word)
{
    VectorHolder holder;
    holder.m_q = VectorFromWord(word);
    return holder;
}

/* lw into a holder: the word in the low 32 bits and, as lw sign-extends into the 64-bit register, its sign in the next word, as
   VectorFromWord has it; the rest is zero where retail's register held whatever it held */
static inline VectorHolder VectorHolderLoadWord(const u32 *word)
{
    return VectorHolderFromWord(*word);
}

#ifdef __cplusplus
/* a float read through its address in lane x of a holder, the other lanes 0 (the decompilation's form keeps the operand in memory for GCC) */
static inline VectorHolder VectorHolderFromMemory(const float &value)
{
    return VectorHolderFromFloat(value);
}
#endif

/* lane x of a VU product as a float (mtc1 of the low word) */
static inline float LaneXMoved(QW v)
{
    return LaneX(v);
}

static inline u32 VectorWordX(QW v)
{
    u32 words[4];
    Sly2HostUnpack(v, words);
    return words[0];
}

/* the forms the decompilation's units name for the helpers above */
static inline VectorHolder VectorHolderMoveFloat(float value)
{
    VectorHolder holder;
    holder.m_q = VectorFromFloat(value);
    return holder;
}

static inline u32 DotProductWord(QW first, QW second)
{
    return VectorWordX(DotProduct(first, second));
}

static inline QW TransformVectorRowsFirst(QW v, QW row0, QW row1, QW row2)
{
    return TransformVector(v, row0, row1, row2);
}

/* a quadword moved into a VU0 register: the same bits */
static inline QW VectorFromQuad(QW quad) { return quad; }

/* a VU0 register moved into a general register: the same bits */
static inline QW GeneralFromVector(QW vector) { return vector; }

#endif
