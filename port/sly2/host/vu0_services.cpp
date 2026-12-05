// SPDX-License-Identifier: AGPL-3.0-or-later
// Host versions of the game's VU0 functions. A function with a VU0 instruction stays assembly in the decompilation (and is no match in `src/`); this is
// the port's own reimplementation, written from what retail's bytes do (read from the executable of the disc, 2026-12-05), not a match.

#include <cmath>

#include "clq.h"
#include "sly2.h"
#include "sw.h"

extern "C" {
extern SW B_003DD490;
extern LM g_2bbb60;
float GLimitLm__FP2LMf(LM* lm, float g);
void ConvertHsvToRgb__FP6VECTORT0(VECTOR* hsv, VECTOR* rgb);

// GreyColor_1ed2d8 (0x1ED2D8, 208 bytes): when SW::field_0x3E38 is set (the load request's bit 0x20: the colour-less mode), a colour becomes grey.
// The brightness is the dot of the colour with (0.3, 0.6, 0.1) (vmul.xyz, then vadday.x and vmaddz.x add x + y + z into one lane), raised to the power
// 0.6 (PowF_245b58 with the exponent at 0x2C3698), limited by the game's LM at 0x2BBB60, and ConvertHsvToRgb turns hue 60 (0x2C3690), saturation 0
// (0x2C3694) and that value into the colour: the three channels all take the value. Its w is untouched. With the field clear it does nothing.
void GreyColor_1ed2d8(VECTOR* rgb) {
    if (B_003DD490.field_0x3E38 == 0) return;
    const float brightness = rgb->x * 0.3f + rgb->y * 0.6f + rgb->z * 0.1f;
    VECTOR hsv;
    hsv.x = 60.0f;
    hsv.y = 0.0f;
    hsv.z = GLimitLm__FP2LMf(&g_2bbb60, std::pow(brightness, 0.6f));
    ConvertHsvToRgb__FP6VECTORT0(&hsv, rgb);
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
