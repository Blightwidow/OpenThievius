// SPDX-License-Identifier: AGPL-3.0-or-later
// Host version of CAseg_LoadFromBrx (0x12AC00 area, nonmatching/aseg): the decompiled draft reads the animation through a retail-layout view (32-bit
// pointers, 8-byte channels and 12-byte parts). This one fills the shared ASEG of asega.h: a channel is a word (the object id in bits 0 to 19, the
// transform index in 20 to 29, bit 30 a strip channel flag, bit 31 whether its object is a strip) and the curve object; a part is the part index, the
// object id and the object.

#include "alloc.h"
#include "asega.h"
#include "aseg_services.h"

extern "C" {
int S8Read__18CBinaryInputStream(void *);
int S16Read__18CBinaryInputStream(void *);
int S32Read__18CBinaryInputStream(void *);
unsigned U8Read__18CBinaryInputStream(void *);
float F32Read__18CBinaryInputStream(void *);
void *PvAllocSwImpl__Fi(ALLOCREQ *request);
void *PvAllocSwClearImpl__Fi(ALLOCREQ *request);
void LoadAsegEventsFromBrx(void *aseg, void *stream, int withTimes, int *count, void *array);
void LoadOptionsFromBrx__FPvP18CBinaryInputStream(void *object, void *stream);
}

// defined with C++ linkage by the decompiled sources
void *PacrNew(int kind);
void *PacpNew__F4ACVK(int kind);

namespace {
// a curve or strip object: its first virtual loads it from the stream
struct LOADABLE {
    virtual void LoadFromBrx(void *stream);
};
}  // namespace

extern "C" void CAseg_LoadFromBrx(ASEG *aseg, void *stream) {
    ALLOCREQ request;
    request.cbAlign = 0x10;
    aseg->tLength = F32Read__18CBinaryInputStream(stream);
    aseg->cchn = S16Read__18CBinaryInputStream(stream);
    request.cb = aseg->cchn * static_cast<int>(sizeof(ASEGCHN));
    aseg->achn = static_cast<ASEGCHN *>(PvAllocSwImpl__Fi(&request));
    for (int index = 0; index < aseg->cchn; ++index) {
        ASEGCHN *channel = &aseg->achn[index];
        const unsigned id = static_cast<unsigned>(S32Read__18CBinaryInputStream(stream)) & 0xFFFFF;
        const unsigned value = static_cast<unsigned>(S16Read__18CBinaryInputStream(stream)) & 0x3FF;
        unsigned grf = id | (value << 20);
        channel->panim = nullptr;
        int kind = S8Read__18CBinaryInputStream(stream);
        if (kind != -1) {
            LOADABLE *object = static_cast<LOADABLE *>(PacrNew(kind));
            channel->panim = reinterpret_cast<ASEGANIM *>(object);
            object->LoadFromBrx(stream);
        }
        kind = S8Read__18CBinaryInputStream(stream);
        if (kind != -1) {
            LOADABLE *object = static_cast<LOADABLE *>(PacpNew__F4ACVK(kind));
            channel->panim = reinterpret_cast<ASEGANIM *>(object);
            object->LoadFromBrx(stream);
            grf |= 1u << 31;
        }
        if (U8Read__18CBinaryInputStream(stream) != 0) grf |= 1u << 30;
        channel->grf = grf;
    }
    aseg->cpart = static_cast<int>(U8Read__18CBinaryInputStream(stream));
    request.cb = aseg->cpart * static_cast<int>(sizeof(ASEGPART));
    aseg->apart = static_cast<ASEGPART *>(PvAllocSwClearImpl__Fi(&request));
    for (int index = 0; index < aseg->cpart; ++index) {
        ASEGPART *part = &aseg->apart[index];
        part->ipart = static_cast<int>(U8Read__18CBinaryInputStream(stream));
        part->oid = S32Read__18CBinaryInputStream(stream);
        LOADABLE *object = static_cast<LOADABLE *>(PacpNew__F4ACVK(S8Read__18CBinaryInputStream(stream)));
        part->psink = reinterpret_cast<ASEGSINK *>(object);
        object->LoadFromBrx(stream);
    }
    LoadAsegEventsFromBrx(aseg, stream, 0, &aseg->cevent, &aseg->aevent);
    LoadAsegEventsFromBrx(aseg, stream, 1, &aseg->iea, &aseg->paea);
    LoadAsegEventsFromBrx(aseg, stream, 0, &aseg->cevtRetract, &aseg->aevtRetract);
    LoadOptionsFromBrx__FPvP18CBinaryInputStream(aseg, stream);
}
