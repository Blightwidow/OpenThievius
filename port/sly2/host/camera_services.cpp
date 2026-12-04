// SPDX-License-Identifier: AGPL-3.0-or-later
// SetCmPolicy on a host. The decompilation's draft (nonmatching/cm_14e270) is written against retail's 4-byte pointers and its own
// local copies of CM, CPR and CPLCY, so it cannot be staged for a 64-bit host; this reads the real types instead.
//
// What it does: the manager keeps up to eight policy records, highest priority first. A new one goes in front of the first record of lower
// priority (the others move up one place), the policy's Set virtual runs, and when the new record is the first the policy that was current is
// deactivated, the clock's time is kept for the switch and the new policy is activated. Nothing happens when the stack is full.

#include <unistd.h>

#include <cstdint>

#include "clock.h"
#include "cm.h"
#include "cplcy.h"

namespace {

constexpr int kRecordLimit = 8;

// Every class of the camera manager has a vtable in the game's data: a table of {delta, function} pairs, one pair per virtual from slot 1 (slot k
// has its delta at index 2k and its function at index 2k + 1), which the game's own C code stored at retail's offset 0xC. The C++ view of these
// classes (cm.h, cplcy.h) has a vptr at the start instead, so CM_Construct below builds each class's host vtable from the game's table and stores it
// there; a virtual call then reaches the function retail's table names. A host vtable is the two header words and then the functions in slot order.
constexpr int kSlotsCopied = 8;
constexpr int kHostVtableWords = 2 + kSlotsCopied;
constexpr int kHostVtableLimit = 16;

void Refuse(const char* message) {
    (void)!write(2, message, __builtin_strlen(message));
    _exit(70);
}

void** HostVtable(void* const* retail) {
    static void* tables[kHostVtableLimit][kHostVtableWords];
    static int used = 0;
    if (used == kHostVtableLimit) Refuse("sly2: CM_Construct: out of host vtables\n");
    void** table = tables[used++];
    for (int slot = 1; slot <= kSlotsCopied; ++slot) {
        if (retail[2 * slot] != nullptr) Refuse("sly2: CM_Construct: a vtable slot with a this adjustment has no host code\n");
        table[2 + slot - 1] = retail[2 * slot + 1];
    }
    return table + 2;
}

void SetVptr(void* object, void* const* retail) { *static_cast<void***>(object) = HostVtable(retail); }

constexpr int kSlotActivate = 2;    // Activate(pso, pv)
constexpr int kSlotDeactivate = 3;  // Deactivate(pso, pv)
constexpr int kSlotSet = 4;         // Set(pv)

template <typename... Arguments>
void CallSlot(CPLCY* policy, int slot, Arguments... arguments) {
    void** table = *reinterpret_cast<void***>(policy);
    auto function = reinterpret_cast<void (*)(void*, Arguments...)>(table[slot - 1]);
    function(policy, arguments...);
}

}  // namespace

void SetCmPolicy(CM* pcm, CPP priority, CPLCY* pcplcy, SO* psoFocus, void* pv) {
    if (static_cast<unsigned>(pcm->ccpr) > kRecordLimit) return;
    int slot = 0;
    while (slot < pcm->ccpr && !(pcm->acpr[slot].cpp < priority)) ++slot;
    // not memmove from <cstring>: the game headers declare memset with a 32-bit size, which clashes with the system's
    __builtin_memmove(&pcm->acpr[slot + 1], &pcm->acpr[slot], static_cast<unsigned long>(pcm->ccpr - slot) * sizeof(CPR));
    pcm->acpr[slot].cpp = priority;
    pcm->acpr[slot].pcplcy = pcplcy;
    pcm->acpr[slot].psoFocus = psoFocus;
    pcm->acpr[slot].pv = pv;
    pcm->ccpr = pcm->ccpr + 1;
    CallSlot(pcplcy, kSlotSet, pv);
    if (slot == 0) {
        if (pcm->ccpr > 1) {
            CPR& previous = pcm->acpr[1];
            CallSlot(previous.pcplcy, kSlotDeactivate, previous.psoFocus, previous.pv);
        }
        pcm->tActivateCplcy = g_2dded0.t;
        CallSlot(pcplcy, kSlotActivate, psoFocus, pv);
    }
}

extern "C" {
extern void* D_002CA4D0[];  // CM's own vtable (BASIC's slots)
extern void* D_002CD528[];  // cpman
extern void* D_002DB858[];  // cptn
extern void* D_002CD4E0[];  // cplook
extern void* D_002CAB90[];  // cplcyCamobj
extern void* D_002CD450[];  // cpclose
extern void* D_002CD408[];  // cppolicy
extern void* D_002CD498[];  // k30cam
extern void* D_002CD3C0[];  // cpattach
extern void* D_002CD378[];  // cplookat (CM_Construct's last write; InitCplcy's D_002CD570 first)
}

// CM_Construct (0x14D3D8) on the C++ view of CM. The decompilation's version writes the C view's offsets, which on a 64-bit host are not where the C++
// code reads, so this does what it does at the C++ view's: the policies get their vtables and the few fields their init functions set.
extern "C" void* CM_Construct(void* raw) {
    CM* pcm = static_cast<CM*>(raw);
    pcm->pframe = nullptr;
    pcm->psidebag = nullptr;
    SetVptr(pcm, D_002CA4D0);
    SetVptr(&pcm->cpman, D_002CD528);
    SetVptr(&pcm->cptn, D_002DB858);
    SetVptr(&pcm->cplook, D_002CD4E0);
    pcm->cplook.field_0x28 = 7.0f;
    pcm->cplook.ambience = 0;
    pcm->cplook.field_0x38 = 0;
    SetVptr(&pcm->cplcyCamobj, D_002CAB90);
    SetVptr(&pcm->cpclose, D_002CD450);
    SetVptr(&pcm->cppolicy, D_002CD408);
    SetVptr(&pcm->k30cam, D_002CD498);
    pcm->k30cam.field_0xB4 = 7.0f;
    pcm->k30cam.minDistance = -1.0f;
    pcm->k30cam.field_0xC0 = nullptr;
    pcm->k30cam.field_0xC4 = nullptr;
    SetVptr(&pcm->cpattach, D_002CD3C0);
    SetVptr(&pcm->cplookat, D_002CD378);
    return pcm;
}
