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

// The policy classes' virtuals are real C++ ones now (the decompilation's cmhost.h overrides each slot its retail vtable fills), so a call
// through the object's vptr reaches them: the Itanium table holds the functions in slot order, retail's slot k at index k - 1.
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
