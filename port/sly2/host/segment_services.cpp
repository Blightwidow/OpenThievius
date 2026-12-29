// SPDX-License-Identifier: AGPL-3.0-or-later
// The segments of a clone: CSo_Clone's host version (so_services.cpp) copies the group of segments that drives a run of the template's transforms, and
// points the copy at the clone's. The records are those LoadSegChainsFromBrx and UpdateXfSegNode (src/break-text/break_text_21c820.cpp) build and read.

#include "alloc.h"
#include "alo.h"
#include "so_services.h"
#include "xf.h"

extern "C" void *PvAllocSwCopyImpl__FiPv(ALLOCREQ *request, void *source);

namespace {

struct SEGGROUP;

struct SEGMENT {
    QW row[3];
    QW localTip;
    QW worldTip;
    QW velocity;
    SEGGROUP *group;
    XF *transform;
};

struct SEGGROUP {
    int count;
    SEGMENT *segments;
    int substeps;
    float spring;
    float damping[2];
    float bendLimit;
    float updated;
    QW acceleration;
    QW singleTip;
    QW root;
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
