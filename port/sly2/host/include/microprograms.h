/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host forms of the decompilation's helpers for the VU0 microprograms (include/microprograms.h there), which start one with vcallms. What each
   program computes was read from its microcode in retail's executable (the VU0 program is 84 instructions at file offset 0x159E80; the addresses below are
   the entry points, in bytes). A program's registers are the members of its state: the helpers load them, the start computes, and the wait or
   finish hands the results over. The sums keep the VU0's order, ((a + b) + c) + d. C++ only. */
#ifndef SLY2_MICROPROGRAMS_H
#define SLY2_MICROPROGRAMS_H
#include "sly2.h"
#include "ps2inline.h"
#include "vu0inline.h"

union MICROVECTOR {
    QW q;
    float lane[4];
};

/* row x the matrix of four rows; `scaleW` stands for the row's last lane */
static inline MICROVECTOR MicroTransform(const MICROVECTOR rows[4], const MICROVECTOR &row, float scaleW)
{
    MICROVECTOR result;
    for (int lane = 0; lane < 4; lane++) {
        float sum = rows[0].lane[lane] * row.lane[0];
        sum = sum + rows[1].lane[lane] * row.lane[1];
        sum = sum + rows[2].lane[lane] * row.lane[2];
        result.lane[lane] = sum + rows[3].lane[lane] * scaleW;
    }
    return result;
}

/* 0x60: each row of the second matrix through the first */
struct MICROPRODUCT {
    MICROVECTOR first[4], second[4];
};
static MICROPRODUCT g_microproduct __attribute__((unused));
static inline void LoadProductFirst(QW x, QW y, QW z, QW pos)
{
    g_microproduct.first[0].q = x;
    g_microproduct.first[1].q = y;
    g_microproduct.first[2].q = z;
    g_microproduct.first[3].q = pos;
}
static inline void LoadProductSecond(QW x, QW y, QW z, QW pos)
{
    g_microproduct.second[0].q = x;
    g_microproduct.second[1].q = y;
    g_microproduct.second[2].q = z;
    g_microproduct.second[3].q = pos;
}
static inline void StartProduct(void)
{
    for (int row = 0; row < 4; row++)
        g_microproduct.second[row] = MicroTransform(g_microproduct.first, g_microproduct.second[row], g_microproduct.second[row].lane[3]);
}
static inline void FinishProduct(QW *x, QW *y, QW *z, QW *pos)
{
    *x = g_microproduct.second[0].q;
    *y = g_microproduct.second[1].q;
    *z = g_microproduct.second[2].q;
    *pos = g_microproduct.second[3].q;
}

/* 0x120 and 0xF0: a point (w = 1) through a matrix; two registers, so that one point loads while the other runs */
struct MICROPOINTS {
    MICROVECTOR matrix[4], even, odd;
};
static MICROPOINTS g_micropoints __attribute__((unused));
static inline void LoadPointMatrix(const MATRIX4 &matrix)
{
    for (int row = 0; row < 4; row++)
        g_micropoints.matrix[row].q = matrix.row[row];
}
static inline void LoadPointEven(const QW &point) { g_micropoints.even.q = point; }
static inline void LoadPointOdd(const QW &point) { g_micropoints.odd.q = point; }
static inline void StartPointEven(void) { g_micropoints.even = MicroTransform(g_micropoints.matrix, g_micropoints.even, 1.0f); }
static inline void StartPointOdd(void) { g_micropoints.odd = MicroTransform(g_micropoints.matrix, g_micropoints.odd, 1.0f); }
static inline QW FinishPointEven(void) { return g_micropoints.even.q; }
static inline QW FinishPointOdd(void) { return g_micropoints.odd.q; }

/* 0x150: a normal through the rows of a 3x3 matrix, made a unit vector; its w is the dot product with a point of the plane */
struct MICROPLANE {
    MICROVECTOR matrix[3], normal, point;
};
static MICROPLANE g_microplane __attribute__((unused));
static inline void LoadPlaneMatrix(QW x, QW y, QW z)
{
    g_microplane.matrix[0].q = x;
    g_microplane.matrix[1].q = y;
    g_microplane.matrix[2].q = z;
}
static inline void LoadPlaneNormal(QW normal) { g_microplane.normal.q = normal; }
static inline void LoadPlanePoint(QW point) { g_microplane.point.q = point; }
static inline void StartPlane(void)
{
    MICROVECTOR turned;
    for (int lane = 0; lane < 3; lane++) {
        float sum = g_microplane.matrix[0].lane[lane] * g_microplane.normal.lane[0];
        sum = sum + g_microplane.matrix[1].lane[lane] * g_microplane.normal.lane[1];
        turned.lane[lane] = sum + g_microplane.matrix[2].lane[lane] * g_microplane.normal.lane[2];
    }
    const float *point = g_microplane.point.lane;
    turned.lane[3] = (turned.lane[0] * point[0] + turned.lane[1] * point[1]) + turned.lane[2] * point[2];
    float squared = (turned.lane[0] * turned.lane[0] + turned.lane[1] * turned.lane[1]) + turned.lane[2] * turned.lane[2];
    float inverse = squared > 0.0f ? 1.0f / __builtin_sqrtf(squared) : 3.4028234663852886e38f; /* the VU0 divides by zero to its largest number */
    for (int lane = 0; lane < 4; lane++)
        g_microplane.normal.lane[lane] = turned.lane[lane] * inverse;
}
static inline QW FinishPlane(void) { return g_microplane.normal.q; }

/* 0x10: a blip particle: its velocity through a matrix (as a point), its position moved by that for the time step, the bounds widened by it */
struct MICROBLIP {
    MICROVECTOR matrix[4], step, maximum, minimum, velocity, position;
};
static MICROBLIP g_microblip __attribute__((unused));
static inline void LoadBlipFrame(const MATRIX4 &matrix, QW step, QW maximum, QW minimum)
{
    for (int row = 0; row < 4; row++)
        g_microblip.matrix[row].q = matrix.row[row];
    g_microblip.step.q = step;
    g_microblip.maximum.q = maximum;
    g_microblip.minimum.q = minimum;
}
static inline void StartBlip(QW velocity, QW position)
{
    MICROVECTOR inVelocity, inPosition;
    inVelocity.q = velocity;
    inPosition.q = position;
    g_microblip.velocity = MicroTransform(g_microblip.matrix, inVelocity, 1.0f);
    g_microblip.velocity.lane[3] = inVelocity.lane[3];
    g_microblip.position = inPosition;
    for (int lane = 0; lane < 3; lane++) {
        float moved = g_microblip.velocity.lane[lane] * g_microblip.step.lane[0] + inPosition.lane[lane];
        g_microblip.position.lane[lane] = moved;
        if (moved < g_microblip.minimum.lane[lane])
            g_microblip.minimum.lane[lane] = moved;
        if (moved > g_microblip.maximum.lane[lane])
            g_microblip.maximum.lane[lane] = moved;
    }
}
static inline void WaitBlip(void) {}
static inline void StoreBlip(QW *velocity, QW *position)
{
    *velocity = g_microblip.velocity.q;
    *position = g_microblip.position.q;
}
static inline void StoreBlipBounds(QW *maximum, QW *minimum)
{
    *minimum = g_microblip.minimum.q;
    *maximum = g_microblip.maximum.q;
}

/* 0x1C0: a sphere against the view. It is outside when it lies wholly in front of one of the four planes (their normals point out of the view,
   one plane to a lane) or its centre is farther than the draw distance; else how visible it is rises to 1 over the last 400 units */
struct MICROCULL {
    MICROVECTOR fromCamera;
    float visible;
};
static MICROCULL g_microcull __attribute__((unused));
static inline void MicroCull(float scale, float radius, QW centre, float mrd, const QW &normalX, const QW &normalY, const QW &normalZ, const QW &camera)
{
    MICROVECTOR inCentre, inCamera, planeX, planeY, planeZ;
    inCentre.q = centre;
    inCamera.q = camera;
    planeX.q = normalX;
    planeY.q = normalY;
    planeZ.q = normalZ;
    float *from = g_microcull.fromCamera.lane;
    for (int lane = 0; lane < 4; lane++)
        from[lane] = inCentre.lane[lane] - inCamera.lane[lane];
    g_microcull.visible = 0.0f;
    for (int plane = 0; plane < 4; plane++) {
        float distance = (planeX.lane[plane] * from[0] + planeY.lane[plane] * from[1]) + planeZ.lane[plane] * from[2];
        if (!(distance - radius < 0.0f))
            return;
    }
    float farthest = scale * mrd, fading = farthest - 400.0f * scale;
    float squared = (from[0] * from[0] + from[1] * from[1]) + from[2] * from[2];
    float left = farthest * farthest - squared, range = farthest * farthest - fading * fading;
    if (left < 0.0f)
        return;
    float visible = range == 0.0f ? 1.0f : left / range;
    g_microcull.visible = visible < 1.0f ? visible : 1.0f;
}
static inline void StartCull(QW scale, QW radius, QW centre, QW mrd, const QW &normalX, const QW &normalY, const QW &normalZ, const QW &camera)
{
    MicroCull(LaneX(scale), LaneX(radius), centre, LaneX(mrd), normalX, normalY, normalZ, camera);
}
static inline void StartCullOrdered(const float &scale, const float &radius, QW centre, const float &mrd, const QW &normalX, const QW &normalY,
                                    const QW &normalZ, const QW &camera)
{
    MicroCull(scale, radius, centre, mrd, normalX, normalY, normalZ, camera);
}
static inline void WaitCull(void) {}
static inline QW CullFromCamera(void) { return g_microcull.fromCamera.q; }
static inline float CullVisible(void) { return g_microcull.visible; }
#endif
