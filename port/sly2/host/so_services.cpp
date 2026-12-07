// SPDX-License-Identifier: AGPL-3.0-or-later
// Host version of EnsureSoOxa (0x1F28F0): the decompilation's C source calls the object's slot 53 (PoxaAlloc) by retail's vtable layout (a table
// pointer at 0xC, an entry of delta, index and function), which a host's objects do not have; this one calls the virtual.

#include "so_services.h"
#include "so.h"
#include "sw.h"

extern "C" {
SO *func_001F2798(SO *object);
void RecalcSwOxfFilterForObject(void *world, SO *object);
extern SW B_003DD490;

void EnsureSoOxa(struct SO *object) {
    if (object->poxa != nullptr) return;
    SO *root = func_001F2798(object);
    if (root->poxa == nullptr) {
        root->poxa = root->PoxaAlloc();
        RecalcSwOxfFilterForObject(&B_003DD490, root);
    }
    object->poxa = root->poxa;
}
}
