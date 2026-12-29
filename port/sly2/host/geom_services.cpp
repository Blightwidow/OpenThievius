// SPDX-License-Identifier: AGPL-3.0-or-later
// Host version of CloneGeom (0x166270, 440 bytes): copies a collision mesh (vertices, planes; the edges are shared) and, when it is given a
// matrix, moves the copy by it and rebuilds each plane from its rotated normal and its first vertex. The draft in nonmatching/ (sensor-geom) takes the
// mesh as retail's six 32-bit words (an edge count and the edge array's address among them), so the port carries a version over the host's layout
// of the mesh as InitGeom_file.cpp reads it (staging gives the structs pointer-wide fields): vertex count, vertices, plane count, planes, edge count,
// edges. A plane is its normal and distance (one quadword), the first and last edge, a word and the first vertex's index.

#include "geom_services.h"
#include "alloc.h"
#include "ps2inline.h"
#include "sly2.h"
#include "vu0inline.h"

namespace {

struct alignas(16) GeomPlane {  // geom.h's GEOMSURF, whose normal is a quadword: the record is padded to one
    float normal[3];
    int distance;
    void *edgeFirst;
    void *edgeList;
    int field_0x18;
    int vertexIndex;
};

struct GeomMesh {
    int vertexCount;
    QW *vertices;
    int planeCount;
    GeomPlane *planes;
    int edgeCount;
    void *edges;
};

}  // namespace

extern "C" {
void *PvAllocSwCopyImpl__FiPv(ALLOCREQ *, void *);
float *InvertMatrix3(float *inverse, const float *matrix);

// InitPlaneFromNormalPos (0x119390, VU0): stores the normal's quadword at the plane (its fourth lane is overwritten) and, in the word at 0xC, the dot
// product of the normal and the position (x, y, z lanes).
void InitPlaneFromNormalPos(GeomPlane *plane, QW normal, QW position) {
    float normalLanes[4];
    float positionLanes[4];
    __builtin_memcpy(normalLanes, &normal, sizeof normalLanes);
    __builtin_memcpy(positionLanes, &position, sizeof positionLanes);
    const float dot = normalLanes[0] * positionLanes[0] + normalLanes[1] * positionLanes[1] + normalLanes[2] * positionLanes[2];
    plane->normal[0] = normalLanes[0];
    plane->normal[1] = normalLanes[1];
    plane->normal[2] = normalLanes[2];
    __builtin_memcpy(&plane->distance, &dot, sizeof dot);
}

// TransformPoints (0x166428, VU0): every point is moved by the matrix, as TransformPoint does it.
void TransformPoints(void *matrixPointer, int count, void *sourcePointer, void *destinationPointer) {
    const MATRIX4 *matrix = static_cast<const MATRIX4 *>(matrixPointer);
    const QW *source = static_cast<const QW *>(sourcePointer);
    QW *destination = static_cast<QW *>(destinationPointer);
    for (int index = 0; index < count; ++index)
        destination[index] = TransformPoint(source[index], matrix->row[0], matrix->row[1], matrix->row[2], matrix->row[3]);
}

// TransformGeom (0x1664A0, VU0): unless the two meshes share their vertices, the vertices move by the matrix, and each plane of the copy takes the
// source plane's normal times the transpose of the inverse of the matrix's rotation part (the plane's distance is then the dot product of that normal
// and the plane's own first vertex, now moved). It writes a plane's first quadword only.
void TransformGeom(void *matrixPointer, void *sourcePointer, void *destinationPointer) {
    const MATRIX4 *matrix = static_cast<const MATRIX4 *>(matrixPointer);
    const GeomMesh *source = static_cast<const GeomMesh *>(sourcePointer);
    GeomMesh *destination = static_cast<GeomMesh *>(destinationPointer);
    if (source->vertices == destination->vertices) return;
    TransformPoints(matrixPointer, source->vertexCount, source->vertices, destination->vertices);
    alignas(16) float inverse[12];
    InvertMatrix3(inverse, &matrix->mat[0][0]);
    for (int index = 0; index < source->planeCount; ++index) {
        const GeomPlane *from = &source->planes[index];
        GeomPlane *to = &destination->planes[index];
        float normal[3];
        for (int lane = 0; lane < 3; ++lane)
            normal[lane] = from->normal[0] * inverse[lane * 4 + 0] + from->normal[1] * inverse[lane * 4 + 1] + from->normal[2] * inverse[lane * 4 + 2];
        float vertex[4];
        __builtin_memcpy(vertex, &destination->vertices[from->vertexIndex], sizeof vertex);
        const float distance = normal[0] * vertex[0] + normal[1] * vertex[1] + normal[2] * vertex[2];
        to->normal[0] = normal[0];
        to->normal[1] = normal[1];
        to->normal[2] = normal[2];
        __builtin_memcpy(&to->distance, &distance, sizeof distance);
    }
}

void CloneGeom(GeomMesh *source, MATRIX4 *matrix, GeomMesh *clone) {
    ALLOCREQ request;
    request.cbAlign = 0x10;
    clone->vertexCount = source->vertexCount;
    request.cb = source->vertexCount * 0x10;
    clone->vertices = static_cast<QW *>(PvAllocSwCopyImpl__FiPv(&request, source->vertices));
    clone->planeCount = source->planeCount;
    request.cb = source->planeCount * static_cast<int>(sizeof(GeomPlane));
    request.cbAlign = 0x10;
    clone->planes = static_cast<GeomPlane *>(PvAllocSwCopyImpl__FiPv(&request, source->planes));
    clone->edgeCount = source->edgeCount;
    clone->edges = source->edges;
    if (matrix != nullptr) {
        MATRIX4 local = *matrix;
        for (int index = 0; index < clone->vertexCount; ++index) {
            QW *vertex = &clone->vertices[index];
            *vertex = TransformPoint(*vertex, local.row[0], local.row[1], local.row[2], local.row[3]);
        }
        for (int index = 0; index < clone->planeCount; ++index) {
            GeomPlane *plane = &clone->planes[index];
            QW normal;
            __builtin_memcpy(&normal, plane, sizeof normal);
            QW rotated = TransformVector(normal, local.row[0], local.row[1], local.row[2]);
            QW unit = ScaleByReciprocalX(rotated, SqrtX(SquaredLength(rotated)));
            InitPlaneFromNormalPos(plane, GeneralFromVector(unit), clone->vertices[plane->vertexIndex]);
        }
    }
}
}
