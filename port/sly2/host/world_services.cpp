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
#include "so.h"

extern "C" {
int FIsCidDerivedFrom(int cid, int baseCid);
int FIsBasicDerivedFrom(void *object, int cid);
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

namespace {

constexpr int kChainMax = 64;
constexpr unsigned kKindChildren = 2;
constexpr unsigned kKindParents = 3;
constexpr unsigned kKindSubtree = 1;
constexpr unsigned kKindNearest = 4;

bool Flagged(const LO* object) { return ((object->grfo >> kFlaggedBit) & 1) != 0; }

// the owner and its parents, the first being owner: the position in it plus one is what retail keeps as a depth in each object
struct Chain {
    const LO* member[kChainMax];
    int length = 0;
    explicit Chain(const LO* owner) {
        for (const LO* object = owner; object != nullptr && length < kChainMax; object = object->psoParent) member[length++] = object;
    }
    int DepthOf(const LO* object) const {
        for (int index = 0; index < length; ++index)
            if (member[index] == object) return index + 1;
        return 0;
    }
};

}  // namespace

// kinds: 5 every object of the class, 3 the owner's parents, 1 the owner and what hangs below it, 4 the objects below the nearest of the owner's
// parents they hang from (or all of them when none does), 2 the owner's own children (the owner is an SO).
extern "C" int CploFindSwObjectsByClass(void* world, unsigned flags, int cid, void* owner, int max, LO** found) {
    if (cid == -1) return 0;
    const unsigned kind = flags & kKindMask;
    if (owner == nullptr && kind != kKindAllObjects) return 0;
    int count = 0;
    auto add = [&](LO* object) {
        if (count < max) found[count] = object;
        ++count;
    };
    if (kind == kKindParents) {
        for (LO* object = static_cast<LO*>(owner)->psoParent; object != nullptr; object = object->psoParent)
            if (FIsBasicDerivedFrom(object, cid) != 0 && ((flags & kOnlyFlagged) == 0 || Flagged(object))) add(object);
    } else if (kind == kKindAllObjects || kind == kKindSubtree || kind == kKindNearest) {
        const Chain chain(static_cast<const LO*>(owner));
        int nearest = 0x7FFFFFFF;
        for (int index = cid; index < kClassIdCount && FIsCidDerivedFrom(index, cid) != 0; ++index) {
            for (LO* object = static_cast<LO*>(*PdlFromSwCid(world, index)); object != nullptr; object = object->ploNextCid) {
                if (kind == kKindAllObjects) {
                    if ((flags & kOnlyFlagged) == 0 || Flagged(object)) add(object);
                } else if (kind == kKindSubtree) {
                    for (const LO* ancestor = object; ancestor != nullptr; ancestor = ancestor->psoParent) {
                        const int depth = chain.DepthOf(ancestor);
                        if (depth == 0) continue;
                        if (depth == 1 && ((flags & kOnlyFlagged) == 0 || Flagged(object))) add(object);
                        break;
                    }
                } else {
                    int depth = 0;
                    for (const LO* ancestor = object; ancestor != nullptr; ancestor = ancestor->psoParent) {
                        const int candidate = chain.DepthOf(ancestor);
                        if (candidate != 0 && candidate < nearest) {
                            depth = candidate;
                            break;
                        }
                    }
                    if (depth != 0 && ((flags & kOnlyFlagged) == 0 || Flagged(object))) {
                        nearest = depth;
                        count = 0;
                        add(object);
                    } else if (depth == 0 && nearest == 0x7FFFFFFF && ((flags & kOnlyFlagged) == 0 || Flagged(object))) {
                        add(object);
                    }
                }
            }
        }
    } else if (kind == kKindChildren) {  // here the flag ends the walk at ploChildEnd
        const SO* parent = static_cast<const SO*>(static_cast<LO*>(owner));
        const LO* end = (flags & kOnlyFlagged) != 0 ? parent->ploChildEnd : nullptr;
        for (LO* object = static_cast<LO*>(parent->dlChild.head); object != end; object = object->ploNext)
            if (FIsBasicDerivedFrom(object, cid) != 0) add(object);
    } else {
        Refuse("sly2: CploFindSwObjectsByClass: a kind of search retail does not have\n");
    }
    if ((flags & kKeepCounting) == 0 && max < count) count = max;
    return count;
}
