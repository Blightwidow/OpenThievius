/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host version of include/vu0class.h of sly2-decomp: the one helper it adds to vu0inline.h, PlaneDistance, which there builds
   VU_VECTOR temporaries around inline assembly. Written from what that header says it computes: first.xyz . second.xyz -
   first.w in lane x (the signed distance of a point to a plane whose normal is in xyz and offset in w), formed as the
   accumulator chain does: (p.x*q.x + p.y*q.y) + 1.0 * (p.z*q.z), minus 1.0 * p.w. Lanes y and z hold the products of y and z,
   lane w is not written. C++ only, like the original. */
#ifndef SLY2_VU0CLASS_H
#define SLY2_VU0CLASS_H
#include "vu.h"
#include "vu0inline.h"

static inline QW PlaneDistance(QW plane, QW point)
{
    u32 p[4], q[4], out[4] = SLY2_HOST_ZERO_LANES;
    Sly2HostUnpack(plane, p);
    Sly2HostUnpack(point, q);
    out[1] = sly2_host_fmul(p[1], q[1]);
    out[2] = sly2_host_fmul(p[2], q[2]);
    u32 accumulator = sly2_host_fadd(sly2_host_fmul(p[0], q[0]), out[1]);
    accumulator = sly2_host_fadd(accumulator, sly2_host_fmul(SLY2_HOST_ONE, out[2]));
    out[0] = sly2_host_fsub(accumulator, sly2_host_fmul(SLY2_HOST_ONE, p[3]));
    return Sly2HostPack(out);
}

#endif
