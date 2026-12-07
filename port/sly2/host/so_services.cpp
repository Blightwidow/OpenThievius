// SPDX-License-Identifier: AGPL-3.0-or-later
// Host version of EnsureSoOxa (0x1F28F0): the decompilation's C source calls the object's slot 53 (PoxaAlloc) by retail's vtable layout (a table
// pointer at 0xC, an entry of delta, index and function), which a host's objects do not have; this one calls the virtual.

#include "so_services.h"
#include "alo.h"
#include "so.h"
#include "sw.h"
#include "lo.h"
#include "ploarray.h"
#include "cm.h"
#include "cloneset.h"
#include "dl.h"

extern "C" {
SO *func_001F2798(SO *object);
void *PxfFromRef(int id, SO *parent, ALO *object);
void RecalcSwOxfFilterForObject(void *world, SO *object);
extern SW B_003DD490;

void *PxfFromAloRef(struct ALO *object, int id) {
    return PxfFromRef(id, object->psoParent, object);
}

void EnsureSoOxa(struct SO *object) {
    if (object->poxa != nullptr) return;
    SO *root = func_001F2798(object);
    if (root->poxa == nullptr) {
        root->poxa = root->PoxaAlloc();
        RecalcSwOxfFilterForObject(&B_003DD490, root);
    }
    object->poxa = root->poxa;
}
}

// The sink for the objects of a clone (LoadSwObjectsFromBrx's CCloneSink, retail slot 1 0x13FA30). The decompiled source reads it through a
// retail-layout view (words at 4 and 8, where a host object has its table pointer); this one is the class itself, with the same two fields.
extern "C" {
void func_001A58D0(LO *object, int first, int second);
void func_0013F990(LO *object, int layer);
}

class CCloneSink : public CPloSink {
public:
    int grf;
    int cloneid;
    CCloneSink() { grf = -1; cloneid = -1; }
    virtual void Append(int count, LO **objects);
};

void CCloneSink::Append(int count, LO **objects) {
    for (int index = 0; index < count; ++index) {
        LO *object = objects[index];
        func_001A58D0(object, 0, 0);
        func_0013F990(object, grf);
        if (cloneid != -1) object->SetCloneId(cloneid, 1);
    }
}

// func_00148300 (0x148300): whether a root object (one with no parent) is in the world's active set. Its type (bits 52 to 55 of grfo) says: 0 inside
// the radius of the camera's focus, 1 always, 2 never, 3 inside the radius of the focus object's position, and the others leave it unset (here: not
// active). An object counts for the focus test only when its zone byte shares a bit with the camera's zone mask. When the answer differs from whether
// the object's root entry is in the world's active list, the entry is added and slot 23 runs, or slot 22 runs and the entry is removed. Retail does the
// distance on VU0 and reads the object through its layout; this reads the shared LO, CM and SW.
extern "C" {
void *PpoSwFocusBase(SW *world);
QW PosLoWorld(LO *object);
int FFindDlEntry(DL *list, void *entry);
void AppendDlEntry(DL *list, void *entry);
void RemoveDlEntry(DL *list, void *entry);
extern CM B_002DDF40;

static void LanesOf(QW quad, float lanes[4]) { __builtin_memcpy(lanes, &quad, sizeof(lanes[0]) * 4); }

static bool WithinRadius(LO *object, const float center[4]) {
    float here[4];
    LanesOf(PosLoWorld(object), here);
    float squared = 0.0f;
    for (int axis = 0; axis < 3; ++axis) {
        const float delta = here[axis] - center[axis];
        squared += delta * delta;
    }
    return squared < object->radius * object->radius;
}

void func_00148300(SW *world, LO *object) {
    if (world->pploPostLoadBegin != nullptr) return; // retail reads the word at 0x3E0E70: objects still queued for PostLoad
    float cameraPosition[4];
    LanesOf(*reinterpret_cast<QW *>(&B_002DDF40.mat.row[3]), cameraPosition);
    float focusPosition[4];
    LO *focusBase = static_cast<LO *>(PpoSwFocusBase(world));
    if (focusBase != nullptr) LanesOf(PosLoWorld(focusBase), focusPosition);
    else __builtin_memcpy(focusPosition, cameraPosition, sizeof(focusPosition));

    const bool zoneShared = (B_002DDF40.field_0x14 & object->grfoBytes.grfzon) != 0;
    bool active = false;
    switch ((object->grfo << 8) >> 60) {
    case 0: active = zoneShared && WithinRadius(object, cameraPosition); break;
    case 1: active = true; break;
    case 3: active = zoneShared && WithinRadius(object, focusPosition); break;
    default: break;
    }
    void *entry = object->prootEntry;
    if (static_cast<int>(active) != FFindDlEntry(&world->dlRootNext, entry)) {
        if (active) {
            AppendDlEntry(&world->dlRootNext, entry);
            object->Slot23();
        } else {
            object->RemoveAloHierarchy();
            RemoveDlEntry(&world->dlRootNext, entry);
        }
    }
}
}

// LO_SetCloneId (0x1CA118): the decompiled draft walks the clone path and the clone-set table through retail's offsets and calls the children's
// slot by retail's vtable layout. This is the same walk on the shared SCOPE, SW and LO.
extern "C" {
int IsetFromCloneId(int cloneId);
void *PcnodeFindOrAddClonePath(void *pcnode, int count, int *cloneIds);

void LO_SetCloneId(LO *object, int cloneId, int flag) {
    enum { kMaxDepth = 16 };
    int path[kMaxDepth];
    int first = kMaxDepth;
    SCOPE *node = object->pscope;
    while (node != nullptr && node->field_0x0 != -1) {
        path[--first] = node->field_0x0;
        node = node->pscopeParent;
    }
    path[--first] = cloneId;
    SCOPE *newPath = static_cast<SCOPE *>(PcnodeFindOrAddClonePath(B_003DD490.pscopeDefault, kMaxDepth - first, &path[first]));
    for (node = object->pscope; node != nullptr && node->field_0x0 != -1 && node->plo == object; node = node->pscopeParent) node->plo = nullptr;
    // claim the nodes of sets with one object per clone, as far as nothing else owns them
    for (node = newPath; node != nullptr && node->field_0x0 != -1; node = node->pscopeParent) {
        if (B_003DD490.acloneset[IsetFromCloneId(node->field_0x0)].cpalo != 1) break;
        if (node->plo != nullptr) break;
        node->plo = object;
    }
    object->pscope = newPath;
    if (flag != 0) {
        LO **children = nullptr;
        const int count = object->CReturnZero(&children);
        for (int index = 0; index < count; ++index) children[index]->SetCloneId(cloneId, 1);
    }
}
}
