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

// ConvertXfMat (0x22FD38, 520 bytes): a 3x4 matrix (three rows) returned by value (retail: the hidden pointer in a0; the caller's int is `from`, the
// next two the XF of that matrix and of the parent, the last the matrix to convert). With a source XF (from) and a parent XF, the source's world matrix
// (rows at +0x40) is taken into the parent's frame (times the inverse of the parent's world rotation) and `matrix` by that, row by row; with only one XF,
// that XF's rotation (the source's, or the parent's inverse) is applied; with none `matrix` is returned as it is. The fourth lanes follow the VU0 code's
// leftovers (see `Transform`).
extern "C" Rows3 ConvertXfMat(int, const char* from, const char* parent, const Rows3* matrix) {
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
    return result;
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
