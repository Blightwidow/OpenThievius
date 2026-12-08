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
#include "xfm.h"
#include "dl.h"

extern "C" {
SO *func_001F2798(SO *object);
void *PxfFromRef(int id, SO *parent, ALO *object);
void RecalcSwOxfFilterForObject(void *world, SO *object);
extern SW B_003DD490;

void *PxfFromAloRef(struct ALO *object, int id) {
    return PxfFromRef(id, object->psoParent, object);
}

void FUN_0012a860(ALO *object, int id) {
    PxfFromRef(id, object->psoParent, nullptr);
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

// func_001C9B08 (0x1C9B08): see so_services.h. Retail keeps a prototype's clone set, option count and option records in fields of its own after the
// transform's (0xE0, 0xEC, 0xF0); nothing on the host reads them, so the records are parsed and dropped.
struct SINK;
extern "C" {
int S32Read__18CBinaryInputStream(void *);
int S8Read__18CBinaryInputStream(void *);
int S16Read__18CBinaryInputStream(void *);
unsigned U32Read__18CBinaryInputStream(void *);
unsigned U16Read__18CBinaryInputStream(void *);
unsigned U8Read__18CBinaryInputStream(void *);
void CBinaryInputStream_ReadMatrix4(void *stream, void *matrix);
void CBinaryInputStream_Skip(void *stream, int count);
void CBinaryInputStream_Read_thunk(void *stream, int count, void *destination);
int func_001CB770(SW *world, int value);
int MakeCloneId(int iset, int iclone);
LO *PloNew(int cid, SO *parent, int oid, int isplice);
void InvalidateXfmMatWorld(XFM *transform);
void SetLoGrfzon(LO *object, int zones);
void *PframeFromSpliceBlock(SW *world, int iblock, LO *object);
void CFramePtr_Assign(CFrame **slot, CFrame *frame);
void CFrame_AddParent(CFrame *frame, CFrame *parent);
int FIsBasicDerivedFrom(BASIC *object, int cid);
void LoadOptionsFromBrx__FPvP18CBinaryInputStream(void *object, void *stream);
void InitStackImpl__Fv();
void FreeStackImpl__Fv();
void func_0022D670(void *transform);
void func_0022D698();
void LoadSwObjectsFromBrx(LO *parent, void *stream, CPloSink *sink);
int CploFindSwObjects(SW *world, int flags, int oid, LO *context, SCOPE *scope, int capacity, LO **found);
}
void InstantiateClone(SW *world, int iset, LO *parent, void *transform, int oid, void *matrix, SINK *sink);

namespace {
constexpr unsigned long kGrfoNoZone = 0x8000UL << 43;
void SetZoneUnlessFixed(LO *object, unsigned zones) {
    if ((object->grfo & kGrfoNoZone) == 0) SetLoGrfzon(object, static_cast<int>(zones));
}
}  // namespace

extern "C" void func_001C9B08(SW *world, LO *parent, int cid, int oid, int isplice, void *stream, CPloSink *sink) {
    (void)isplice;
    alignas(16) MATRIX4 matrix;
    const int setId = S32Read__18CBinaryInputStream(stream);
    const int kind = S8Read__18CBinaryInputStream(stream);
    void *transform = PxfFromRef(S16Read__18CBinaryInputStream(stream), static_cast<SO *>(parent), nullptr);
    CBinaryInputStream_ReadMatrix4(stream, &matrix);
    const unsigned zones = U32Read__18CBinaryInputStream(stream);
    const int iset = func_001CB770(world, setId);
    CLONESET *set = &world->acloneset[iset];
    int cloneId = MakeCloneId(iset, set->icloneFree);

    if (kind == 1 || (kind == -1 && set->field_0x60 != 0)) {
        LO *object = PloNew(cid, static_cast<SO *>(parent), oid, -1);
        XFM *placed = static_cast<XFM *>(object);
        placed->pxf = static_cast<XF *>(transform);
        __builtin_memcpy(&placed->matLocal, &matrix, sizeof(matrix));
        InvalidateXfmMatWorld(placed);
        SetLoGrfzon(object, static_cast<int>(zones));
        if (set->cpalo > 0) object->radius = set->apalo[set->cpalo * set->cclone - 1]->radius;
        const int optionCount = static_cast<int>(U8Read__18CBinaryInputStream(stream));
        for (int option = 0; option < optionCount; ++option) {
            const int optionKind = S32Read__18CBinaryInputStream(stream);
            const int optionCid = S16Read__18CBinaryInputStream(stream);
            const int blockIndex = S16Read__18CBinaryInputStream(stream);
            CFrame *frame = nullptr;
            if (blockIndex != -1) frame = static_cast<CFrame *>(PframeFromSpliceBlock(world, blockIndex, nullptr));
            const int byteCount = static_cast<int>(U16Read__18CBinaryInputStream(stream));
            if (optionKind == 5) {
                CFramePtr_Assign(&object->pframe, frame);
                if (!FIsBasicDerivedFrom(object, optionCid)) CBinaryInputStream_Skip(stream, byteCount);
                else LoadOptionsFromBrx__FPvP18CBinaryInputStream(object, stream);
            } else {
                char *blob = new char[byteCount > 0 ? byteCount : 1];
                CBinaryInputStream_Read_thunk(stream, byteCount, blob);
                delete[] blob;
            }
        }
        const int skipBytes = S32Read__18CBinaryInputStream(stream);
        S16Read__18CBinaryInputStream(stream);
        CBinaryInputStream_Skip(stream, skipBytes - 2);
        if (sink != nullptr) sink->Append(1, &object);
        return;
    }

    if (sink == nullptr) InitStackImpl__Fv();
    PLOARRAY cloned;
    PLOARRAY loaded;
    InstantiateClone(world, iset, parent, transform, oid, &matrix, reinterpret_cast<SINK *>(static_cast<CPloSink *>(&cloned)));
    for (int index = 0; index < cloned.cplo; ++index) SetZoneUnlessFixed(cloned.aplo[index], zones);
    SCOPE *clonePath = static_cast<SCOPE *>(PcnodeFindOrAddClonePath(world->pscopeDefault, 1, &cloneId));
    const int patchCount = static_cast<int>(U8Read__18CBinaryInputStream(stream));
    for (int patch = 0; patch < patchCount; ++patch) {
        LO *target = nullptr;
        const int targetOid = S32Read__18CBinaryInputStream(stream);
        const int targetCid = S16Read__18CBinaryInputStream(stream);
        if (static_cast<unsigned>(targetOid - 5) < 2) {
            if (cloned.cplo > 0) target = cloned.aplo[0];
        } else {
            CploFindSwObjects(world, 0xA05, targetOid, nullptr, clonePath, 1, &target);
        }
        if (target != nullptr && !FIsBasicDerivedFrom(target, targetCid)) target = nullptr;
        const int blockIndex = S16Read__18CBinaryInputStream(stream);
        if (target != nullptr && blockIndex != -1) {
            CFrame *frame = static_cast<CFrame *>(PframeFromSpliceBlock(world, blockIndex, target));
            if (target->pframe != nullptr) CFrame_AddParent(frame, target->pframe);
            CFramePtr_Assign(&target->pframe, frame);
        }
        const int byteCount = static_cast<int>(U16Read__18CBinaryInputStream(stream));
        if (target != nullptr) LoadOptionsFromBrx__FPvP18CBinaryInputStream(target, stream);
        else CBinaryInputStream_Skip(stream, byteCount);
    }
    S32Read__18CBinaryInputStream(stream);
    func_0022D670(transform);
    LoadSwObjectsFromBrx(parent, stream, &loaded);
    func_0022D698();
    for (int index = 0; index < loaded.cplo; ++index) {
        LO *object = loaded.aplo[index];
        object->SetCloneId(cloneId, 1);
        object->Slot37(&matrix);
        SetZoneUnlessFixed(object, zones);
    }
    if (sink == nullptr) {
        FreeStackImpl__Fv();
    } else {
        sink->Append(cloned.cplo, cloned.aplo);
        sink->Append(loaded.cplo, loaded.aplo);
    }
}
