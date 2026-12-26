// SPDX-License-Identifier: AGPL-3.0-or-later
// LoadEmitmeshFromBrx (0x159240, a draft whose vector maths is VU0 code): reads the triangle mesh an emitter spawns its particles on.
//
// The stream holds the vertices (a count and that many vectors), the triangles (a count, then per triangle three vertex indices and a weight)
// and one vector. What the load makes of them: the sum of the weights, and a normal per vertex, which is the sum of the cross products of the edges
// of the triangles that share it, each normalised (a vertex whose sum is shorter than 0.0001 keeps a zero vector, which the draft's register holds
// for that branch and the draft does not show). The cross product is the edge to the second vertex by the edge to the third, in the order of the
// draft's loads. The mesh is a host record (pointers 8 bytes wide, the vector aligned); SetSuvSuvs allocates it at its size (sizeof EMITMESH).

#include "alloc.h"
#include "bis.h"
#include <math.h>

struct EMITMESHTRIANGLE {
    int index[3];
    float weight;
};

struct EMITMESH {
    int cvert;
    int ctri;
    float totalWeight;
    float *avert;      // cvert vectors of four floats
    float *anormal;    // the same count, zero-cleared, then the normals
    EMITMESHTRIANGLE *atri;
    alignas(16) float vector[4];
};

extern "C" {
unsigned ReadBufferedU16(void *);
float ReadBufferedFloat(void *);
void ReadBufferedVector3(void *, void *);
void *PvAllocSwImpl__Fi(ALLOCREQ *);
void *AllocateZeroedFrontMemory(ALLOCREQ *);
}

namespace {
void *Allocate(int bytes, bool cleared) {
    ALLOCREQ request;
    request.cb = bytes;
    request.cbAlign = 0x10;
    return cleared ? AllocateZeroedFrontMemory(&request) : PvAllocSwImpl__Fi(&request);
}
}  // namespace

void ReadSpawnMesh(EMITMESH *mesh, BufferedStream *stream) {
    mesh->cvert = static_cast<int>(ReadBufferedU16(stream));
    mesh->avert = static_cast<float *>(Allocate(mesh->cvert * 16, false));
    mesh->anormal = static_cast<float *>(Allocate(mesh->cvert * 16, true));
    for (int vertex = 0; vertex < mesh->cvert; ++vertex) ReadBufferedVector3(stream, mesh->avert + vertex * 4);

    mesh->ctri = static_cast<int>(ReadBufferedU16(stream));
    mesh->atri = static_cast<EMITMESHTRIANGLE *>(Allocate(mesh->ctri * static_cast<int>(sizeof(EMITMESHTRIANGLE)), false));
    mesh->totalWeight = 0.0f;
    for (int triangle = 0; triangle < mesh->ctri; ++triangle) {
        EMITMESHTRIANGLE *corner = &mesh->atri[triangle];
        for (int slot = 0; slot < 3; ++slot) corner->index[slot] = static_cast<int>(ReadBufferedU16(stream));
        corner->weight = ReadBufferedFloat(stream);
        mesh->totalWeight += corner->weight;

        const float *first = mesh->avert + corner->index[0] * 4;
        const float *second = mesh->avert + corner->index[1] * 4;
        const float *third = mesh->avert + corner->index[2] * 4;
        float edgeA[3], edgeB[3], cross[3];
        for (int axis = 0; axis < 3; ++axis) {
            edgeA[axis] = second[axis] - first[axis];
            edgeB[axis] = third[axis] - first[axis];
        }
        cross[0] = edgeA[1] * edgeB[2] - edgeA[2] * edgeB[1];
        cross[1] = edgeA[2] * edgeB[0] - edgeA[0] * edgeB[2];
        cross[2] = edgeA[0] * edgeB[1] - edgeA[1] * edgeB[0];
        for (int slot = 0; slot < 3; ++slot) {
            float *normal = mesh->anormal + corner->index[slot] * 4;
            for (int axis = 0; axis < 3; ++axis) normal[axis] += cross[axis];
        }
    }
    ReadBufferedVector3(stream, mesh->vector);

    for (int vertex = 0; vertex < mesh->cvert; ++vertex) {
        float *normal = mesh->anormal + vertex * 4;
        const float length = sqrtf(normal[0] * normal[0] + normal[1] * normal[1] + normal[2] * normal[2]);
        if (length < 0.0001f) {
            normal[0] = normal[1] = normal[2] = normal[3] = 0.0f;
        } else {
            const float scale = 1.0f / length;
            for (int axis = 0; axis < 4; ++axis) normal[axis] *= scale;
        }
    }
}
