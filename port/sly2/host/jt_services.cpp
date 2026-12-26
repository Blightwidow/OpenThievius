// SPDX-License-Identifier: AGPL-3.0-or-later
// HandleJtMessage (0x140F90): the message handler of the player objects (Sly, Bentley, Murray). The decompilation's C source reads the player
// through a view at retail's offsets; this one uses JT's own fields, so it follows the host's layout.
//
// Every message goes on to the goal stack and then to the physics object's handler. Before that:
//   1   an object leaves the world: an object the player carries (attachment kind 0xB) is let go;
//   3   an animation ends: the zap goes on, or the carry part returns to holding (4) or to nothing (0);
//   4   something takes hold of the player: the objects PostJtLoad took out of the world come back;
//   5   it lets go: they leave again;
//   9   an animation's event: the look target's flag, the launch of a carried object;
//   11  the gadget's animation is retracted.
// The events of message 9 that push the player, use a gadget or attach a carried object still stop here.

#include "jt.h"
#include "asega.h"
#include "sma.h"
#include "trap.h"

extern "C" {
void GoalStack_HandleMessage(GOALSTACK *stack, int message, void *arguments);
void HandlePoMessage(PO *object, int message, void *arguments);
void ZapContinue(JTZAP *zap);
void CarryThrow_SetState(void *carry, int state);
void CarryThrow_Launch(void *carry);
void UnsubscribeLoObject(BASIC *object, BASIC *target);
void RetractAsegaHandle(ASEGA **handle);
}

namespace {

constexpr int kAttachedToCarriedObject = 0xB;

struct HoldMessage {  // messages 4, 5 and 11
    void *holder;
    LO *held;
};

struct AnimationEvent {  // message 9
    ASEGA *animation;
    float time;
    sptr kind;  // the event's value, a pointer-wide word in the sender's record
};

void AnimationEnded(JT *player, void *animation) {
    const SMA *machine = static_cast<const SMA *>(player->field_0x1034);
    if (animation != player->field_0x1030 && (machine == nullptr || animation != machine->pasega)) return;
    player->field_0x1038 = -1;
    if (player->zapState >= 8 && player->zapState <= 12) {
        ZapContinue(static_cast<JTZAP *>(player->PvZap()));
        return;
    }
    const int state = player->field_0x11B4;
    if (state == 5 || state == 6) CarryThrow_SetState(player->PvCarry(), 4);
    if (state == 1 || state == 2) CarryThrow_SetState(player->PvCarry(), 0);
}

void AnimationEventReached(JT *player, const AnimationEvent *event) {
    if (event->animation->paloRoot != player) return;
    switch (event->kind) {
    case 0x161:
        player->fLook = 1;
        break;
    case 0x27B:
        if (player->field_0x11B4 != -1) CarryThrow_Launch(player->PvCarry());
        break;
    case 0x15E:
    case 0x162:
    case 0x1C7:
    case 0x1C8:
    case 0x27C:
        sly2_host_trap("HandleJtMessage: message 9 (a push, the end of a look, a gadget or a carried object)");
        break;
    }
}

void HoldChanged(JT *player, const HoldMessage *message, bool held) {
    if (message->held != player) return;
    const sptr holder = reinterpret_cast<sptr>(message->holder);
    if (!held && holder != player->field_0x108C) return;
    player->field_0x108C = held ? holder : 0;
    for (int index = 0; index < player->cloentry; ++index) {
        JTLOENTRY *entry = &player->aloentry[index];
        if (held) {
            entry->plo->Add();
            __builtin_memset(entry->unknown_0x4, 0, sizeof entry->unknown_0x4);
        } else {
            entry->plo->Remove();
        }
    }
}

}  // namespace

extern "C" void HandleJtMessage(void *object, int message, void *arguments) {
    JT *player = static_cast<JT *>(object);
    switch (message) {
    case 1:
        if (player->attachKind == kAttachedToCarriedObject && player->field_0x4D4 == arguments) {
            UnsubscribeLoObject(static_cast<BASIC *>(arguments), player);
            player->field_0x4D4 = nullptr;
        }
        break;
    case 3:
        AnimationEnded(player, arguments);
        break;
    case 4:
    case 5:
        HoldChanged(player, static_cast<const HoldMessage *>(arguments), message == 4);
        break;
    case 9:
        AnimationEventReached(player, static_cast<const AnimationEvent *>(arguments));
        break;
    case 11:
        if (static_cast<const HoldMessage *>(arguments)->held == player) {
            RetractAsegaHandle(reinterpret_cast<ASEGA **>(&player->field_0x1310));
            player->field_0x1314 = -1;
        }
        break;
    }
    GoalStack_HandleMessage(player->pgoalstack(), message, arguments);
    HandlePoMessage(player, message, arguments);
}
