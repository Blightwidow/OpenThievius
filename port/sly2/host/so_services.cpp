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
#include "clonepool.h"
#include "xfm.h"
#include "alloc.h"
#include "geom.h"
#include "phys.h"
#include "link.h"
#include "po.h"
#include "act.h"
#include "oxa.h"
#include "dl.h"
#include "sma.h"
#include "crv.h"
#include "xf.h"
#include "gadgetobj.h"
#include "bomb.h"
#include "trap.h"
#include <stddef.h>
#include <stdio.h>

extern "C" {
SO *PsoFindMergeRoot(SO *object);
void *PxfFromRef(int id, SO *parent, ALO *object);
void RecalcSwOxfFilterForObject(void *world, SO *object);
extern SW g_sw;

void *PxfFromAloRef(struct ALO *object, int id) {
    return PxfFromRef(id, object->psoParent, object);
}

void FUN_0012a860(ALO *object, int id) {
    PxfFromRef(id, object->psoParent, nullptr);
}

void EnsureSoOxa(struct SO *object) {
    if (object->poxa != nullptr) return;
    SO *root = PsoFindMergeRoot(object);
    if (root->poxa == nullptr) {
        root->poxa = root->PoxaAlloc();
        RecalcSwOxfFilterForObject(&g_sw, root);
    }
    object->poxa = root->poxa;
}
}

// The sink for the objects of a clone (LoadSwObjectsFromBrx's CCloneSink, retail slot 1 0x13FA30). The decompiled source reads it through a
// retail-layout view (words at 4 and 8, where a host object has its table pointer); this one is the class itself, with the same two fields.
extern "C" {
void AttachLo(LO *object, int first, int second);
void SetLoLayer(LO *object, int layer);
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
        AttachLo(object, 0, 0);
        SetLoLayer(object, grf);
        if (cloneid != -1) object->SetCloneId(cloneid, 1);
    }
}

// UpdateSwLoActive (0x148300): whether a root object (one with no parent) is in the world's active set. Its type (bits 52 to 55 of grfo) says: 0 inside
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
extern CM g_cm;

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

void UpdateSwLoActive(SW *world, LO *object) {
    if (world->pploPostLoadBegin != nullptr) return; // retail reads the word at 0x3E0E70: objects still queued for PostLoad
    float cameraPosition[4];
    LanesOf(*reinterpret_cast<QW *>(&g_cm.mat.row[3]), cameraPosition);
    float focusPosition[4];
    LO *focusBase = static_cast<LO *>(PpoSwFocusBase(world));
    if (focusBase != nullptr) LanesOf(PosLoWorld(focusBase), focusPosition);
    else __builtin_memcpy(focusPosition, cameraPosition, sizeof(focusPosition));

    const bool zoneShared = (g_cm.field_0x14 & object->grfoBytes.grfzon) != 0;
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

void LO_SetCloneId(LO *object, int cloneId, int flag) {
    enum { kMaxDepth = 16 };
    int path[kMaxDepth];
    int first = kMaxDepth;
    SCOPE *node = object->pscope;
    while (node != nullptr && node->cloneid != -1) {
        path[--first] = node->cloneid;
        node = node->pscopeParent;
    }
    path[--first] = cloneId;
    SCOPE *newPath = static_cast<SCOPE *>(PcnodeFindOrAddClonePath(g_sw.pscopeDefault, kMaxDepth - first, &path[first]));
    for (node = object->pscope; node != nullptr && node->cloneid != -1 && node->plo == object; node = node->pscopeParent) node->plo = nullptr;
    // claim the nodes of sets with one object per clone, as far as nothing else owns them
    for (node = newPath; node != nullptr && node->cloneid != -1; node = node->pscopeParent) {
        if (g_sw.acloneset[IsetFromCloneId(node->cloneid)].cpalo != 1) break;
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

// LoadCloneObjectFromBrx (0x1C9B08): see so_services.h. A prototype is a pool: it keeps its clone set and the options that its leases are given
// (PleaseAcquire applies them), whose bytes stay in the level's memory.
struct SINK;
extern "C" {
int ReadBufferedS32(void *);
int ReadBufferedS8(void *);
int ReadBufferedS16(void *);
unsigned ReadBufferedU32(void *);
unsigned ReadBufferedU16(void *);
unsigned ReadBufferedU8(void *);
void ReadBufferedMatrix4(void *stream, void *matrix);
void SkipBufferedStreamBytes(void *stream, int count);
void ReadBufferedStreamBytes(void *stream, int count, void *destination);
int IsetFromIdCloneSet(SW *world, int value);
int MakeCloneId(int iset, int iclone);
LO *PloNew(int cid, SO *parent, int oid, int isplice);
void InvalidateXfmMatWorld(XFM *transform);
void SetLoGrfzon(LO *object, int zones);
void *PframeFromSpliceBlock(SW *world, int iblock, LO *object);
void *PvAllocSwImpl__Fi(ALLOCREQ *request);
void *AllocateZeroedFrontMemory(ALLOCREQ *request);
void CFramePtr_Assign(CFrame **slot, CFrame *frame);
void CFrame_AddParent(CFrame *frame, CFrame *parent);
int FIsBasicDerivedFrom(BASIC *object, int cid);
void LoadOptionsFromBrx__FPvP14BufferedStream(void *object, void *stream);
void PushBackMemoryMark();
void PopBackMemoryMark();
void PushXfStack(void *transform);
void PopXfStack();
void LoadSwObjectsFromBrx(LO *parent, void *stream, CPloSink *sink);
int CploFindSwObjects(SW *world, int flags, int oid, LO *context, SCOPE *scope, int capacity, LO **found);
}
void InstantiateClone(SW *world, int iset, LO *parent, void *transform, int oid, void *matrix, SINK *sink);

namespace {
constexpr unsigned long kGrfoNoZone = 0x8000UL << 43;
void SetZoneUnlessFixed(LO *object, unsigned zones) {
    if ((object->grfo & kGrfoNoZone) == 0) SetLoGrfzon(object, static_cast<int>(zones));
}

void *LevelMemory(void *(*allocate)(ALLOCREQ *), int bytes) {
    ALLOCREQ request;
    request.cb = bytes;
    request.cbAlign = 0x10;
    return allocate(&request);
}
}  // namespace

extern "C" void LoadCloneObjectFromBrx(SW *world, LO *parent, int cid, int oid, int isplice, void *stream, CPloSink *sink) {
    (void)isplice;
    alignas(16) MATRIX4 matrix;
    const int setId = ReadBufferedS32(stream);
    const int kind = ReadBufferedS8(stream);
    void *transform = PxfFromRef(ReadBufferedS16(stream), static_cast<SO *>(parent), nullptr);
    ReadBufferedMatrix4(stream, &matrix);
    const unsigned zones = ReadBufferedU32(stream);
    const int iset = IsetFromIdCloneSet(world, setId);
    // A set the world does not list (retail reads whatever lies before the table): such a prototype is placed alone, with nothing to copy (kind -1 takes the same way).
    static CLONESET missing;
    CLONESET *set = iset >= 0 ? &world->acloneset[iset] : &missing;
    int cloneId = MakeCloneId(iset, set->icloneFree);

    if (kind == 1 || (kind == -1 && (iset < 0 || set->field_0x60 != 0))) {
        LO *object = PloNew(cid, static_cast<SO *>(parent), oid, -1);
        CLONEPOOL *placed = static_cast<CLONEPOOL *>(object);
        placed->pxf = static_cast<XF *>(transform);
        __builtin_memcpy(&placed->matLocal, &matrix, sizeof(matrix));
        InvalidateXfmMatWorld(placed);
        SetLoGrfzon(object, static_cast<int>(zones));
        placed->set = set;
        if (set->cpalo > 0) object->radius = set->apalo[set->cpalo * set->cclone - 1]->radius;
        const int optionCount = static_cast<int>(ReadBufferedU8(stream));
        placed->coption = optionCount;
        placed->aoption = static_cast<CLONEOPTION *>(LevelMemory(AllocateZeroedFrontMemory, optionCount * static_cast<int>(sizeof(CLONEOPTION))));
        for (int option = 0; option < optionCount; ++option) {
            const int optionKind = ReadBufferedS32(stream);
            const int optionCid = ReadBufferedS16(stream);
            const int blockIndex = ReadBufferedS16(stream);
            CFrame *frame = nullptr;
            if (blockIndex != -1) frame = static_cast<CFrame *>(PframeFromSpliceBlock(world, blockIndex, nullptr));
            const int byteCount = static_cast<int>(ReadBufferedU16(stream));
            CLONEOPTION *record = &placed->aoption[option];
            record->kind = optionKind;
            record->cid = optionCid;
            record->pframe = frame;
            if (optionKind == CLONEOPTION_POOL) {
                CFramePtr_Assign(&object->pframe, frame);
                if (!FIsBasicDerivedFrom(object, optionCid)) SkipBufferedStreamBytes(stream, byteCount);
                else LoadOptionsFromBrx__FPvP14BufferedStream(object, stream);
            } else {
                record->cb = byteCount;
                record->pv = LevelMemory(PvAllocSwImpl__Fi, byteCount);
                ReadBufferedStreamBytes(stream, byteCount, record->pv);
            }
        }
        const int skipBytes = ReadBufferedS32(stream);
        ReadBufferedS16(stream);
        SkipBufferedStreamBytes(stream, skipBytes - 2);
        if (sink != nullptr) sink->Append(1, &object);
        return;
    }

    if (sink == nullptr) PushBackMemoryMark();
    PLOARRAY cloned;
    PLOARRAY loaded;
    InstantiateClone(world, iset, parent, transform, oid, &matrix, reinterpret_cast<SINK *>(static_cast<CPloSink *>(&cloned)));
    for (int index = 0; index < cloned.cplo; ++index) SetZoneUnlessFixed(cloned.aplo[index], zones);
    SCOPE *clonePath = static_cast<SCOPE *>(PcnodeFindOrAddClonePath(world->pscopeDefault, 1, &cloneId));
    const int patchCount = static_cast<int>(ReadBufferedU8(stream));
    for (int patch = 0; patch < patchCount; ++patch) {
        LO *target = nullptr;
        const int targetOid = ReadBufferedS32(stream);
        const int targetCid = ReadBufferedS16(stream);
        if (static_cast<unsigned>(targetOid - 5) < 2) {
            if (cloned.cplo > 0) target = cloned.aplo[0];
        } else {
            CploFindSwObjects(world, 0xA05, targetOid, nullptr, clonePath, 1, &target);
        }
        if (target != nullptr && !FIsBasicDerivedFrom(target, targetCid)) target = nullptr;
        const int blockIndex = ReadBufferedS16(stream);
        if (target != nullptr && blockIndex != -1) {
            CFrame *frame = static_cast<CFrame *>(PframeFromSpliceBlock(world, blockIndex, target));
            if (target->pframe != nullptr) CFrame_AddParent(frame, target->pframe);
            CFramePtr_Assign(&target->pframe, frame);
        }
        const int byteCount = static_cast<int>(ReadBufferedU16(stream));
        if (target != nullptr) LoadOptionsFromBrx__FPvP14BufferedStream(target, stream);
        else SkipBufferedStreamBytes(stream, byteCount);
    }
    ReadBufferedS32(stream);
    PushXfStack(transform);
    LoadSwObjectsFromBrx(parent, stream, &loaded);
    PopXfStack();
    for (int index = 0; index < loaded.cplo; ++index) {
        LO *object = loaded.aplo[index];
        object->SetCloneId(cloneId, 1);
        object->Slot37(&matrix);
        SetZoneUnlessFixed(object, zones);
    }
    if (sink == nullptr) {
        PopBackMemoryMark();
    } else {
        sink->Append(cloned.cplo, cloned.aplo);
        sink->Append(loaded.cplo, loaded.aplo);
    }
}

// CSo_Clone (0x1F6068): see so_services.h. The transform kinds that keep a pointer to a structure of their own get a copy of it whose transforms are the
// clone's: a limb (13), a mirror (15) and a group of segments (16).
struct BSPC;
struct CloneMesh {
    int vertexCount;
    QW *vertices;
    int planeCount;
    void *planes;
    int edgeCount;
    void *edges;
};
struct GEOMBSP;
void CloneBspc(GEOMBSP *, BSPC *, GEOMBSP *, BSPC *);
extern "C" {
void CLo_Clone(LO *object, LO *base);
void *PvAllocSwCopyImpl__FiPv(ALLOCREQ *request, void *source);
ACT *PactClone(ACT *act, SO *object, XF *transform);
void InsertXfAct(SO *object, XF *transform, ACT *act);
void CloneGlobset(void *globset, SO *object, SO *base);
void AddSoGeomsToOxa(SO *object);
void UpdateSoRo(SO *object);
extern void *g_xfIdentity[64];  // the identity transform
}

namespace {
void *CopyOf(const void *source, int bytes) {
    ALLOCREQ request;
    request.cb = bytes;
    request.cbAlign = 0x10;
    return PvAllocSwCopyImpl__FiPv(&request, const_cast<void *>(source));
}

// A two-bone limb as the loader builds it (the IKLIMB of src/binoc-joy/binoc_joy_186610.cpp, whose layout this mirrors).
struct IkLimbRecord {
    XF *xf0;
    XF *pxfUpper;
    XF *pxfLower;
    XF *pxfEnd;
    MATRIX4 upperMatrix;
    MATRIX4 lowerMatrix;
    QW solved[3];      // the joint's axis, the target and the limb's tip
    float measure[4];  // the two lengths, the angle at rest and the twist
    void *twistCurve;
    float *twistTime;
};

// What a transform of kind 15 mirrors and the transform it drives (src/new_160260/LoadXfMirrors_file.cpp).
struct MirrorRecord {
    XF *source;
    XF *target;
    int position;
    int rotation;
};

// The lower transform of a limb is of kind 14 and gets the copy with the upper one's.
void CloneLimb(SO *object, SO *base, XF *upper) {
    IkLimbRecord *limb = static_cast<IkLimbRecord *>(CopyOf(upper->pxfmirror, static_cast<int>(sizeof(IkLimbRecord))));
    object->Slot52(base, &limb->xf0);
    object->Slot52(base, &limb->pxfUpper);
    object->Slot52(base, &limb->pxfLower);
    object->Slot52(base, &limb->pxfEnd);
    limb->pxfUpper->pxfmirror = reinterpret_cast<XFMIRROR *>(limb);
    limb->pxfLower->pxfmirror = reinterpret_cast<XFMIRROR *>(limb);
}

void CloneMirror(SO *object, SO *base, XF *transform) {
    MirrorRecord *mirror = static_cast<MirrorRecord *>(CopyOf(transform->pxfmirror, static_cast<int>(sizeof(MirrorRecord))));
    transform->pxfmirror = reinterpret_cast<XFMIRROR *>(mirror);
    if (mirror->source != reinterpret_cast<XF *>(g_xfIdentity)) object->Slot52(base, &mirror->source);
    object->Slot52(base, &mirror->target);
}
}  // namespace

extern "C" void CSo_Clone(SO *object, SO *base) {
    OXA *oxa = object->poxa;
    LO *childEnd = object->ploChildEnd;
    DL children = object->dlChild;
    CLo_Clone(object, base);  // (the draft passes the template in a register only)
    object->poxa = oxa;
    object->dlChild = children;
    object->ploChildEnd = childEnd;
    object->field_0x134 = nullptr;

    object->axf = static_cast<XF *>(CopyOf(object->axf, object->cxf * static_cast<int>(sizeof(XF))));
    for (int index = 0; index < object->cxf; ++index) {
        XF *transform = &object->axf[index];
        object->Slot52(base, &transform->pxfParent);
        switch (transform->kind) {
        case 4:
            object->Slot52(base, &transform->pxfSource);
            break;
        case 0xD:
            CloneLimb(object, base, transform);
            break;
        case 0xF:
            CloneMirror(object, base, transform);
            break;
        case 0x10:
            sly2_host_clone_segments(object, base, transform);
            break;
        }
        if (transform->pactFirst != nullptr) {
            int actCount = 0;
            for (ACT *act = transform->pactFirst; act != nullptr; act = act->pactNext) ++actCount;
            ACT **acts = static_cast<ACT **>(__builtin_alloca(actCount * sizeof(ACT *)));
            int slot = 0;
            for (ACT *act = transform->pactFirst; act != nullptr; act = act->pactNext) acts[slot++] = act;
            transform->pactFirst = nullptr;
            for (int last = actCount - 1; last >= 0; --last) InsertXfAct(object, transform, PactClone(acts[last], object, transform));
        }
    }
    object->Slot52(base, &object->pxfLinear);
    object->Slot52(base, &object->pxfAngular);
    object->Slot52(base, &object->pxfRoot);
    CloneGlobset(&object->globset, object, base);
    const int extraGeoms = object->Slot63();
    object->ageom = static_cast<GEOM *>(CopyOf(object->ageom, (object->cgeom + extraGeoms + 1) * static_cast<int>(sizeof(GEOM))));
    for (int index = 0; index < object->cgeom; ++index) {
        GEOM *shape = &object->ageom[index];
        object->Slot52(base, &shape->pxf);
        shape->pso = object;
        shape->pgeomNext = nullptr;
        shape->pgeomPrev = nullptr;
        CloneMesh copy;
        CloneGeom(reinterpret_cast<GEOMSHAPE *>(shape->field_0x90), nullptr, reinterpret_cast<GEOMSHAPE *>(&copy));
        __builtin_memcpy(shape->field_0x90, &copy, sizeof(copy));
        GEOM *source = &base->ageom[index];
        CloneBspc(reinterpret_cast<GEOMBSP *>(source->field_0x68), reinterpret_cast<BSPC *>(source->field_0x90),
                  reinterpret_cast<GEOMBSP *>(shape->field_0x68), reinterpret_cast<BSPC *>(shape->field_0x90));
        // retail also copies a cloth's block of per-vertex data (a pointer in the first word of the shape's flags); no cloth is built on the host yet
    }
    if (object->pphys != nullptr) {
        object->pphys = static_cast<PHYS *>(CopyOf(object->pphys, static_cast<int>(sizeof(PHYS))));
        if (object->pphys->plink != nullptr) {
            object->pphys->plink = static_cast<LINK *>(CopyOf(object->pphys->plink, static_cast<int>(sizeof(LINK))));
            object->pphys->plink->pso = object;
        }
    }
    if (static_cast<int>(object->grfo >> 60) & 1) AddSoGeomsToOxa(object);
    UpdateSoRo(object);
}

// ClonePo (0x1C3DF8), PO's slot 41: the SO's clone, whose collector record names the clone. The decompilation's C source has the record's word at
// retail's offset only.
extern "C" void ClonePo(PO *object, PO *base) {
    CSo_Clone(object, base);
    object->magnet.ppo = object;
}

// RemapSoXfRef (0x1F4CA0), SO's slot 52: points *reference, a transform of the template's (or of its parent's), at the transform of the same index in the
// clone's (or the clone's parent's), and re-points the new transform's range pointers at its own when they pointed at the old one's. Retail takes any
// reference to be one of the two; a host's entries hold values of other uses (a placeholder entry keeps two words where a pointer is read), so a
// reference that is in neither array is left as it is.
extern "C" void RemapSoXfRef(SO *object, SO *source, XF **reference) {
    XF *old = *reference;
    if (old == nullptr) return;
    XF *replacement = nullptr;
    const long stride = static_cast<long>(sizeof(XF));
    const long offset = reinterpret_cast<long>(old) - reinterpret_cast<long>(source->axf);
    if (source->axf != nullptr && offset >= 0 && offset % stride == 0 && offset / stride < object->cxf) {
        replacement = object->axf + offset / stride;
    } else if (source->psoParent != nullptr && object->psoParent != nullptr) {
        SO *parent = source->psoParent;
        const long parentOffset = reinterpret_cast<long>(old) - reinterpret_cast<long>(parent->axf);
        if (parent->axf != nullptr && parentOffset >= 0 && parentOffset % stride == 0 && parentOffset / stride < parent->cxf)
            replacement = object->psoParent->axf + parentOffset / stride;
    }
    if (replacement == nullptr) return;
    if (replacement->ptMin == &old->tMin) replacement->ptMin = &replacement->tMin;
    if (replacement->ptMax == &old->tMax) replacement->ptMax = &replacement->tMax;
    *reference = replacement;
}

// FreeSwPoxa (0x1337D0): see so_services.h. The draft reads the world, the record and the pairs through retail's offsets.
struct AXISBOUND {  // one end of a record's bounds on an axis list (PoxaAllocSw_file.cpp's OBR)
    int flag;       // 0 the low end, 1 the high end
    OXA *record;
    void *value;
};
extern "C" {
void FreeSlotheapPv(void *slotheap, void *entry);
void FreeSwMqList__FP2SWP2MQ(SW *world, XP *contacts);
OX *PoxExtractFromPoxa(SW *unused, OXA *other, OXA *record);
void RemoveDlEntry(DL *list, void *entry);
int FFindDlEntry(DL *list, void *entry);
void WakeSo(SO *object);

void FreeSwPoxa(SW *world, OXA *record) {
    for (OX *node = record->first; node != nullptr;) {
        SO *other = node->pso;
        record->owner->Slot54(other);
        other->Slot54(record->owner);
        OX *extracted = PoxExtractFromPoxa(world, other->poxa, record);
        if (node->pxp != nullptr) {
            if (other->FIsLocked() == 0) WakeSo(other);
            FreeSwMqList__FP2SWP2MQ(world, node->pxp);
        }
        OX *next = node->next;
        FreeSlotheapPv(&world->slotheapOx, node);
        FreeSlotheapPv(&world->slotheapOx, extracted);
        node = next;
    }
    FreeSwMqList__FP2SWP2MQ(world, record->pcontact);
    RemoveDlEntry(&world->dlOxa, record);
    if (FFindDlEntry(&world->dlOxaWorld, record) != 0) RemoveDlEntry(&world->dlOxaWorld, record);
    if ((record->grf & 1) == 1) RemoveDlEntry(&world->dlOxaRecalc, record);
    if (record->grf & 2) RemoveDlEntry(&world->dlOxaDirty, record);
    for (int axis = 0; axis < 3; ++axis) {
        AXISBOUND *bounds = reinterpret_cast<AXISBOUND *>(world->aobr[axis]);
        int kept = 0;
        for (int index = 0; index < world->cobr; ++index)
            if (bounds[index].record != record) bounds[kept++] = bounds[index];
    }
    world->cobr -= 2;
    FreeSlotheapPv(&world->slotheapOxa, record);
}
}

// CSm_LoadFromBrx (0x1EFAC0): see so_services.h. The draft reads the machine and its tables through retail's offsets and strides.
extern "C" {
void *PvAllocSwImpl__Fi(ALLOCREQ *request);
void *AllocateZeroedFrontMemory(ALLOCREQ *request);
float ReadBufferedFloat(void *);
void InitDl__FP2DLi(DL *list, int offset);
}
namespace {
void *AllocateForWorld(int bytes, bool cleared) {
    ALLOCREQ request;
    request.cb = bytes;
    request.cbAlign = 0x10;
    return cleared ? AllocateZeroedFrontMemory(&request) : PvAllocSwImpl__Fi(&request);
}
int FindStateByObjectId(const SM *machine, int oid) {
    for (int state = 0; state < machine->cisms; ++state)
        if (machine->asms[state].oid == oid) return state;
    return -1;
}
}  // namespace

extern "C" void CSm_LoadFromBrx(SM *machine, void *stream) {
    InitDl__FP2DLi(&machine->dlsma, static_cast<int>(offsetof(SMA, psmaNext)));
    PushBackMemoryMark();
    PLOARRAY loaded;
    LoadSwObjectsFromBrx(machine->psoParent, stream, &loaded);
    for (int index = 0; index < loaded.cplo; ++index) loaded.aplo[index]->Remove();

    machine->cisms = static_cast<int>(ReadBufferedU8(stream));
    machine->asms = static_cast<SMS *>(AllocateForWorld(machine->cisms * static_cast<int>(sizeof(SMS)), false));
    for (int state = 0; state < machine->cisms; ++state) {
        machine->asms[state].oid = ReadBufferedS32(stream);
        machine->asms[state].ismsNext = ReadBufferedS32(stream);
    }
    for (int state = 0; state < machine->cisms; ++state) {
        const int next = machine->asms[state].ismsNext;
        if (next == -1) continue;
        machine->asms[state].ismsNext = next == 32 ? -2 : FindStateByObjectId(machine, next);
    }

    unsigned allFlags = 0;
    machine->csmt = static_cast<int>(ReadBufferedU8(stream));
    machine->asmt = static_cast<SMT *>(AllocateForWorld(machine->csmt * static_cast<int>(sizeof(SMT)), true));
    for (int transition = 0; transition < machine->csmt; ++transition) {
        SMT *edge = &machine->asmt[transition];
        edge->ismsFrom = FindStateByObjectId(machine, ReadBufferedS32(stream));
        edge->ismsTo = FindStateByObjectId(machine, ReadBufferedS32(stream));
        edge->grfsmt = static_cast<unsigned>(ReadBufferedS32(stream));
        edge->grfsmtMask = static_cast<unsigned>(ReadBufferedS32(stream));
        edge->g = ReadBufferedFloat(stream);
        const int objectId = ReadBufferedS32(stream);
        if (objectId != -1) {
            for (int index = 0; index < loaded.cplo; ++index) {
                if (loaded.aplo[index]->oid == objectId) {
                    edge->paseg = static_cast<ASEG *>(static_cast<BASIC *>(loaded.aplo[index]));
                    break;
                }
            }
            if (edge->paseg == nullptr) {  // the animation is not in the file: the transition is dropped
                --transition;
                --machine->csmt;
                continue;
            }
        }
        allFlags |= edge->grfsmt & 0xFFFC;
    }
    LoadOptionsFromBrx__FPvP14BufferedStream(machine, stream);

    unsigned masks[0x20];
    int maskCount = 0;
    for (unsigned bit = 4; bit < 0x1001; bit *= 2) {
        if ((bit & allFlags) == 0) continue;
        bool covered = false;
        for (int index = 0; index < maskCount; ++index)
            if (bit & masks[index]) covered = true;
        if (covered) continue;
        unsigned merged = allFlags;
        for (int transition = 0; transition < machine->csmt; ++transition)
            if (machine->asmt[transition].grfsmt & bit) merged &= machine->asmt[transition].grfsmt;
        for (int transition = 0; transition < machine->csmt; ++transition) {
            const unsigned flags = machine->asmt[transition].grfsmt;
            if ((flags & merged) && !(flags & bit)) merged &= ~flags;
        }
        masks[maskCount++] = merged;
    }
    machine->cdist = maskCount;
    machine->adist = static_cast<SMDIST *>(AllocateForWorld(maskCount * static_cast<int>(sizeof(SMDIST)), false));
    const int states = machine->cisms;
    for (int group = 0; group < maskCount; ++group) {
        SMDIST *table = &machine->adist[group];
        table->grfsmt = masks[group];
        table->adist = static_cast<s8 *>(AllocateForWorld(states * states, false));
        for (int row = 0; row < states; ++row)
            for (int column = 0; column < states; ++column) table->adist[row * states + column] = row == column ? 0 : -1;
        int round = 1;
        bool changed;
        do {
            changed = false;
            for (int transition = 0; transition < machine->csmt; ++transition) {
                const SMT *edge = &machine->asmt[transition];
                if ((edge->grfsmt & table->grfsmt) == 0) continue;
                for (int row = 0; row < states; ++row) {
                    s8 *distances = table->adist + row * states;
                    if (distances[edge->ismsFrom] == round - 1 && distances[edge->ismsTo] < 0) {
                        distances[edge->ismsTo] = static_cast<s8>(round);
                        changed = true;
                    } else if ((edge->grfsmt & 1) && distances[edge->ismsTo] == round - 1 && distances[edge->ismsFrom] < 0) {
                        distances[edge->ismsFrom] = static_cast<s8>(round);
                        changed = true;
                    }
                }
            }
            ++round;
        } while (changed);
    }
    PopBackMemoryMark();
}

// MeasureCrv (0x1E6180) and FillCrvcCache (0x1E5FC8): see so_services.h. Both stay assembly in the decompilation (VU0 code over the curve's
// retail-layout fields); the world matrix they cache sits in the curve's unnamed bytes just after its point array pointer.
namespace {
struct Point {
    float x, y, z, w;
};
constexpr int kCacheMatrixOffset = 8;  // from CRV::unknown_0xF8: retail's 0x100, eight past the field the point array pointer ends at
char *CachedMatrixBytes(CRV *curve) { return reinterpret_cast<char *>(curve->unknown_0xF8) + kCacheMatrixOffset; }
Point TransformPoint(const float *matrix, const float *point) {
    Point result;
    result.x = matrix[0] * point[0] + matrix[4] * point[1] + matrix[8] * point[2] + matrix[12];
    result.y = matrix[1] * point[0] + matrix[5] * point[1] + matrix[9] * point[2] + matrix[13];
    result.z = matrix[2] * point[0] + matrix[6] * point[1] + matrix[10] * point[2] + matrix[14];
    result.w = 0.0f;
    return result;
}
Point TransformDirection(const float *matrix, const float *vector) {
    Point result;
    result.x = matrix[0] * vector[0] + matrix[4] * vector[1] + matrix[8] * vector[2];
    result.y = matrix[1] * vector[0] + matrix[5] * vector[1] + matrix[9] * vector[2];
    result.z = matrix[2] * vector[0] + matrix[6] * vector[1] + matrix[10] * vector[2];
    result.w = 0.0f;
    return result;
}
float Distance(const Point &first, const Point &second) {
    const float dx = first.x - second.x, dy = first.y - second.y, dz = first.z - second.z;
    return __builtin_sqrtf(dx * dx + dy * dy + dz * dz);
}
unsigned __int128 Pack(const Point &value) {
    unsigned __int128 packed;
    __builtin_memcpy(&packed, &value, sizeof(packed));
    return packed;
}
Point Unpack(unsigned __int128 packed) {
    Point value;
    __builtin_memcpy(&value, &packed, sizeof(value));
    return value;
}
}  // namespace

extern "C" {
void RemeasureRopeSim(void *rope);
void EvaluateBezierPos__FfffP6VECTORN63(float duration, float time, float scale, unsigned __int128 start, unsigned __int128 startTangent,
                                        unsigned __int128 end, unsigned __int128 endTangent, unsigned __int128 *position,
                                        unsigned __int128 *velocity, unsigned __int128 *acceleration);

void FillCrvcCache(CRV *curve, int segment) {
    if (curve->field_0x148 == segment) return;
    float matrix[16];
    __builtin_memcpy(matrix, CachedMatrixBytes(curve), sizeof(matrix));
    const float *start = reinterpret_cast<const float *>(&curve->apos[segment]);
    const float *end = reinterpret_cast<const float *>(&curve->apos[segment + 1]);
    const float *startTangent = reinterpret_cast<const float *>(&curve->field_0x144[segment]);
    const float *endTangent = reinterpret_cast<const float *>(&curve->field_0x140[segment + 1]);
    const Point worldStart = TransformPoint(matrix, start);
    const Point worldEnd = TransformPoint(matrix, end);
    const Point worldStartTangent = TransformDirection(matrix, startTangent);
    const Point worldEndTangent = TransformDirection(matrix, endTangent);
    const float span = curve->au[segment + 1] - curve->au[segment];
    curve->mpisamps[0] = 0.0f;
    Point previous = {};
    for (int sample = 0; sample < 11; ++sample) {
        unsigned __int128 position;
        EvaluateBezierPos__FfffP6VECTORN63(span, static_cast<float>(sample) * 0.1f * span, 1.0f, Pack(worldStart), Pack(worldStartTangent),
                                           Pack(worldEnd), Pack(worldEndTangent), &position, nullptr, nullptr);
        const Point current = Unpack(position);
        if (sample > 0) curve->mpisamps[sample] = curve->mpisamps[sample - 1] + Distance(previous, current);
        previous = current;
    }
    curve->field_0x148 = segment;
}

void MeasureCrv(CRV *curve) {
    curve->field_0x148 = -1;  // InvalidateCrvCache
    curve->icvHint = 0;
    MATRIX4 *world = curve->PmatWorld();
    __builtin_memcpy(CachedMatrixBytes(curve), world, 64);
    curve->as[0] = 0.0f;
    if (curve->crvk == 0) {
        float matrix[16];
        __builtin_memcpy(matrix, world, sizeof(matrix));
        Point previous = TransformPoint(matrix, reinterpret_cast<const float *>(&curve->apos[0]));
        for (int index = 1; index < curve->ccv; ++index) {
            const Point current = TransformPoint(matrix, reinterpret_cast<const float *>(&curve->apos[index]));
            curve->as[index] = curve->as[index - 1] + Distance(previous, current);
            previous = current;
        }
    } else {
        for (int segment = 0; segment < curve->ccv - 1; ++segment) {
            FillCrvcCache(curve, segment);
            curve->as[segment + 1] = curve->as[segment] + curve->mpisamps[10];
        }
    }
    if (curve->pattach != nullptr) RemeasureRopeSim(curve->pattach);
}
}

// GetXfLocalRateMatrix (0x22CDC0), SetXfKind (0x22CF38) and the three builders GetXfLocalRateMatrix calls (0x22CB90, 0x22CC00, 0x22CCD0): see
// so_services.h. The builders stay assembly in the decompilation (VU0 code). A rate matrix is the transform's change per second: the rotation part
// is its rotation times the cross-product matrix of the angular velocity, the translation row its linear velocity.
extern "C" {
int FXfKindDynamic(int kind);
void ResetXfTimeRange(void *object, XF *transform);
void ComputeSinCos(float radians, float *sine, float *cosine);
void InvertMatrix4Affine(MATRIX4 *inverse, MATRIX4 *matrix);
extern QW g_2a2dd0;
}
extern "C" QW GetXfDofValue(XF *transform, MATRIX4 *matrix);
extern "C" int FXfKindHasVelocity(int kind);
extern "C" int FXfKindStatic(int kind);

namespace {
union Quad {
    QW quad;
    float lane[4];
};
Quad MakeQuad(float x, float y, float z) {
    Quad value;
    value.lane[0] = x, value.lane[1] = y, value.lane[2] = z, value.lane[3] = 0.0f;
    return value;
}

// BuildXfSpinRateMatrix: the transform's rotation part times the skew matrix of the angular velocity; no translation.
void BuildSpinRateMatrix(float *rate, const XF *transform, Quad angular) {
    const float *rotation = reinterpret_cast<const float *>(&transform->mat);
    const float skew[3][3] = {{0.0f, angular.lane[1], -angular.lane[2]},
                              {-angular.lane[1], 0.0f, angular.lane[0]},
                              {angular.lane[2], -angular.lane[0], 0.0f}};
    __builtin_memset(rate, 0, 16 * sizeof(float));
    for (int row = 0; row < 3; ++row)
        for (int column = 0; column < 3; ++column)
            rate[row * 4 + column] = rotation[row * 4] * skew[0][column] + rotation[row * 4 + 1] * skew[1][column] + rotation[row * 4 + 2] * skew[2][column];
}

// BuildXfAngularRateMatrix: the angular velocity of a transform turned by Euler angles (y, then z) at the given rates, as a spin rate matrix.
void BuildAngularRateMatrix(float *rate, const XF *transform, Quad angles, Quad rates) {
    float sineY, cosineY, sineZ, cosineZ;
    ComputeSinCos(angles.lane[1], &sineY, &cosineY);
    ComputeSinCos(angles.lane[2], &sineZ, &cosineZ);
    const Quad angular = MakeQuad(cosineY * cosineZ * rates.lane[0] - sineZ * rates.lane[1], cosineY * sineZ * rates.lane[0] + cosineZ * rates.lane[1],
                                  -sineY * rates.lane[0] + rates.lane[2]);
    BuildSpinRateMatrix(rate, transform, angular);
}

// BuildXfLinearRateMatrix: the transform's velocity laid in the matrix by its degrees of freedom: a position goes in the translation row, a scale (11:
// the off-diagonal words, 12: the diagonal) in the rotation part.
void BuildLinearRateMatrix(float *rate, const XF *transform, Quad velocity) {
    __builtin_memset(rate, 0, 16 * sizeof(float));
    switch (transform->dof) {
    case 1: case 4: case 5: case 9: case 10:
        rate[12] = velocity.lane[0], rate[13] = velocity.lane[1], rate[14] = velocity.lane[2];
        break;
    case 11:
        rate[4] = velocity.lane[0], rate[8] = velocity.lane[1], rate[9] = velocity.lane[2];
        break;
    case 12:
        rate[0] = velocity.lane[0], rate[5] = velocity.lane[1], rate[10] = velocity.lane[2];
        break;
    default:
        break;
    }
}

Quad QuadOf(QW value) {
    Quad result;
    result.quad = value;
    return result;
}

// the Bezier the goals describe (posGoal, velGoal, field_0xE0, accelQ as the control points), at the transform's current time
void EvaluateGoalBezier(const XF *transform, QW *position, QW *velocity) {
    unsigned __int128 position128, velocity128;
    EvaluateBezierPos__FfffP6VECTORN63(transform->tMax - transform->tMin, *transform->ptMin - transform->tMin, *transform->ptMax,
                                       transform->posGoal, transform->velGoal, transform->field_0xE0, transform->accelQ,
                                       position != nullptr ? &position128 : nullptr, velocity != nullptr ? &velocity128 : nullptr, nullptr);
    if (position != nullptr) __builtin_memcpy(position, &position128, sizeof(QW));
    if (velocity != nullptr) __builtin_memcpy(velocity, &velocity128, sizeof(QW));
}

bool HoldsVelocityKind(int kind) {  // the kinds (less one) whose velocity the transform keeps
    switch (kind - 1) {
    case 0: case 1: case 6: case 7: case 8: case 10: case 16: case 17: case 19: case 20:
        return true;
    default:
        return false;
    }
}
}  // namespace

extern "C" void GetXfLocalRateMatrix(MATRIX4 *rate, XF *transform) {
    float *destination = reinterpret_cast<float *>(rate);
    __builtin_memset(destination, 0, 16 * sizeof(float));
    switch (transform->kind) {
    case 0: case 3: case 10: case 12: case 13: case 14: case 15: case 16: case 19:
        return;
    default:
        break;
    }
    switch (static_cast<unsigned>(transform->dof)) {
    case 8:
    case 14:  // a mirror: its source's rate with the translation negated
        GetXfLocalRateMatrix(rate, transform->pxfSource);
        destination[12] = -destination[12], destination[13] = -destination[13], destination[14] = -destination[14];
        return;
    case 6:
    case 7: {
        const int kind = transform->kind;
        if (HoldsVelocityKind(kind)) {
            BuildSpinRateMatrix(destination, transform, QuadOf(transform->vel));
        } else if (kind == 5 || kind == 6) {
            if (transform->sub == 5) return;
            QW value, extra = g_2a2dd0;
            switch (transform->sub) {
            case 0: value = GetXfDofValue(transform, &transform->mat); break;
            case 1: EvaluateGoalBezier(transform, &value, nullptr); break;
            case 2: case 3: case 4: value = transform->posGoal; break;
            case 5: value = g_2a2dd0; break;
            default: value = g_2a2dd0; break;
            }
            if (transform->sub == 3 || transform->sub == 4) extra = transform->velGoal;
            else if (transform->sub == 1) EvaluateGoalBezier(transform, nullptr, &extra);
            BuildAngularRateMatrix(destination, transform, QuadOf(value), QuadOf(extra));
        }
        return;
    }
    case 1: case 4: case 5: case 9: case 10: case 11: case 12: {
        const int kind = transform->kind;
        QW velocity = g_2a2dd0;
        if (HoldsVelocityKind(kind)) {
            velocity = transform->vel;
        } else if (kind == 5 || kind == 6) {
            if (transform->sub == 3 || transform->sub == 4) velocity = transform->velGoal;
            else if (transform->sub == 1) EvaluateGoalBezier(transform, nullptr, &velocity);
        }
        BuildLinearRateMatrix(destination, transform, QuadOf(velocity));
        return;
    }
    default:
        return;
    }
}

extern "C" void SetXfKind(ALO *object, XF *transform, int kind) {
    if (kind == transform->kind) return;
    if (FXfKindHasVelocity(kind) && !FXfKindHasVelocity(transform->kind)) {
        MATRIX4 rate;
        GetXfLocalRateMatrix(&rate, transform);
        const float *rateWords = reinterpret_cast<const float *>(&rate);
        Quad velocity = QuadOf(transform->vel);
        switch (transform->dof) {
        case 1: case 4: case 5: case 9: case 10:
            velocity = MakeQuad(rateWords[12], rateWords[13], rateWords[14]);
            break;
        case 11:
            velocity = MakeQuad(rateWords[4], rateWords[8], rateWords[9]);
            break;
        case 12:
            velocity = MakeQuad(rateWords[0], rateWords[5], rateWords[10]);
            break;
        case 6: case 7: {
            MATRIX4 inverse;
            InvertMatrix4Affine(&inverse, &transform->mat);
            const float *left = rateWords, *right = reinterpret_cast<const float *>(&inverse);
            auto product = [&](int row, int column) {  // row of the rate matrix times column of the inverse
                float sum = left[row * 4] * right[column];
                sum += left[row * 4 + 1] * right[4 + column];
                sum += left[row * 4 + 2] * right[8 + column];
                return sum + left[row * 4 + 3] * right[12 + column];
            };
            velocity = MakeQuad(product(1, 2), product(2, 0), product(0, 1));
            break;
        }
        default:
            break;
        }
        transform->vel = velocity.quad;
    }
    switch (kind) {
    case 0: case 13: case 14: case 15: case 16: case 17: case 20: case 21:
        ResetXfTimeRange(object, transform);
        transform->kind = static_cast<s16>(kind);
        break;
    case 1: case 2: case 3:
        if (!FXfKindDynamic(transform->kind)) transform->accel[0] = transform->accel[1] = transform->accel[2] = 0;
        ResetXfTimeRange(object, transform);
        transform->kind = static_cast<s16>(kind);
        break;
    default:
        transform->kind = static_cast<s16>(kind);
        break;
    }
    if (!FXfKindStatic(kind)) object->SetGrfField(4);
}

// ConstrFromCnstr (0x1F5510): see so_services.h. VU0 code in retail, and assembly in the decompilation.
extern "C" {
extern unsigned g_aaxisCnstr[32];  // eight axes of four floats (the table's second half holds the lock counts' neighbours)
extern unsigned g_actkCnstr[8];   // the lock count of each constraint kind

void ConstrFromCnstr(SO *object, XF *transform, int cnstr, void *output) {
    (void)object;
    __builtin_memcpy(static_cast<char *>(output) + 0x10, &g_actkCnstr[cnstr], sizeof(int));
    float axis[4];
    __builtin_memcpy(axis, &g_aaxisCnstr[cnstr * 4], sizeof(axis));
    const float *rows = reinterpret_cast<const float *>(&transform->mat);
    float world[4];
    for (int lane = 0; lane < 3; ++lane) world[lane] = rows[lane] * axis[0] + rows[4 + lane] * axis[1] + rows[8 + lane] * axis[2];
    world[3] = rows[11] * 0.0f;
    const float length = __builtin_sqrtf(world[0] * world[0] + world[1] * world[1] + world[2] * world[2]);
    float result[4];
    if (length < 0.0001f) {
        __builtin_memcpy(result, &g_2a2dd0, sizeof(result));
    } else {
        const float reciprocal = 1.0f / length;
        for (int lane = 0; lane < 3; ++lane) result[lane] = world[lane] * reciprocal;
        result[3] = 0.0f;
    }
    __builtin_memcpy(output, result, sizeof(result));
}
}

// RefreshAloIkLimbLengths (0x186820, 272 bytes of VU0 code, not decompiled): recomputes the lengths of the object's inverse-kinematics limbs from its
// transforms after the object has been moved as a whole (TransformSoByMatrix). Until it is built, the limbs keep the lengths the loader gave them: an object
// whose limbs stretch on a move would show it, nothing else reads the lengths before the next solve.
extern "C" void RefreshAloIkLimbLengths(SO* /*object*/) {}

// InitIkLimb (0x186930, 288 bytes of VU0 code, not decompiled): builds a limb's working data from the loader's. The record (the IKLIMB of
// src/binoc-joy/binoc_joy_186610.cpp, whose layout this mirrors: four transform pointers, then the two joints' matrices from 0x20 on the host) takes
// the matrices of its upper and lower joint here. What the draft derives from them (the two bone lengths, the bend angle and the rest direction) is
// not computed: the fields stay zero until the VU0 part is built, which an IK solve would show. Said once.
extern "C" void InitIkLimb(void *record) {
    static bool said = false;
    IkLimbRecord *limb = static_cast<IkLimbRecord *>(record);
    limb->upperMatrix = limb->pxfUpper->mat;
    limb->lowerMatrix = limb->pxfLower->mat;
    if (!said) {
        said = true;
        fprintf(stderr, "sly2: InitIkLimb keeps the joint matrices only; the limb lengths and bend angle are not computed (VU0 code)\n");
    }
}

// SetDyshState (0x225660, not decompiled: VU0 distance maths): the dysh object's state change. A change that neither leaves nor enters state 5
// (the kept-by-a-guard state, which searches for the nearest guard with VU0 code) is the plain gadget state change.
extern "C" void SetGadgetObjState(void *, int);
extern "C" void SetDyshState(void *object, int state) {
    GADGETOBJ *gadget = (GADGETOBJ *)object;
    if (state == gadget->state) {
        return;
    }
    if (state == 5 || gadget->state == 5) {
        sly2_host_trap("SetDyshState: state 5 (nearest-guard search)");
    }
    SetGadgetObjState(object, state);
}

// SetGadgetObjState (0x224EC8, a draft full of VU0 code): the gadget object's state change. What is plain is here: the new state, the cleared
// timers and act references, the oxf filter, the fade of state 4 and the animation goal. States 0, 1 and 2 pin or aim the object with VU0 maths
// (constraints, Euler angles, the nearest object): they stop here until they are built. A change to the state the object has is nothing.
extern "C" {
void FadeAloOut(void *, float);
void SetSmaGoalIfReachable(void *, int);
void ReleaseAct(void *);
extern float g_2dded0;
extern int g_aoidGadgetObjSmaGoal[];
}
extern "C" void SetGadgetObjState(void *object, int state) {
    GADGETOBJ *gadget = (GADGETOBJ *)object;
    const int previous = gadget->state;
    if (state == previous) return;
    gadget->state = state;
    gadget->field_0x158 = -1;
    gadget->field_0x154 = g_2dded0;
    ReleaseAct(&gadget->pactLinear);   // the two act references the states 0 and 2 make
    ReleaseAct(&gadget->pactAngular);
    if (previous == 0 || previous == 4) RecalcSwOxfFilterForObject(&g_sw, gadget);
    switch (state) {
    case 0:
    case 1:
    case 2:
        sly2_host_trap("SetGadgetObjState: states 0, 1 and 2 (VU0 constraint and aim maths)");
        break;
    case 4:
        RecalcSwOxfFilterForObject(&g_sw, gadget);
        FadeAloOut(object, 0.25f);
        break;
    default:
        break;
    }
    if (gadget->psma != nullptr && gadget->state >= 0) SetSmaGoalIfReachable(gadget->psma, g_aoidGadgetObjSmaGoal[gadget->state]);
}

// SetSoProperties (0x1A64E8, a wall in the decomp): for each 12-byte entry {flags, key, offset} it finds an object, transform or part of the loading
// object by key and stores it at `offset`, retail's offset into the object. The host object differs, so the offset is translated per list (the list's
// address names the class): a list without a translation traps with its address and the offset.
struct SOPROPERTYHOST {
    unsigned flags;
    int key;
    int offset;
};
extern "C" unsigned D_002C0258[];
extern "C" void *PpartFindAlo(SO *, int);
extern "C" void HideSoGeom(SO *, void *);
extern "C" void *PglobiFindSo(SO *, int);
extern "C" void HideAloGlob(SO *, int);
extern "C" LO *PloFindSwObject_thunk(SW *, int, int, LO *);

extern "C" long sly2_host_option_offset(void *object, int retail);

// The member the offset names is found as the options' offsets are: by the retail table the object's vtable was made from and the headers' annotations.
static int HostPropertyOffset(SO *object, const void *list, int retailOffset) {
    if (list == (const void *)D_002C0258 && retailOffset == 0x230) {
        return (int)__builtin_offsetof(BOMB, paseg);
    }
    return (int)sly2_host_option_offset(object, retailOffset);
}

extern "C" void SetSoProperties(SO *pso, int cprop, const SOPROPERTYHOST *aprop) {
    for (int iprop = 0; iprop < cprop; iprop++) {
        const SOPROPERTYHOST *prop = &aprop[iprop];
        char *slot = (char *)pso + HostPropertyOffset(pso, aprop, prop->offset);
        if (prop->flags & 0x10) {
            for (int ixf = pso->cxf - 1; ixf >= 0; ixf--) {
                if (pso->axf[ixf].id == prop->key) {
                    *(void **)slot = &pso->axf[ixf];
                    break;
                }
            }
        } else if (prop->flags & 0x20) {
            // (the draft passes the count where the key goes: a register leftover, the key is meant)
            void *part = PpartFindAlo(pso, prop->key);
            if (part != nullptr) {
                *(void **)slot = part;
                if (prop->flags & 0x200) HideSoGeom(pso, part);  // the draft drops the geom it just found (a1 is still the part in retail)
            }
        } else if (prop->flags & 0x40) {
            void *glob = PglobiFindSo(pso, prop->key);
            if (glob != nullptr) {
                *(void **)slot = glob;
                if (prop->flags & 0x200) HideAloGlob(pso, prop->key);
            }
        } else {
            int search = 4;
            if ((prop->flags & 2) == 0) {
                search = (prop->flags & 1) ? 5 : 1;
            }
            if (prop->flags & 0x400) {
                search |= 0x400;
            }
            LO *found = PloFindSwObject_thunk(&g_sw, search, prop->key, (LO *)pso);
            if (found != 0) {
                // The draft calls the entry at 0x48 of the object's table, the ninth: Remove (the object a property names is taken out of the world).
                if (prop->flags & 0x200) found->Remove();
                *(void **)slot = found;
            }
        }
    }
}
