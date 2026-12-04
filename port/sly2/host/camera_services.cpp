// SPDX-License-Identifier: AGPL-3.0-or-later
// SetCmPolicy on a host. The decompilation's draft (nonmatching/cm_14e270) is written against retail's 4-byte pointers and its own
// local copies of CM, CPR and CPLCY, so it cannot be staged for a 64-bit host; this reads the real types instead.
//
// What it does: the manager keeps up to eight policy records, highest priority first. A new one goes in front of the first record of lower
// priority (the others move up one place), the policy's Set virtual runs, and when the new record is the first the policy that was current is
// deactivated, the clock's time is kept for the switch and the new policy is activated. Nothing happens when the stack is full.

#include <cstdint>

#include "clock.h"
#include "cm.h"
#include "cplcy.h"

namespace {

constexpr int kRecordLimit = 8;

// The policy objects are built by the game's C code (InitCplcy, InitCpman and the others store a vtable in the field at retail's 0xC) and their
// vtables are data tables of {delta, function} pairs, one pair per virtual from slot 1, as the retail layout of g++ 2.95 is: slot k has its delta
// at index 2k and its function at 2k + 1. The C++ view of CPLCY (cplcy.h) has a vptr of its own at the start, which that code never sets, so a
// virtual call through it would read nothing; the calls go through the table the C code stored instead.
struct PolicyAsStored {
    int active;
    float savedRadFovTarget;
    float savedNearClip;
    void** vtable;
};

constexpr int kSlotActivate = 2;    // Activate(pso, pv)
constexpr int kSlotDeactivate = 3;  // Deactivate(pso, pv)
constexpr int kSlotSet = 4;         // Set(pv)

template <typename... Arguments>
void CallSlot(CPLCY* policy, int slot, Arguments... arguments) {
    void** table = reinterpret_cast<PolicyAsStored*>(policy)->vtable;
    const long delta = static_cast<long>(reinterpret_cast<intptr_t>(table[2 * slot]) & 0xFFFF);
    auto function = reinterpret_cast<void (*)(void*, Arguments...)>(table[2 * slot + 1]);
    function(reinterpret_cast<char*>(policy) + delta, arguments...);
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
