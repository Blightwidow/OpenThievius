// SPDX-License-Identifier: AGPL-3.0-or-later
// SetStepGravityRatio (0x204CA8, a draft whose VU0 part is lost to it): sets how strongly gravity acts on a step object.
//
// The draft reads the step's physics block through retail's 0xE8. Its work: the mass becomes the mass times the old ratio over the new one
// (SetSoMass), the block's gravity vector (dvGravity, at 0x80) is multiplied by the new ratio over the old one (the VU0 lines: a multiply by
// one scalar, then by the reciprocal of the other), and the ratio is stored. The draft also clamps the new ratio from below with a value it
// does not show (a register set before the function's first line the draft keeps): that bound is not built, so a ratio of zero or less stops.

#include "step.h"
#include "so.h"
#include "phys.h"
#include "stepguard.h"
#include "murray.h"
#include "trap.h"

extern "C" void SetSoMass__FP2SOf(SO *object, float mass);

extern "C" void *SetStepGravityRatio__FP4STEPf(STEP *step, float ratio) {
    if (!(ratio > 0.0f)) sly2_host_trap("SetStepGravityRatio: a ratio of zero or less (the draft's lower bound is not known)");
    PHYS *physics = step->pphys;
    const float oldRatio = step->field_0x260;
    SetSoMass__FP2SOf(step, physics->field_0xD0 * oldRatio / ratio);
    float gravity[4];
    __builtin_memcpy(gravity, &physics->dvGravity, sizeof(gravity));
    for (float &lane : gravity) lane = lane * ratio * (1.0f / oldRatio);
    __builtin_memcpy(&physics->dvGravity, gravity, sizeof(gravity));
    step->field_0x260 = ratio;
    return physics;
}

// What the constructor chains of the guards and of Murray build inside a new object besides its own table (ConstructGuard, ConstructMurray): the jumper,
// and a guard's direction animation, whose table is a retail one of eight entries. The rest of those chains clears words the factory has cleared.
extern "C" void *InitJumper(void *jumper);
extern "C" void sly2_host_set_vptr_sized(void *object, void *const *retail, int words);
extern "C" void *g_vtableDirAnim[];

extern "C" void sly2_host_construct_guard(void *object) {
    STEPGUARD *guard = static_cast<STEPGUARD *>(object);
    InitJumper(&guard->jumper);
    sly2_host_set_vptr_sized(guard->diranim, g_vtableDirAnim, 16);
}

extern "C" void sly2_host_construct_murray(void *object) {
    constexpr int kJumperInPart = 0x1890 - 0x1850;  // retail's places of the two
    MURRAY *murray = static_cast<MURRAY *>(object);
    static_assert(sizeof(JUMPER) <= sizeof(murray->part1850) - kJumperInPart, "the jumper fits in the bytes of its part");
    InitJumper(murray->part1850 + kJumperInPart);
}
