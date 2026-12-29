// SPDX-License-Identifier: AGPL-3.0-or-later
// Host version of LoadSegChainsFromBrx (0x21C888, 656 bytes), the part of LoadAloFromBrx that reads an object's groups of segments. The function stays
// assembly in the decompilation (the draft in nonmatching/break-text does not match and keeps retail's 32-bit layouts and its own vtable view of the
// object), so the port carries it here, written from what retail's bytes do (read from the executable of the disc, 2026-12-07), with the host's own
// layouts: nothing else in the staged C reads a group or a segment.
//
// Per group: a count byte, then groups of 0x50 bytes (kind, four floats, two vectors, a segment count, the segments). Each segment takes the transform the
// object's slot 51 (PxfFromRef) gives for a 16-bit reference, copies the first three rows of its matrix, gets an act of kind 3 (0x20 bytes, vtable
// D_002DB338, flags 0x10, no slot) that InsertXfAct puts on the transform, and is remembered by the transform's word at 0xA8. A second pass sets each
// segment's start to the next transform's position, as seen from this one (the last one: the previous start's direction, or the group's second vector when
// it is alone) and its end to its own start in the world.

#include "act.h"
#include "alloc.h"
#include "alo.h"
#include "so_services.h"
#include "xf.h"

extern "C" {
int ReadBufferedS8(void *);
int ReadBufferedS16(void *);
int ReadBufferedU8(void *);
float ReadBufferedFloat(void *);
int ReadBufferedVector3(void *, void *);
void *AllocateZeroedFrontMemory(ALLOCREQ *request);
void *PvAllocSwCopyImpl__FiPv(ALLOCREQ *request, void *source);
void *PvAllocAct(int size);
void InsertXfAct(SO *, XF *, ACT *);
QW ConvertXfPos(XF *from, XF *to, QW position);
QW ConvertXfVec(XF *from, XF *to, QW vector);
extern char D_002DB338[];
}

namespace {

struct SEGGROUP;

struct SEGMENT {
    QW row[3];
    QW start;
    QW end;
    XF *transform;
    SEGGROUP *group;
};

struct SEGGROUP {
    int count;
    SEGMENT *segments;
    int kind;
    float parameter[4];
    QW vectorA;
    QW vectorB;
};

struct SEGMENTACT {
    ACT act;
    SEGMENT *segment;
};

void *CopyRecord(void *source, int bytes) {
    ALLOCREQ request;
    request.cb = bytes;
    request.cbAlign = 0x10;
    return PvAllocSwCopyImpl__FiPv(&request, source);
}

}  // namespace

extern "C" void sly2_host_clone_segments(SO *object, SO *base, XF *transform) {
    SEGMENT *first = reinterpret_cast<SEGMENT *>(transform->pxfmirror);
    if (first != first->group->segments) return;
    SEGGROUP *group = static_cast<SEGGROUP *>(CopyRecord(first->group, static_cast<int>(sizeof(SEGGROUP))));
    group->segments = static_cast<SEGMENT *>(CopyRecord(first, group->count * static_cast<int>(sizeof(SEGMENT))));
    for (int index = 0; index < group->count; ++index) {
        SEGMENT *segment = &group->segments[index];
        segment->group = group;
        object->Slot52(base, &segment->transform);
        segment->transform->pxfmirror = reinterpret_cast<XFMIRROR *>(segment);
    }
}

extern "C" void LoadSegChainsFromBrx(ALO *object, void *stream) {
    const int groupCount = ReadBufferedS8(stream);
    for (int groupIndex = 0; groupIndex < groupCount; ++groupIndex) {
        ALLOCREQ request;
        request.cb = static_cast<int>(sizeof(SEGGROUP));
        request.cbAlign = 0x10;
        SEGGROUP *group = static_cast<SEGGROUP *>(AllocateZeroedFrontMemory(&request));
        group->kind = ReadBufferedU8(stream);
        for (float &parameter : group->parameter) parameter = ReadBufferedFloat(stream);
        ReadBufferedVector3(stream, &group->vectorA);
        ReadBufferedVector3(stream, &group->vectorB);
        group->count = ReadBufferedS8(stream);
        request.cb = group->count * static_cast<int>(sizeof(SEGMENT));
        request.cbAlign = 0x10;
        group->segments = static_cast<SEGMENT *>(AllocateZeroedFrontMemory(&request));
        for (int index = 0; index < group->count; ++index) {
            SEGMENT *segment = &group->segments[index];
            segment->group = group;
            XF *transform = static_cast<XF *>(object->PxfFromRef(ReadBufferedS16(stream)));
            segment->transform = transform;
            for (int row = 0; row < 3; ++row) segment->row[row] = transform->mat.row[row];
            SEGMENTACT *act = static_cast<SEGMENTACT *>(PvAllocAct(0x20));
            act->act.priority = -1;
            act->act.kind = 3;
            act->act.palo = object;
            act->act.xfk = 0x10;
            act->act.pxf = transform;
            act->act.vtable = D_002DB338;
            act->segment = segment;
            InsertXfAct(object, transform, &act->act);
            transform->pxfmirror = reinterpret_cast<XFMIRROR *>(segment);
        }
        for (int index = 0; index < group->count; ++index) {
            SEGMENT *segment = &group->segments[index];
            QW value;
            if (index < group->count - 1) {
                value = ConvertXfPos(nullptr, segment->transform, segment[1].transform->matWorld.row[3]);
            } else if (index <= 0) {
                value = group->vectorB;
            } else {
                value = ConvertXfVec(segment[-1].transform, segment->transform, segment[-1].start);
            }
            segment->end = ConvertXfPos(segment->transform, nullptr, segment->start);
            segment->start = value;
        }
    }
}
