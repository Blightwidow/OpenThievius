// SPDX-License-Identifier: AGPL-3.0-or-later
// The world's object search by class id on a host: the walk the boot's first frame needs.
//
// The draft in the decompilation (nonmatching/emitter-font/CploFindSwObjectsByClass.cpp) is written against retail's 4-byte pointers, so it
// cannot be staged for a 64-bit host. This version reads the same lists through the shared LO type: the world keeps one list of objects
// per class id (SW::aslCid, linked through LO::ploNextCid), and a class is the ids from its own up to the first that does not derive
// from it, among the 199 the world has.

#include <unistd.h>

#include <cstring>

#include "lo.h"

extern "C" {
int FIsCidDerivedFrom(int cid, int baseCid);
void **PdlFromSwCid(void *world, int cid);  // the list of a class id: its first member's address
}

namespace {

constexpr int kClassIdCount = 0xC7;
constexpr unsigned kKindMask = 0xFF;
constexpr unsigned kKindAllObjects = 5;
constexpr unsigned kOnlyFlagged = 0x100;
constexpr unsigned kKeepCounting = 0x200;
constexpr int kFlaggedBit = 60;

void Refuse(const char* message) {
    (void)!write(2, message, std::strlen(message));
    _exit(70);
}

}  // namespace

extern "C" int CploFindSwObjectsByClass(void* world, unsigned flags, int cid, void* owner, int max, LO** found) {
    (void)owner;  // kind 5 does not read it
    if (cid == -1) return 0;
    if ((flags & kKindMask) != kKindAllObjects) Refuse("sly2: CploFindSwObjectsByClass: only the whole-world search (kind 5) has host code\n");
    int count = 0;
    for (int index = cid; index < kClassIdCount && FIsCidDerivedFrom(index, cid) != 0; ++index) {
        for (LO* object = static_cast<LO*>(*PdlFromSwCid(world, index)); object != nullptr; object = object->ploNextCid) {
            if ((flags & kOnlyFlagged) != 0 && ((object->grfo >> kFlaggedBit) & 1) == 0) continue;
            if (count < max) found[count] = object;
            ++count;
        }
    }
    if ((flags & kKeepCounting) == 0 && max < count) count = max;
    return count;
}
