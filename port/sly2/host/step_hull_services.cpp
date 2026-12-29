// SPDX-License-Identifier: AGPL-3.0-or-later
#include "alloc.h"
#include "geom.h"
#include "ps2inline.h"
#include "sly2.h"
#include "step.h"
#include "vu0inline.h"

// CloneStepHullGeom (0x203A98, a draft that reads the step and its geoms through retail's 32-bit offsets, kept by the staging as ...RetailLayout): a
// step with a hull key clones that part's mesh into the next record of its geoms (CloneCloth, two extra vertices, a third when the part's fixed count
// equals its vertex count), notes the lowest vertex height, points ppos and pposBumper at the two added vertices and enters the geoms in the world's
// lists. Over the host's layouts: the two meshes of a record are the blocks at 0x78 (the part's own) and 0x90 (its copy in the world).
namespace {
struct HullMesh {
    int vertexCount;
    QW *vertices;
    int planeCount;
    void *planes;
    int edgeCount;
    void *edges;
};
}  // namespace
struct CLOTH : GEOM {};
extern QW g_2a2dc0;
extern QW g_2a2dd0;
extern "C" void CloneCloth(CLOTH *source, XF *transform, int added, CLOTH *destination);
extern "C" {
void RemoveSoGeomsFromOxa(SO *);
void AddSoGeomsToOxa(SO *);
int FIsBasicDerivedFrom(void *, int);
void EnsureSogeomLvo(GEOM *);
void TransformGeom(void *matrix, void *source, void *destination);

void CloneStepHullGeom(STEP *step, GEOM *source) {
    if (static_cast<int>(step->grfo >> 60) & 1) RemoveSoGeomsFromOxa(step);
    const int index = step->cgeom;
    step->cgeom = index + 1;
    step->pgeomHull = &step->ageom[index];
    GEOM *hull = step->pgeomHull;
    int extra = 0;
    if (!FIsBasicDerivedFrom(step, 0x34)) extra = source->cfixed == reinterpret_cast<HullMesh *>(source->field_0x78)->vertexCount;
    CloneCloth(static_cast<CLOTH *>(source), step->pxfRoot, extra == 0 ? 2 : 3, static_cast<CLOTH *>(hull));
    EnsureSogeomLvo(hull);
    HullMesh *own = reinterpret_cast<HullMesh *>(hull->field_0x78);
    HullMesh *copy = reinterpret_cast<HullMesh *>(hull->field_0x90);
    float lowest = 3.4028235e38f;
    for (int vertex = 0; vertex < own->vertexCount; ++vertex) {
        float height;
        __builtin_memcpy(&height, reinterpret_cast<char *>(&own->vertices[vertex]) + 8, sizeof height);
        lowest = lowest < height ? lowest : height;
    }
    step->zHullLowest = lowest;
    const int count = own->vertexCount;
    own->vertexCount = count + 2;
    own->vertices[count] = step->posLocal;
    union {
        QW quad;
        float lanes[4];
    } scale;
    scale.quad = VectorFromWord(*reinterpret_cast<const u32 *>(&step->field_0x214));
    own->vertices[count + 1] = ScaleAddX(step->posLocal, g_2a2dc0, scale.quad);
    if (extra) own->vertices[count + 2] = g_2a2dd0;
    TransformGeom(&hull->pxf->matWorld, own, copy);
    step->ppos = &copy->vertices[count];
    step->pposBumper = &copy->vertices[count + 1];
    if (static_cast<int>(step->grfo >> 60) & 1) AddSoGeomsToOxa(step);
}

// EnsureSogeomLvo (0x1F6C08, a draft, VU0): builds, for a collision shape, the per-triangle vertex lists that its edge records need and orients each
// triangle by its plane. The host keeps the shape's lvo pointer in no field yet (the word it had is the low half of the flags); nothing on the host
// reads the lists until the shape is tested for a hit, so it is left unbuilt.
void EnsureSogeomLvo(GEOM *) {}
}
