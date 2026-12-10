// SPDX-License-Identifier: AGPL-3.0-or-later
// HandleJtMessage (0x140F90, a draft of 249 lines full of VU0 code): the message handler of the player objects (Sly, Bentley, Murray).
//
// The messages the draft handles on its own (1, 3, 4, 5, 9 and 11: a thrown object leaving the hand, a gadget's hit, the zap and carry
// states) stop here until they are built. Every other message, among them the 0 that AddLoHierarchy posts to every object, goes to the
// goal stack and then to the physics object's handler, which is what the draft's tail does.

#include "jt.h"
#include "trap.h"

extern "C" {
void GoalStack_HandleMessage(GOALSTACK *stack, int message, void *arguments);
void HandlePoMessage(PO *object, int message, void *arguments);
}

extern "C" void HandleJtMessage(void *object, int message, void *arguments) {
    JT *player = static_cast<JT *>(object);
    switch (message) {
    case 1:
    case 3:
    case 4:
    case 5:
    case 9:
    case 11:
        sly2_host_trap("HandleJtMessage: messages 1, 3, 4, 5, 9 and 11 (VU0 code)");
        break;
    default:
        GoalStack_HandleMessage(player->pgoalstack(), message, arguments);
        HandlePoMessage(player, message, arguments);
        break;
    }
}
