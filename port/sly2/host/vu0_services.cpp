// SPDX-License-Identifier: AGPL-3.0-or-later
// Host versions of the game's VU0 functions. A function with a VU0 instruction stays assembly in the decompilation (and is no match in `src/`); this is
// the port's own reimplementation, written from what retail's bytes do (read from the executable of the disc, 2026-12-05), not a match.

#include <cmath>

#include "alo.h"
#include "clq.h"
#include "sly2.h"
#include "so.h"
#include "sw.h"
#include "xf.h"

void ConvertHsvToRgb(VECTOR* hsv, VECTOR* rgb);

extern "C" {
extern SW g_sw;
extern LM g_2bbb60;
float GLimitLm__FP2LMf(LM* lm, float g);

// GreyColor_1ed2d8 (0x1ED2D8, 208 bytes): when SW::field_0x3E38 is set (the load request's bit 0x20: the colour-less mode), a colour becomes grey.
// The brightness is the dot of the colour with (0.3, 0.6, 0.1) (vmul.xyz, then vadday.x and vmaddz.x add x + y + z into one lane), raised to the power
// 0.6 (PowF_245b58 with the exponent at 0x2C3698), limited by the game's LM at 0x2BBB60, and ConvertHsvToRgb turns hue 60 (0x2C3690), saturation 0
// (0x2C3694) and that value into the colour: the three channels all take the value. Its w is untouched. With the field clear it does nothing.
void GreyColor_1ed2d8(VECTOR* rgb) {
    if (g_sw.field_0x3E38 == 0) return;
    const float brightness = rgb->x * 0.3f + rgb->y * 0.6f + rgb->z * 0.1f;
    VECTOR hsv;
    hsv.x = 60.0f;
    hsv.y = 0.0f;
    hsv.z = GLimitLm__FP2LMf(&g_2bbb60, std::pow(brightness, 0.6f));
    ConvertHsvToRgb(&hsv, rgb);
}

// BuildOrthonormalMatrixY__FP6VECTORT0P7MATRIX3 (0x11B830, 264 bytes): three unit rows, the first along a direction (y), the second perpendicular to it
// and to an up vector, the third their cross product. Retail takes the matrix in a0 and the two vectors in registers; the caller on a host passes the
// matrix pointer first and the vectors as 128-bit values (callers that return the matrix by value, `MATRIX3Q f(QW, QW)`, use another ABI and
// need their own entry). The direction is normalised (a length under 0.0001 gives (1, 0, 0, 0)); row 1 is up x row 0, normalised; when that is
// under 0.0001 long (up parallel to the direction) retail asks GetPerpendicularVector for it (below); row 2 is row 0 x row 1. The fourth lanes are left 0.
typedef unsigned __int128 Quad;

}  // extern "C"

namespace {

struct Vec3 {
    float x, y, z;
};

Vec3 Load(Quad quad) {
    float lanes[4];
    __builtin_memcpy(lanes, &quad, sizeof lanes);
    return {lanes[0], lanes[1], lanes[2]};
}

float Length(const Vec3& vector) { return std::sqrt((vector.x * vector.x + vector.y * vector.y) + vector.z * vector.z); }

Vec3 Cross(const Vec3& a, const Vec3& b) { return {a.y * b.z - b.y * a.z, a.z * b.x - b.z * a.x, a.x * b.y - b.x * a.y}; }

void Store(float* row, const Vec3& vector) {
    row[0] = vector.x;
    row[1] = vector.y;
    row[2] = vector.z;
    row[3] = 0.0f;
}

Quad Pack(const Vec3& vector) {
    const float lanes[4] = {vector.x, vector.y, vector.z, 0.0f};
    Quad quad;
    __builtin_memcpy(&quad, lanes, sizeof quad);
    return quad;
}

float Abs(float value) { return value < 0.0f ? -value : value; }

// GetPerpendicularVector (0x11E390, 288 bytes): a unit vector perpendicular to the argument. It takes the argument's smallest component (by absolute
// value; ties go to x, then y), makes a first perpendicular p from the other two with one sign flip ((0, z, -y) for x, (z, 0, -x) for y, (y, -x, 0)
// for z), and returns the argument x p, normalised. The fourth lane is left 0 (retail's holds a stray word).
Vec3 Perpendicular(const Vec3& a) {
    Vec3 p;
    if (Abs(a.x) <= Abs(a.y)) {
        p = Abs(a.x) <= Abs(a.z) ? Vec3{0.0f, a.z, -a.y} : Vec3{a.y, -a.x, 0.0f};
    } else {
        p = Abs(a.y) <= Abs(a.z) ? Vec3{a.z, 0.0f, -a.x} : Vec3{a.y, -a.x, 0.0f};
    }
    const Vec3 cross = Cross(a, p);
    const float scale = 1.0f / Length(cross);
    return {cross.x * scale, cross.y * scale, cross.z * scale};
}

}  // namespace

extern "C" Quad GetPerpendicularVector(Quad a) { return Pack(Perpendicular(Load(a))); }

extern "C" void* BuildOrthonormalMatrixY__FP6VECTORT0P7MATRIX3(float* matrix, Quad direction, Quad up) {
    constexpr float kTiny = 0.0001f;
    const Vec3 y = Load(direction);
    const Vec3 upward = Load(up);
    const float length = Length(y);
    Vec3 row0 = {1.0f, 0.0f, 0.0f};
    if (!(length < kTiny)) {
        const float scale = 1.0f / length;
        row0 = {y.x * scale, y.y * scale, y.z * scale};
    }
    const Vec3 cross = Cross(upward, row0);
    const float cross_length = Length(cross);
    Vec3 row1;
    if (cross_length < kTiny) {
        row1 = Perpendicular(row0);
    } else {
        const float scale = 1.0f / cross_length;
        row1 = {cross.x * scale, cross.y * scale, cross.z * scale};
    }
    Store(matrix, row0);
    Store(matrix + 4, row1);
    Store(matrix + 8, Cross(row0, row1));
    return matrix;
}

namespace {

// A VU register as four floats. A VU0 multiply-add with the .xyz field leaves the destination's w lane as it was; `Row` keeps it the same way.
struct Row {
    float x, y, z, w;
};

struct Rows3 {
    Row row[3];
} __attribute__((aligned(16)));

// vmulax.xyz acc, A, Bx; vmadday.xyz acc, C, By; vmaddz.xyz dest, E, Bz: B times the matrix of rows A, C, E (a row vector on the left). The w lane is
// that of the destination register's earlier value, `previous`.
Row Transform(const Row& previous, const Row& a, const Row& c, const Row& e, const Row& b) {
    Row result;
    result.x = (a.x * b.x + c.x * b.y) + e.x * b.z;
    result.y = (a.y * b.x + c.y * b.y) + e.y * b.z;
    result.z = (a.z * b.x + c.z * b.y) + e.z * b.z;
    result.w = previous.w;
    return result;
}

Vec3 CrossRow(const Row& a, const Row& b) { return Cross({a.x, a.y, a.z}, {b.x, b.y, b.z}); }

}  // namespace

// InvertMatrix3 (0x11B340, 144 bytes): writes the inverse of the 3x3 rotation held as three quadword rows of the second argument into the first
// (returned too: retail leaves it in v0). The cross products of the row pairs (b x c, c x a, a x b), the determinant a . (b x c) as one lane (vmul.xyz
// and vmulax.w, vmadday.w, vmaddz.w), 1/det by vdiv, the cofactors transposed and scaled. The fourth lanes are left 0 (retail's hold stale words).
extern "C" float* InvertMatrix3(float* inverse, const float* matrix) {
    const Row a = {matrix[0], matrix[1], matrix[2], 0.0f};
    const Row b = {matrix[4], matrix[5], matrix[6], 0.0f};
    const Row c = {matrix[8], matrix[9], matrix[10], 0.0f};
    const Vec3 bc = CrossRow(b, c);
    const Vec3 ca = CrossRow(c, a);
    const Vec3 ab = CrossRow(a, b);
    const float determinant = (a.x * bc.x + a.y * bc.y) + a.z * bc.z;
    const float scale = 1.0f / determinant;
    Store(inverse, {bc.x * scale, ca.x * scale, ab.x * scale});
    Store(inverse + 4, {bc.y * scale, ca.y * scale, ab.y * scale});
    Store(inverse + 8, {bc.z * scale, ca.z * scale, ab.z * scale});
    return inverse;
}

// ConvertXfMat (0x22FD38, 520 bytes): writes a 3x4 matrix (three rows) through its first argument and returns that address; the next two are the XF of
// the matrix and of the parent, the last the matrix to convert. Callers that take the rows by value come through ConvertXfMatByValue. With a source XF (from) and a parent XF, the source's world matrix
// (rows at +0x40) is taken into the parent's frame (times the inverse of the parent's world rotation) and `matrix` by that, row by row; with only one XF,
// that XF's rotation (the source's, or the parent's inverse) is applied; with none `matrix` is returned as it is. The fourth lanes follow the VU0 code's
// leftovers (see `Transform`).
extern "C" Rows3* ConvertXfMat(Rows3* converted, const char* from, const char* parent, const Rows3* matrix) {
    Rows3 result;
    const Rows3& m = *matrix;
    if (from != nullptr) {
        const Row* source = reinterpret_cast<const Row*>(from + 0x40);
        if (parent != nullptr) {
            Rows3 inverse;
            InvertMatrix3(&inverse.row[0].x, reinterpret_cast<const float*>(parent + 0x40));
            const Row& i0 = inverse.row[0];
            const Row& i1 = inverse.row[1];
            const Row& i2 = inverse.row[2];
            const Row p0 = Transform(source[0], i0, i1, i2, source[0]);
            const Row p1 = Transform(source[1], i0, i1, i2, source[1]);
            const Row p2 = Transform(i0, i0, i1, i2, source[2]);
            result.row[2] = Transform(m.row[2], p0, p1, p2, m.row[2]);
            result.row[0] = Transform(m.row[0], p0, p1, p2, m.row[0]);
            result.row[1] = Transform(p0, p0, p1, p2, m.row[1]);
        } else {
            result.row[2] = Transform(m.row[2], source[0], source[1], source[2], m.row[2]);
            result.row[0] = Transform(m.row[0], source[0], source[1], source[2], m.row[0]);
            result.row[1] = Transform(source[0], source[0], source[1], source[2], m.row[1]);
        }
    } else if (parent != nullptr) {
        Rows3 inverse;
        InvertMatrix3(&inverse.row[0].x, reinterpret_cast<const float*>(parent + 0x40));
        const Row& i0 = inverse.row[0];
        const Row& i1 = inverse.row[1];
        const Row& i2 = inverse.row[2];
        result.row[2] = Transform(m.row[2], i0, i1, i2, m.row[2]);
        result.row[0] = Transform(m.row[0], i0, i1, i2, m.row[0]);
        result.row[1] = Transform(i0, i0, i1, i2, m.row[1]);
    } else {
        result = m;
    }
    *converted = result;
    return converted;
}

// HookupCg__FP2CG (0x1C0880, 160 bytes): the path graph's vertices each keep a list of the vertices they connect to, an entry a pointer and a word;
// this fills each word with the flat (x, y) distance between the two vertices: vsub.xyzw of the positions, vmul.xy, vaddy.x for dx*dx + dy*dy, vsqrt,
// and the result stored (the low word of the register) into the entry. The structures here are the host's own natural layout, the one the staged
// SetupDefaultPathzone builds (a CGV, 0x30 bytes, is its position, the count of its list, the list's pointer and two words; an entry a vertex pointer and a word: 16 bytes with
// the padding), not retail's 4-byte pointers.
namespace {

struct GraphVertex;
struct GraphLink {
    GraphVertex* vertex;
    float distance;
};
struct GraphVertex {
    float position[4];
    int linkCount;
    GraphLink* links;
    int padding[2];
} __attribute__((aligned(16)));
struct Graph {
    int vertexCount;
    GraphVertex* vertices;
};

}  // namespace

extern "C" void HookupCg__FP2CG(Graph* graph) {
    for (int index = 0; index < graph->vertexCount; ++index) {
        GraphVertex& vertex = graph->vertices[index];
        for (int link = 0; link < vertex.linkCount; ++link) {
            const float* other = vertex.links[link].vertex->position;
            const float dx = vertex.position[0] - other[0];
            const float dy = vertex.position[1] - other[1];
            vertex.links[link].distance = std::sqrt(dx * dx + dy * dy);
        }
    }
}

// ---- matrix helpers (read from retail's bytes, 2026-12-06) ----------------------------------------------------------------------------------
// The VU0 accumulates a product as ((a*b + c*d) + e*f) + g*h in float, one rounding per step: the loops below keep that order and stop the compiler
// from fusing a multiply and an add.
#pragma clang fp contract(off)

// operator*(const MATRIX4&, const MATRIX4&) (0x11C168, 64 bytes; symbol __ml__FRC7MATRIX4T0): retail loads the two matrices' rows into vf1-vf4 and
// vf5-vf8, calls the VU0 microprogram at 0xC and stores vf5-vf8 as the result (its address comes in a0, the operands in a1 and a2). Matrices hold
// their basis vectors in rows and the translation in row 3, and the game writes a product the way of column vectors: `A * B` applies B first, then A
// (matWorld = parent * local, clip = projection * inverse(basis)). In rows that is row i of B times A, so every name of the operator below hands its
// operands to Multiply4 swapped. A caller that returns the matrix by value takes the host compiler's convention for a 64-byte result, not retail's
// hidden first argument; callers that pass the result's address first use the void overload.
// Multiply4 itself is the plain product, row i of `first` times `second`: apply first, then second.
static void Multiply4(MATRIX4* out, const MATRIX4* first, const MATRIX4* second) {
    float product[4][4];
    for (int row = 0; row < 4; ++row)
        for (int column = 0; column < 4; ++column) {
            float sum = first->mat[row][0] * second->mat[0][column];
            sum = sum + first->mat[row][1] * second->mat[1][column];
            sum = sum + first->mat[row][2] * second->mat[2][column];
            sum = sum + first->mat[row][3] * second->mat[3][column];
            product[row][column] = sum;
        }
    __builtin_memcpy(out->mat, product, sizeof product);
}

MATRIX4 operator*(const MATRIX4& left, const MATRIX4& right) {
    MATRIX4 out;
    Multiply4(&out, &right, &left);
    return out;
}
void __ml__FRC7MATRIX4T0(MATRIX4* out, const MATRIX4* left, const MATRIX4* right) { Multiply4(out, right, left); }
extern "C" MATRIX4 __ml__FRC7MATRIX4T0(const MATRIX4& left, const MATRIX4& right) { return left * right; }
// what the staging calls it in a unit that declares it with C linkage and the result's address first
extern "C" void __ml__FRC7MATRIX4T0ByAddress(MATRIX4* out, const MATRIX4* left, const MATRIX4* right) { Multiply4(out, right, left); }
// The staging gives each unit that declares the function its own name (cADDRESS__ml__FRC7MATRIX4T0), because the units declare it with different
// argument lists: the result by value, or its address first.
extern "C" MATRIX4 c15BFD8__ml__FRC7MATRIX4T0(const MATRIX4& left, const MATRIX4& right) { return left * right; }
extern "C" MATRIX4 c14D8F8__ml__FRC7MATRIX4T0(const MATRIX4& left, const MATRIX4& right) { return left * right; }
extern "C" MATRIX4 c1A71B0__ml__FRC7MATRIX4T0(const MATRIX4& left, const MATRIX4& right) { return left * right; }
extern "C" MATRIX4 c1CD098__ml__FRC7MATRIX4T0(const MATRIX4& left, const MATRIX4& right) { return left * right; }
extern "C" void c1A5EE8__ml__FRC7MATRIX4T0(MATRIX4* out, const MATRIX4* left, const MATRIX4* right) { Multiply4(out, right, left); }
extern "C" void c169AC8__ml__FRC7MATRIX4T0(MATRIX4* out, const MATRIX4* left, const MATRIX4* right) { Multiply4(out, right, left); }

// UpdateAloXfWorld (0x22FAA0): the world matrix of every transform of an object, matWorld = mat x parent's matWorld (the VU0 microprogram at 0x60 is the
// same product as operator*), in the order of the pool so a parent that is an earlier entry of it is current. A transform with no parent takes the identity
// (retail's table at 0x2A2D30), and takes the parent's generation when that is newer. The function ends in func_0022FA20, which is C.
extern "C" void func_0022FA20(SO* so);
extern "C" void UpdateAloXfWorld(SO* object) {
    static MATRIX4 identity;
    for (int row = 0; row < 4; ++row)
        for (int column = 0; column < 4; ++column) identity.mat[row][column] = row == column ? 1.0f : 0.0f;
    XF* transforms = reinterpret_cast<XF*>(object->axf);
    for (int index = 0; index < object->cxf; ++index) {
        XF* transform = &transforms[index];
        XF* parent = transform->pxfParent;
        Multiply4(&transform->matWorld, &transform->mat, parent != nullptr ? &parent->matWorld : &identity);
        if (parent != nullptr && transform->generation < parent->generation) transform->generation = parent->generation;
    }
    func_0022FA20(object);
}

// MatMulMatTransMat (0x11BC00, 136 bytes): out = transpose(first) x second, three rows each (a0 = out, a1 = first, a2 = second; it returns a0). Row k of the
// result is the sum over i of second.row[i] * first[i][k] (vmulaz / vmaddaz / vmaddz for k = 2, the x and y lanes the same way), in the four lanes
// of the rows, so a fourth lane of second's rows is carried (the result's is then not 0 unless second's are). Retail builds the rows on the stack and
// copies 48 bytes to out.
extern "C" float* MatMulMatTransMat(float* out, const float* first, const float* second) {
    float product[3][4];
    for (int k = 0; k < 3; ++k)
        for (int lane = 0; lane < 4; ++lane) {
            float sum = second[0 * 4 + lane] * first[0 * 4 + k];
            sum = sum + second[1 * 4 + lane] * first[1 * 4 + k];
            sum = sum + second[2 * 4 + lane] * first[2 * 4 + k];
            product[k][lane] = sum;
        }
    __builtin_memcpy(out, product, sizeof product);
    return out;
}

// NormalizeRotateMatrix3__FP7MATRIX3 (0x11B3D0, 160 bytes): makes three rows an orthonormal basis in place, keeping the first row's direction: row 0 is
// divided by its length (all four lanes, as vmulq does), row 2 becomes the normalised row0 x row1, and row 1 the normalised row2 x row0. A length is
// sqrt((x*x + y*y) + z*z) and the division is 1 / length once, then a multiply, as retail's vsqrt / vdiv pair. The cross products write x, y and z only, so
// the fourth lane of row 2 and row 1 is the lane of the row that held it, scaled by the normalisation (0 for a rotation).
namespace {
float Length3(const float* row) { return std::sqrt((row[0] * row[0] + row[1] * row[1]) + row[2] * row[2]); }
void Scale4(float* row, float factor) {
    for (int lane = 0; lane < 4; ++lane) row[lane] = row[lane] * factor;
}
void Cross3(float* out, const float* left, const float* right) {  // x, y, z of left x right; out's fourth lane stays
    const float x = left[1] * right[2] - left[2] * right[1];
    const float y = left[2] * right[0] - left[0] * right[2];
    const float z = left[0] * right[1] - left[1] * right[0];
    out[0] = x;
    out[1] = y;
    out[2] = z;
}
}  // namespace

extern "C" void NormalizeRotateMatrix3__FP7MATRIX3(float* matrix) {
    float* row0 = matrix;
    float* row1 = matrix + 4;
    float* row2 = matrix + 8;
    float first[4], second[4], third[4];
    __builtin_memcpy(first, row0, sizeof first);
    Scale4(first, 1.0f / Length3(first));                       // row 0, normalised
    __builtin_memcpy(second, row1, sizeof second);              // the old row 1, whose fourth lane the cross product keeps
    Cross3(second, first, row1);                                // row0 x row1
    __builtin_memcpy(third, second, sizeof third);
    Scale4(third, 1.0f / Length3(third));                       // row 2, normalised
    float basis[4];
    __builtin_memcpy(basis, first, sizeof basis);               // vf3 still holds row 0: the cross product's destination keeps its fourth lane
    Cross3(basis, third, first);                                // row2 x row0
    Scale4(basis, 1.0f / Length3(basis));                       // row 1, normalised
    __builtin_memcpy(row0, first, sizeof first);
    __builtin_memcpy(row2, third, sizeof third);
    __builtin_memcpy(row1, basis, sizeof basis);
}

// EvaluateBezierPos__FfffP6VECTORN63 (0x117120, 488 bytes): a cubic Hermite segment. T is the segment's duration, t the time into it, u = t / T, s = 1 - u,
// and p0, m0, p1, m1 the end points and their tangents (four 128-bit values, all four lanes computed). `scale` is the third float (the callers pass 1.0
// or a speed factor). Each output is written when its pointer is not null:
//   position     = p0*(s^3 + 3*u*s^2) + m0*(T*u*s^2) + m1*(-T*u^2*s) + p1*(u^3 + 3*u^2*s)
//   velocity     = scale * ((p1 - p0)*(6u(1-u)/T) + m0*(1 - 4u + 3u^2) + m1*(u(3u - 2)))
//   acceleration = scale^2/T * ((p1 - p0)*((6 - 12u)/T) + m0*(6u - 4) + m1*(6u - 2))
// each sum taken in that order (the accumulator first takes the p0 / p1 - p0 term).
namespace {
void Combine4(float* out, const float* a, float ca, const float* b, float cb, const float* c, float cc, const float* d, float cd) {
    for (int lane = 0; lane < 4; ++lane) {
        float sum = a[lane] * ca;
        sum = sum + b[lane] * cb;
        sum = sum + c[lane] * cc;
        sum = sum + d[lane] * cd;
        out[lane] = sum;
    }
}
void Combine3(float* out, const float* a, float ca, const float* b, float cb, const float* c, float cc) {
    for (int lane = 0; lane < 4; ++lane) {
        float sum = a[lane] * ca;
        sum = sum + b[lane] * cb;
        sum = sum + c[lane] * cc;
        out[lane] = sum;
    }
}
void Unpack(float* lanes, Quad quad) { __builtin_memcpy(lanes, &quad, 16); }
}  // namespace

extern "C" void EvaluateBezierPos__FfffP6VECTORN63(float duration, float time, float scale, Quad start, Quad startTangent, Quad end, Quad endTangent,
                                                   Quad* position, Quad* velocity, Quad* acceleration) {
    float p0[4], m0[4], p1[4], m1[4];
    Unpack(p0, start);
    Unpack(m0, startTangent);
    Unpack(p1, end);
    Unpack(m1, endTangent);
    const float u = time / duration;
    const float s = 1.0f - u;
    if (position) {
        float uss = (u * s) * s;
        float uus = (u * u) * s;
        float sss = (s * s) * s;
        const float coefficientStart = sss + uss * 3.0f;
        const float coefficientStartTangent = uss * duration;
        const float coefficientEndTangent = (-uus) * duration;
        const float coefficientEnd = (u * u) * u + uus * 3.0f;
        float result[4];
        Combine4(result, p0, coefficientStart, m0, coefficientStartTangent, m1, coefficientEndTangent, p1, coefficientEnd);
        __builtin_memcpy(position, result, 16);
    }
    float delta[4];
    for (int lane = 0; lane < 4; ++lane) delta[lane] = p1[lane] - p0[lane];
    if (velocity) {
        const float chord = (u * (6.0f - u * 6.0f)) / duration;
        const float tangentStart = 1.0f - u * (4.0f - u * 3.0f);
        const float tangentEnd = u * (u * 3.0f + -2.0f);
        float sum[4];
        Combine3(sum, delta, chord, m0, tangentStart, m1, tangentEnd);
        for (int lane = 0; lane < 4; ++lane) sum[lane] = sum[lane] * scale;
        __builtin_memcpy(velocity, sum, 16);
    }
    if (acceleration) {
        const float speed = (scale * scale) / duration;
        const float chord = (6.0f - u * 12.0f) / duration;
        const float tangentStart = u * 6.0f - 4.0f;
        const float tangentEnd = u * 6.0f - 2.0f;
        float sum[4];
        Combine3(sum, delta, chord, m0, tangentStart, m1, tangentEnd);
        for (int lane = 0; lane < 4; ++lane) sum[lane] = sum[lane] * speed;
        __builtin_memcpy(acceleration, sum, 16);
    }
}

// ---- four functions that hold VU0 instructions of their own (read from retail's bytes, 2026-12-29) --------------------------------------------
#include "cg.h"
#include "cm.h"
#include "oxa.h"

extern "C" {

// PcgtPointInCgQuick (0x1BF110, 232 bytes): the face of a path graph under a point, 0 when there is none. It walks the graph's BSP with the point as
// (x, y, -1): a node's line gives x * xNormal + y * yNormal - gDist, over 0 for the child in front. A leaf counts when it is inside the graph,
// or always when bit 0 of `any` is set. A walk that reaches the end of the nodes finds nothing.
CGF* PcgtPointInCgQuick(CG* graph, Quad point, int any) {
    float position[4];
    __builtin_memcpy(position, &point, 16);
    const CGE* node = graph->acge;
    const CGE* end = graph->acge + graph->ccge;
    while (node != end) {
        const float distance = (position[0] * node->xNormal + position[1] * node->yNormal) - node->gDist;
        const unsigned child = node->aicge[distance > 0.0f];
        if (child & CGE_LEAF) {
            const bool counts = (any & CG_ALL_LEAVES) || (child & CGE_LEAF_INSIDE);
            return counts ? &graph->acgf[child & CGE_LEAF_FACE] : nullptr;
        }
        node = graph->acge + (child & CGE_LEAF_FACE);
    }
    return nullptr;
}

// ConvertCmScreenToWorld (0x14F268, 160 bytes): a place on the screen (x and y from -1 to 1 of the view, z the depth) in the world. The camera's rows
// take it as (z, -x, y); past a depth of 0.0001 the two are across the view at that depth; the camera's ranges scale them, and the point goes
// through the matrix. The last lane is whatever the VU0 register held: 1 here.
Quad ConvertCmScreenToWorld(CM* camera, Quad screen) {
    float place[4];
    __builtin_memcpy(place, &screen, 16);
    const float depth = place[2];
    float across = -place[0], up = place[1];
    if (0.0001f < depth) {
        across = across * depth;
        up = up * depth;
    }
    across = across * camera->xScreenRange;
    up = up * camera->yScreenRange;
    float rows[4][4], world[4] = {0.0f, 0.0f, 0.0f, 1.0f};
    __builtin_memcpy(rows, &camera->mat, sizeof rows);
    for (int lane = 0; lane < 3; ++lane) world[lane] = ((rows[0][lane] * depth + rows[1][lane] * across) + rows[2][lane] * up) + rows[3][lane];
    Quad result;
    __builtin_memcpy(&result, world, 16);
    return result;
}

// VelBallistic (0x1D69F0, 160 bytes): the velocity that takes a thing from a position to a target in `time` seconds under a gravity along z: the
// way across divided by the time, and along the up axis (0x2A2DC0) (dz - time * 0.5 * time * gravity.z) / time.
Quad VelBallistic(Quad position, Quad target, Quad gravity, float time) {
    float from[4], to[4], pull[4], velocity[4];
    __builtin_memcpy(from, &position, 16);
    __builtin_memcpy(to, &target, 16);
    __builtin_memcpy(pull, &gravity, 16);
    const float inverse = 1.0f / time;
    for (int lane = 0; lane < 4; ++lane) velocity[lane] = (to[lane] - from[lane]) * inverse;
    velocity[2] = ((to[2] - from[2]) - time * 0.5f * time * pull[2]) / time;
    Quad result;
    __builtin_memcpy(&result, velocity, 16);
    return result;
}

// ExtendSoBounds (0x1F5480, 144 bytes): widens the box of an object's record by a sphere, and the record's own sphere (about its fixed centre) to
// reach the new sphere's centre. The corners keep their fourth lanes.
void ExtendSoBounds(SO* object, Quad centre, float radius) {
    float place[4], middle[4];
    __builtin_memcpy(place, &centre, 16);
    OXA* bounds = object->poxa;
    for (int lane = 0; lane < 3; ++lane) {
        if (place[lane] - radius < bounds->aMin[lane]) bounds->aMin[lane] = place[lane] - radius;
        if (place[lane] + radius > bounds->aMax[lane]) bounds->aMax[lane] = place[lane] + radius;
    }
    __builtin_memcpy(middle, &bounds->posCenter, 16);
    const float dx = place[0] - middle[0], dy = place[1] - middle[1], dz = place[2] - middle[2];
    const float distance = std::sqrt((dx * dx + dy * dy) + dz * dz);
    if (bounds->sRadius < distance) bounds->sRadius = distance;
}
}
