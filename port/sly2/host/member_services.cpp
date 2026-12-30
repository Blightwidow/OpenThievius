// SPDX-License-Identifier: AGPL-3.0-or-later
// The MEMBER block of the attachment classes (pzo_hide.h): a second base class of the object (retail +0xE0 for most, +0x100, +0x130, +0x150 or
// +0x190 for others) with its own vtable. Retail's table for it, next to the class's own (D_002D1EA8 for the attach point), holds entries of
// {delta, function}: the function of an entry with a delta is the owner's override and takes the whole object, so a call adds the delta to the
// MEMBER's address; an entry without one is MEMBER's own function. A host compiler's virtual call has no delta, and the offset of the block in a host
// object is not retail's (the base classes are bigger). So a host MEMBER gets a vtable of thunks (one per slot) that read retail's table and the
// block's distance from its owner, both kept with the thunks, and make the call the way retail's code does.
//
// The registry names, for each class, its table, the member's table and the member's place in the host object. sly2_host_set_vptr_sized (the class
// factories' call) hands every table it builds to sly2_host_member_attach, which finishes the member when the class is in the registry.

#include <stdint.h>
#include <stdlib.h>
#include <unistd.h>

#include "types.h"
#include "pzo_hide.h"
#include "crfodb.h"
#include "hbsk.h"
#include "pipe.h"
#include "xfm.h"
#include "po.h"
#include "cm.h"

extern "C" {
extern void *D_002D1B20[], *D_002D1B60[], *D_002D1D00[], *D_002D1EA8[], *D_002D1EE8[], *D_002D2090[], *g_vtableHbsk[], *D_002D2338[], *D_002D2378[];
extern void *D_002D2518[], *D_002D2558[], *D_002D26F8[], *D_002D2738[], *D_002D56B8[], *D_002D56F8[], *D_002D6FA8[], *D_002D6FE8[];
extern void *D_002CB9F8[], *D_002D2938[], *D_002D2978[], *D_002D9D90[], *D_002D9DD0[];
extern const int sly2_host_xfmobject_member;                // button/InitXfmObject_file.cpp, where the class is
struct MEMBER *sly2_host_hnd_member(void *object);          // hnd/InitHnd_file.cpp
void InitXfm(void *);
void InitSo(void *);
void SetAloInteract(void *, int, int);
void SetAloFreezeMode(void *, int);
}

namespace {

void Refuse(const char *message) {
    (void)!write(2, message, __builtin_strlen(message));
    _exit(70);
}

// Retail's table: the entry of slot k has its delta at index 2k and its function at index 2k + 1. The host table keeps a pointer to it three words
// before the first slot (where a compiler's table keeps the offset to the top and the type information), and the owner's distance from the member
// next to it. Nothing of this may live in the member: the levels' options set its words, the one at 0x4 included.
void *const *RetailTable(const MEMBER *self) { return reinterpret_cast<void *const *const *>(*reinterpret_cast<void *const *const *>(self))[-3]; }

long OwnerDelta(const MEMBER *self) { return reinterpret_cast<const intptr_t *>(*reinterpret_cast<void *const *const *>(self))[-2]; }

struct Target {
    void *function;
    void *self;
};

Target Resolve(MEMBER *self, int slot) {
    void *const *retail = RetailTable(self);
    const intptr_t delta = reinterpret_cast<intptr_t>(retail[2 * slot]);
    Target target;
    target.function = retail[2 * slot + 1];
    target.self = delta != 0 ? reinterpret_cast<char *>(self) + OwnerDelta(self) : static_cast<void *>(self);
    return target;
}

int Slot1(MEMBER *self, f32 *range) {
    const Target target = Resolve(self, 1);
    return reinterpret_cast<int (*)(void *, f32 *)>(target.function)(target.self, range);
}
void Slot2(MEMBER *self, void *joint, f32 *param) {
    const Target target = Resolve(self, 2);
    reinterpret_cast<void (*)(void *, void *, f32 *)>(target.function)(target.self, joint, param);
}
void Slot3(MEMBER *self, f32 param, void *joint, void *position, f32 *heading) {
    const Target target = Resolve(self, 3);
    reinterpret_cast<void (*)(void *, f32, void *, void *, f32 *)>(target.function)(target.self, param, joint, position, heading);
}
void Slot4(MEMBER *self, void *joint, f32 *param, void *position, f32 *heading) {
    const Target target = Resolve(self, 4);
    reinterpret_cast<void (*)(void *, void *, f32 *, void *, f32 *)>(target.function)(target.self, joint, param, position, heading);
}
// a point of the target and the normal there: EmitTargetSparkles
void Slot5(MEMBER *self, f32 param, void *position, void *normal) {
    const Target target = Resolve(self, 5);
    reinterpret_cast<void (*)(void *, f32, void *, void *)>(target.function)(target.self, param, position, normal);
}
void *Slot6(MEMBER *self) {
    const Target target = Resolve(self, 6);
    return reinterpret_cast<void *(*)(void *)>(target.function)(target.self);
}

struct Entry {
    void *const *own;     // the class's table (what sly2_host_set_vptr_sized is given)
    void *const *member;  // the member's table
    long offset;          // the member's place in the host object
};

// the member's table directly precedes the class's own, except the lift point and the loot crate, which have the attach point's
const Entry *Registry(int *count) {
    alignas(16) static char layout[0x200];  // any address: the member's distance from it is asked for
    static const Entry entries[] = {
        {D_002D1B60, D_002D1B20, __builtin_offsetof(ATTACHZONE, member)},
        {D_002D1D00, D_002D1EA8, __builtin_offsetof(LIFTPT, attachpt.member)},
        {D_002D1EE8, D_002D1EA8, __builtin_offsetof(ATTACHPT, member)},
        {D_002CB9F8, D_002D1EA8, __builtin_offsetof(CRFODB, member)},
        {D_002D2978, D_002D2938, reinterpret_cast<char *>(sly2_host_hnd_member(layout)) - layout},
        {D_002D9DD0, D_002D9D90, sly2_host_xfmobject_member},
        {g_vtableHbsk, D_002D2090, __builtin_offsetof(HBSK, member)},
        {D_002D2378, D_002D2338, __builtin_offsetof(ATTACHFLAT, member)},
        {D_002D2558, D_002D2518, __builtin_offsetof(ATTACHCYL, member)},
        {D_002D2738, D_002D26F8, __builtin_offsetof(ATTACHCRV, member)},
        {D_002D56F8, D_002D56B8, __builtin_offsetof(PIPE, member)},
        {D_002D6FE8, D_002D6FA8, __builtin_offsetof(CRV13, member)},
    };
    *count = static_cast<int>(sizeof entries / sizeof entries[0]);
    return entries;
}

// one table for each pair: classes that share a member's table keep it at different places
void **HostTableOf(void *const *retail, long ownerDelta) {
    static constexpr int kLimit = 16;
    static void *const *built[kLimit];
    static long deltas[kLimit];
    static void **tables[kLimit];
    static int used = 0;
    for (int index = 0; index < used; ++index)
        if (built[index] == retail && deltas[index] == ownerDelta) return tables[index];
    if (used == kLimit) Refuse("sly2: member vtables: out of host tables\n");
    void **words = static_cast<void **>(calloc(3 + 6, sizeof(void *)));
    words[0] = const_cast<void **>(retail);
    words[1] = reinterpret_cast<void *>(ownerDelta);
    void **table = words + 3;  // slot 1 of retail's table is the host class's first virtual (it has no slot 0)
    table[0] = reinterpret_cast<void *>(&Slot1);
    table[1] = reinterpret_cast<void *>(&Slot2);
    table[2] = reinterpret_cast<void *>(&Slot3);
    table[3] = reinterpret_cast<void *>(&Slot4);
    table[4] = reinterpret_cast<void *>(&Slot5);
    table[5] = reinterpret_cast<void *>(&Slot6);
    built[used] = retail;
    deltas[used] = ownerDelta;
    tables[used++] = table;
    return table;
}

}  // namespace

extern "C" void sly2_host_member_attach(void *object, void *const *own) {
    int count;
    const Entry *entries = Registry(&count);
    for (int index = 0; index < count; ++index) {
        if (entries[index].own != own) continue;
        MEMBER *member = reinterpret_cast<MEMBER *>(static_cast<char *>(object) + entries[index].offset);
        void **table = HostTableOf(entries[index].member, -entries[index].offset);
        *reinterpret_cast<void ***>(member) = table;
        return;
    }
}

// bevy_player_p6_182c70 (0x182C70): start the member; the owner is what slot 6 returns (the object, by the entry's delta).
extern "C" void sly2_host_member_start(MEMBER *member) {
    member->field_0x14 = -1;
    member->field_0x8 = 3.4028235e38f;
    member->field_0x1C = 7;
    void *owner = member->Slot6();
    SetAloFreezeMode(owner, 3);
}

// The constructors of the attachment classes that retail's matched C writes against its own layout (the C files of src/pzo-hide and src/hide).
extern "C" void sly2_host_attach_flat_init(ATTACHFLAT *attach) {
    InitXfm(attach);
    sly2_host_member_start(&attach->member);
}

extern "C" void sly2_host_attach_cyl_init(ATTACHCYL *attach) {
    InitXfm(attach);
    sly2_host_member_start(&attach->member);
}

extern "C" void sly2_host_attach_zone_init(ATTACHZONE *zone) {
    InitXfm(zone);
    sly2_host_member_start(&zone->member);
}

extern "C" void sly2_host_attach_point_init(ATTACHPT *attach) {
    InitXfm(attach);
    sly2_host_member_start(&attach->member);
    attach->member.field_0x10 = 1;
    attach->field_0x110 = 200.0f;
    attach->member.field_0x1C = 0;
}

extern "C" void sly2_host_hbsk_init(HBSK *phbsk) {
    InitSo(phbsk);
    sly2_host_member_start(&phbsk->member);
    phbsk->hbsks = 0;
    phbsk->member.field_0x8 = 300.0f;
    phbsk->fLocked = 1;
    SetAloInteract(phbsk, 0x03FFFFFF, 8);
    SetAloInteract(phbsk, 0x03188001, 0);
}

// Members that a C source of the game sets or reads through a view with retail's offsets.

// ClonePo: a PO's collector record names the PO itself.
extern "C" void sly2_host_po_magnet_self(void *object) {
    PO *ppo = static_cast<PO *>(object);
    ppo->magnet.ppo = ppo;
}

// GetCmPos (the camera's position option): the last row of the camera's matrix.
extern "C" s128 sly2_host_cm_position(void *camera) { return (s128)static_cast<CM *>(camera)->mat.row[3]; }

// func_00259AE8 (0x259AE8, a leaf the decompilation leaves inside its neighbour): an option's getter, whether bit 60 of the object's grfo is set.
extern "C" int func_00259AE8(LO *plo) { return (int)(plo->grfo >> 60) & 1; }

// PmatCm (the camera's matrix option).
extern "C" void *sly2_host_cm_matrix(void *camera) { return &static_cast<CM *>(camera)->mat; }
