// SPDX-License-Identifier: AGPL-3.0-or-later
// Host version of LoadOptionFromBrx (0x13E818): reads one option of an object from a level's stream and applies it, the way the decompilation's draft
// (nonmatching/new_13d8b8) does, over the host's records (include/eopid.h: an EOPID with 16-byte PMFs and plain-function thunks where retail's name a
// virtual slot). The function stays assembly in the decompilation, and a host body in src/ would be equivalent C, so the port carries it here.
//
// What an option does (grf = the record's grfeopid bits that LoadOptionsFromBrx passes, masked):
//   0x401  the loaded arguments go to a plain function (the one at 0x8 with 0x400, else the one at 0x10), count at 0x18
//   0x90   the value is read and stored at the object plus the offset at 0x18
//   else   the value is read and passed to the setter (the PMF at 0x10, or the one at 0x18 with 0x100)
//   0x2000 first calls the PMF at 0x20 with 1 and works on the object it returns
//   types  otyp picks how many words are read and what is passed (a bool, an int, a float, a vector as a quadword or by address, ...)
//   0x2000 in the type's high nibble (an object id): the object is looked up later, by a callback queued on the object (DCB)

#include <cstdlib>
#include <dlfcn.h>
#include <new>
#include <set>
#include <stdio.h>
#include <utility>

#include "alloc.h"
#include "bislayout.h"
#include "cref.h"
#include "dcb.h"
#include "eopid.h"
#include "sw.h"

extern "C" {
int ReadBufferedU8(void *);
int ReadBufferedU16(void *);
int ReadBufferedS16(void *);
int ReadBufferedS32(void *);
unsigned ReadBufferedU32(void *);
float ReadBufferedFloat(void *);
void ReadBufferedStreamBytes(void *stream, int cb, void *pv);
void FilterColorRgba8_1ed278(void *prgba);
void *AllocateZeroedBackMemory(ALLOCREQ *preq);
void *AllocateZeroedFrontMemory(ALLOCREQ *preq);
OPTSET *PoptsetAllocSw(SW *psw);
DCB *PdcbAllocLo(struct LO *plo);
void DcbSetOptionPlo(void *plo, void *poption);
void CStackFrame_Construct(void *frame);
void CStackFrame_Destructor(void *frame, int flags);
extern char g_sw[];
}
struct ARGS;
extern "C" void DcbCallOptionPlo(void *owner, ARGS *args);
class BufferedStream;
extern "C" CRef LoadRefFromBrx(unsigned otyp, BufferedStream *stream);
extern "C" CRef RefSetArgListFromPvs(int cpv, const int *aotyp, void **apv);


// Retail's offsets in the option records (ibGet, ibSet, ibLoad) name a member of the object's class by where retail laid it out. The staging generates, by the
// retail table an object's vptr was made from, the pairs of retail offset and host offset of every member the headers annotate (data/host_class_offsets*.cpp);
// an offset inside a sub-object (a target that is not the class's own object), or one the headers do not annotate, stays as it is, and the second kind is said once.
extern "C" void* const* sly2_host_retail_table(void* object);
struct ClassOffsetEntry {
    int retail;
    int host;
    int size;
};
struct ClassOffsets {
    const ClassOffsetEntry* entries;
    int count;
    const ClassOffsets* base;
};
struct ClassMapEntry {
    void* const* table;
    const ClassOffsets* offsets;
};
extern const ClassMapEntry g_host_class_offsets[];
extern const ClassOffsets g_offsets_SW __attribute__((weak));
extern const ClassOffsets g_offsets_ATTACHPT __attribute__((weak));
extern "C" void *D_002D1D00[];  // LIFTPT's table

struct TargetMapEntry {
    void (*function)();
    const ClassOffsets* offsets;
};
extern const TargetMapEntry g_host_target_offsets[];

// The host size of the annotated member the last translated offset names, 0 when it names none.
static int g_translatedMemberSize = 0;

// SLY2_TRACE_OPTIONS=1: says once of each offset that no annotation names exactly where it was put. Each is a guess to check against the class.
static long Guessed(long host, int retail, const void* key, const char* label, const char* how) {
    static const bool wanted = getenv("SLY2_TRACE_OPTIONS") != nullptr;
    static std::set<std::pair<const void*, int>> said;
    if (wanted && said.insert({key, retail}).second) {
        Dl_info info;
        const char* name = dladdr(key, &info) && info.dli_sname ? info.dli_sname : "?";
        fprintf(stderr, "option: offset 0x%x of the %s %s put at 0x%lx, %s\n", retail, label, name, host, how);
    }
    return host;
}

static long TranslateOffset(const ClassOffsets* root, int retail, const void* key, const char* label) {
    g_translatedMemberSize = 0;
    for (const ClassOffsets* cls = root; cls != nullptr; cls = cls->base)
        for (int index = 0; index < cls->count; ++index)
            if (cls->entries[index].retail == retail) {
                g_translatedMemberSize = cls->entries[index].size;
                return cls->entries[index].host;
            }
    // Inside a member that spans more than one word (a vector, an array, a list): its host size is not retail's, so only up to the next annotated member.
    for (const ClassOffsets* cls = root; cls != nullptr; cls = cls->base) {
        for (int index = 0; index < cls->count; ++index) {
            const ClassOffsetEntry& entry = cls->entries[index];
            // (an 8-byte member is a pointer, 4 bytes in retail: what follows it is not inside it)
            if (entry.size <= 8 || retail <= entry.retail || retail >= entry.retail + entry.size) continue;
            bool blocked = false;
            for (int other = 0; other < cls->count; ++other)
                blocked = blocked || (cls->entries[other].retail > entry.retail && cls->entries[other].retail <= retail);
            if (!blocked) return Guessed(entry.host + (retail - entry.retail), retail, key, label, "inside a member");
        }
    }
    // Not inside an annotated member: the pad or the unannotated member after one (the headers name the members the decomp read), moved as that member was.
    for (const ClassOffsets* cls = root; cls != nullptr; cls = cls->base) {
        const ClassOffsetEntry* nearest = nullptr;
        for (int index = 0; index < cls->count; ++index) {
            const ClassOffsetEntry& entry = cls->entries[index];
            if (entry.retail < retail && retail - entry.retail <= 0x20 && (nearest == nullptr || entry.retail > nearest->retail)) nearest = &entry;
        }
        if (nearest != nullptr) {
            // A pointer is 4 bytes in retail and 8 here: what follows it moves up by the difference.
            const int retailSize = nearest->size == 8 ? 4 : nearest->size;
            const int past = retail - (nearest->retail + retailSize);
            return Guessed(past >= 0 ? nearest->host + nearest->size + past : nearest->host + (retail - nearest->retail), retail, key, label, "after a member");
        }
    }
    static const void* said[64];
    static int saidCount = 0;
    const void* mark = (const void*)(long)(retail * 1000003L + (long)key);
    bool known = false;
    for (int index = 0; index < saidCount; ++index) known = known || said[index] == mark;
    if (!known && saidCount < 64) {
        said[saidCount++] = mark;
        Dl_info info;
        const char* name = dladdr(key, &info) && info.dli_sname ? info.dli_sname : "?";
        fprintf(stderr, "sly2: option offset 0x%x names no annotated member of the %s %s\n", retail, label, name);
    }
    // Farther from any member than that: moved as the last member before it in the whole class was (retail's own offset is another member's here).
    const ClassOffsetEntry* last = nullptr;
    for (const ClassOffsets* cls = root; cls != nullptr; cls = cls->base)
        for (int index = 0; index < cls->count; ++index)
            if (cls->entries[index].retail >= 0 && cls->entries[index].retail < retail && (last == nullptr || cls->entries[index].retail > last->retail))
                last = &cls->entries[index];
    if (last == nullptr) return retail;
    const int lastRetailSize = last->size == 8 ? 4 : last->size;
    return Guessed((long)last->host + last->size + (retail - (last->retail + lastRetailSize)), retail, key, label, "far from any member");
}

// The name of an object's vtable, for the reports.
static const char* NameOfTable(void* object) {
    Dl_info info;
    void* const* table = sly2_host_retail_table(object);
    return table != nullptr && dladdr((const void*)table, &info) && info.dli_sname ? info.dli_sname : "?";
}

extern "C" long sly2_host_option_offset(void* object, int retail) {
    void* const* table = sly2_host_retail_table(object);
    // The world has no vtable to name its class by: its options (the fog, the lights, ...) are laid out by SW's annotations.
    if (object == (void*)g_sw && &g_offsets_SW != nullptr) return TranslateOffset(&g_offsets_SW, retail, object, "world");
    if (table == nullptr) {  // an object made without sly2_host_set_vptr_sized: its options would land in other members
        static bool said = false;
        if (!said) fprintf(stderr, "sly2: option offset 0x%x is for an object whose class is not known\n", retail);
        said = true;
        return retail;
    }
    // A LIFTPT holds its ATTACHPT as a first member, which the generated tables do not know for a base class.
    if (table == D_002D1D00 && retail < 0x180 && &g_offsets_ATTACHPT != nullptr) return TranslateOffset(&g_offsets_ATTACHPT, retail, table, "class of table");
    for (const ClassMapEntry* map = g_host_class_offsets; map->table != nullptr; ++map)
        if (map->table == table) return TranslateOffset(map->offsets, retail, table, "class of table");
    return retail;
}

// An option that names its object through a target function (grf 0x2000: the object is a block the function returns, such as an emitter's) is laid out by
// the struct that function returns, which the staging finds in its definition.
extern "C" long sly2_host_option_offset_target(const void* eopid, unsigned grfopt, void* object, int retail) {
    const EOPID* peopid = static_cast<const EOPID*>(eopid);
    if ((grfopt & 0x2000) == 0) return sly2_host_option_offset(object, retail);
    const PMF* target = &peopid->pmfTarget;
    if (target->index != -1) return retail;
    // A target that is an object of its own (the guard's aim, an object made for a sound) or the world: its class says more than what the function declares.
    if (sly2_host_retail_table(object) != nullptr || object == (void*)g_sw) return sly2_host_option_offset(object, retail);
    for (const TargetMapEntry* map = g_host_target_offsets; map->function != nullptr || map->offsets != nullptr; ++map)
        if (map->function == target->pfn_or_delta2.pfn) return TranslateOffset(map->offsets, retail, (const void*)map->function, "target function");
    return retail;
}

namespace {

typedef CRef (*PFNARGS)(void *pbasic, int cref, CRef *aref);

struct ARYS16 {
    s32 c;
    void *pv;
};

float ReadFloat(void *stream) { return ReadBufferedFloat(stream); }

// The shared host record's PMF as a plain call: the function and the object plus the delta (a virtual PMF traps).
struct Method {
    void (*pfn)();
    void *self;
};
Method MethodOf(const PMF *ppmf, void *object) { return {PfnFromPmf(ppmf), PvThisFromPmf(ppmf, object)}; }

void ReadArguments(void *pbasic, EOPID *peopid, unsigned grfopt, void *stream) {
    CRef aref[32];
    for (CRef &ref : aref) {
        new (&ref) CRef(0, TAGK_Nil);
    }
    int cref = peopid->load.cArg;
    for (int iref = 0; iref < cref; iref++) {
        int otyp = ReadBufferedU16(stream);
        if (otyp & 0x8000) {
            CRef arefList[16];  // set to nil here, released at the end of this block
            for (CRef &ref : arefList) {
                new (&ref) CRef(0, TAGK_Nil);
            }
            int aotyp[16];
            void *apv[16];
            int otypList = otyp & ~0x8000;
            int cpv = ReadBufferedU8(stream);
            for (int ipv = 0; ipv < cpv; ipv++) {
                arefList[ipv] = LoadRefFromBrx(otypList, static_cast<BufferedStream *>(stream));
                apv[ipv] = &arefList[ipv].m_tag;
                aotyp[ipv] = otypList;
            }
            CRef list(0, TAGK_Nil);
            list = RefSetArgListFromPvs(cpv, aotyp, apv);
            aref[iref] = list;
        } else {
            aref[iref] = LoadRefFromBrx(otyp, static_cast<BufferedStream *>(stream));
        }
    }
    PFNARGS pfn = (PFNARGS)((grfopt & 0x400) ? peopid->get.pfnLoad : peopid->set.pfnMethod);
    CRef result = pfn(pbasic, cref, aref);
    (void)result;
}

// grf 0x90: the value goes into the object's own field.
void StoreValue(void *pbasic, EOPID *peopid, unsigned grfopt, void *stream) {
    void *object = (grfopt & 0x2000) ? PvTargetFromEopid(peopid, pbasic) : pbasic;
    char *pv = (char *)object + sly2_host_option_offset_target(peopid, grfopt, object, peopid->load.ibLoad);
    switch (peopid->otyp) {
    case 0:
        *(u8 *)pv = (u8)ReadBufferedU8(stream);
        break;
    case 5:
    case 6:
        *(int *)pv = ReadBufferedS32(stream);
        break;
    case 1:
        *(float *)pv = ReadFloat(stream);
        break;
    case 10:
        ((float *)pv)[0] = ReadFloat(stream);
        ((float *)pv)[1] = ReadFloat(stream);
        break;
    case 2:
    case 9:
    case 11:
        ((float *)pv)[0] = ReadFloat(stream);
        ((float *)pv)[1] = ReadFloat(stream);
        ((float *)pv)[2] = ReadFloat(stream);
        break;
    case 3:
    case 12:
        ((float *)pv)[0] = ReadFloat(stream);
        ((float *)pv)[1] = ReadFloat(stream);
        ((float *)pv)[2] = ReadFloat(stream);
        ((float *)pv)[3] = ReadFloat(stream);
        break;
    case 13: {
        unsigned rgba = ReadBufferedU32(stream);
        FilterColorRgba8_1ed278(&rgba);
        *(unsigned *)pv = rgba;
        break;
    }
    case 4:
        __builtin_trap();  // a rotation matrix from three angles (LoadRotateMatrix, a VU0 function without a host version yet)
    case 22: {
        ARYS16 *pary = (ARYS16 *)pv;
        ALLOCREQ req;
        int c = ReadBufferedU16(stream);
        pary->c = c;
        req.cb = c * 2;
        req.cbAlign = 0x10;
        pary->pv = AllocateZeroedFrontMemory(&req);
        ReadBufferedStreamBytes(stream, pary->c * 2, pary->pv);
        break;
    }
    case 7:
    case 14:
    case 15:
    case 16:
    case 17:
    case 19:
    case 20:
    case 21:
    case 23:
        *(int *)pv = ReadBufferedS16(stream);
        break;
    default:
        switch ((int)(peopid->otyp & ~0x8000) >> 12) {
        case 1:
            *(unsigned *)pv = ReadBufferedU32(stream);
            break;
        case 2:
            // The object found is stored as a pointer: a member the headers declare as a word would let it run over the next one.
            if (g_translatedMemberSize != 0 && g_translatedMemberSize < (int)sizeof(void *))
                fprintf(stderr, "sly2: an option stores an object in a member of %d bytes at retail offset 0x%x of the class of table %s\n",
                        g_translatedMemberSize, (unsigned)peopid->set.ibSet, NameOfTable(pbasic));
            if (grfopt & 0x80) {
                int oid = ReadBufferedS32(stream);
                OPTSET *poptset = PoptsetAllocSw((SW *)g_sw);
                poptset->oid = oid;
                poptset->ib = (int)(pv - (char *)pbasic);
                DCB *pdcb = PdcbAllocLo((struct LO *)pbasic);
                pdcb->pv = poptset;
                pdcb->pfn = (void (*)(struct LO *, void *))DcbSetOptionPlo;
            } else {
                OPTSET optset;
                __builtin_memset(&optset, 0, sizeof(optset));
                optset.oid = ReadBufferedS32(stream);
                optset.ib = (int)sly2_host_option_offset_target(peopid, grfopt, pbasic, peopid->set.ibSet);
                DcbSetOptionPlo(pbasic, &optset);
            }
            break;
        }
        break;
    }
}

// Otherwise: the value is read and handed to the object's setter.
void CallSetter(void *pbasic, EOPID *peopid, unsigned grfopt, void *stream) {
    void *object = (grfopt & 0x2000) ? PvTargetFromEopid(peopid, pbasic) : pbasic;
    const PMF *ppmf = (grfopt & 0x100) ? &peopid->load.pmfLoad : &peopid->set.pmfSet;
    switch (peopid->otyp) {
    case 0:
    case 5:
    case 6:
    case 7:
    case 14:
    case 15:
    case 16:
    case 17:
    case 19:
    case 20:
    case 21:
    case 23: {
        int value = peopid->otyp == 0 ? ReadBufferedU8(stream)
                    : (peopid->otyp == 5 || peopid->otyp == 6) ? ReadBufferedS32(stream)
                                                               : ReadBufferedS16(stream);
        Method method = MethodOf(ppmf, object);
        ((void (*)(void *, int))method.pfn)(method.self, value);
        break;
    }
    case 1: {
        float value = ReadFloat(stream);
        Method method = MethodOf(ppmf, object);
        ((void (*)(void *, float))method.pfn)(method.self, value);
        break;
    }
    case 10: {
        float lm[2] = {ReadFloat(stream), 0};
        lm[1] = ReadFloat(stream);
        Method method = MethodOf(ppmf, object);
        ((void (*)(void *, void *))method.pfn)(method.self, lm);
        break;
    }
    case 9:
    case 11: {
        float value[3];
        for (float &component : value) {
            component = ReadFloat(stream);
        }
        float vector[4] = {value[0], value[1], value[2], 0};  // a VECTOR (case 11) has a fourth word; a CLQ (case 9) three
        Method method = MethodOf(ppmf, object);
        ((void (*)(void *, void *))method.pfn)(method.self, peopid->otyp == 9 ? (void *)value : (void *)vector);
        break;
    }
    case 2: {
        float vector[4] = {0, 0, 0, 0};
        for (int axis = 0; axis < 3; axis++) {
            vector[axis] = ReadFloat(stream);
        }
        QW quadword;
        __builtin_memcpy(&quadword, vector, sizeof(quadword));
        Method method = MethodOf(ppmf, object);
        ((void (*)(void *, QW))method.pfn)(method.self, quadword);
        break;
    }
    case 12: {
        float vector[4];
        for (float &component : vector) {
            component = ReadFloat(stream);
        }
        Method method = MethodOf(ppmf, object);
        ((void (*)(void *, void *))method.pfn)(method.self, vector);
        break;
    }
    case 3: {
        float vector[4];
        for (float &component : vector) {
            component = ReadFloat(stream);
        }
        QW quadword;
        __builtin_memcpy(&quadword, vector, sizeof(quadword));
        Method method = MethodOf(ppmf, object);
        ((void (*)(void *, QW))method.pfn)(method.self, quadword);
        break;
    }
    case 13: {
        unsigned rgba = ReadBufferedU32(stream);
        FilterColorRgba8_1ed278(&rgba);
        Method method = MethodOf(ppmf, object);
        ((void (*)(void *, void *))method.pfn)(method.self, &rgba);
        break;
    }
    case 4:
        __builtin_trap();  // LoadRotateMatrix, as above
    case 22: {
        alignas(16) char frame[256];
        CStackFrame_Construct(frame);
        ARYS16 ary;
        ALLOCREQ req;
        int c = ReadBufferedU16(stream);
        ary.c = c;
        req.cb = c * 2;
        req.cbAlign = 0x10;
        ary.pv = AllocateZeroedBackMemory(&req);
        ReadBufferedStreamBytes(stream, ary.c * 2, ary.pv);
        Method method = MethodOf(ppmf, object);
        ((void (*)(void *, void *))method.pfn)(method.self, &ary);
        CStackFrame_Destructor(frame, 2);
        break;
    }
    default:
        switch ((int)(peopid->otyp & ~0x8000) >> 12) {
        case 1: {
            unsigned value = ReadBufferedU32(stream);
            Method method = MethodOf(ppmf, object);
            ((void (*)(void *, unsigned))method.pfn)(method.self, value);
            break;
        }
        case 2:
            if (grfopt & 0x100) {
                int oid = ReadBufferedS32(stream);
                OPTSET *poptcall = PoptsetAllocSw((SW *)g_sw);
                poptcall->pmf = peopid->load.pmfLoad;
                poptcall->oid = oid;
                DCB *pdcb = PdcbAllocLo((struct LO *)pbasic);
                pdcb->pfn = (void (*)(struct LO *, void *))DcbCallOptionPlo;
                pdcb->pv = poptcall;
            } else {
                OPTSET optcall;
                __builtin_memset(&optcall, 0, sizeof(optcall));
                optcall.oid = ReadBufferedS32(stream);
                optcall.pmf = peopid->set.pmfSet;
                DcbCallOptionPlo(pbasic, (ARGS *)&optcall);
            }
            break;
        }
        break;
    }
}

}  // namespace

extern "C" void LoadOptionFromBrx(void *pbasic, EOPID *peopid, unsigned grfopt, void *stream) {
    if (grfopt & 0x401) {
        ReadArguments(pbasic, peopid, grfopt, stream);
    } else if (grfopt & 0x90) {
        StoreValue(pbasic, peopid, grfopt, stream);
    } else {
        CallSetter(pbasic, peopid, grfopt, stream);
    }
}

