// SPDX-License-Identifier: AGPL-3.0-or-later
// Retail's vtables are data in the game's own format: a table of {delta, function} pairs, one pair per virtual from slot 1 (slot k has its delta at
// index 2k and its function at index 2k + 1), stored by hand in a field at offset 0xC. A host compiler's virtual call reads its own format instead: a
// vptr at the start of the object that points at the functions in slot order. Where the game's code stores a retail table into an object that C++ code
// then calls through a virtual, this makes the host's table from the retail one and stores it in the vptr.

#include <unistd.h>

#include "vtable_services.h"

namespace {

constexpr int kSlotsCopied = 8;
constexpr int kHostVtableWords = 2 + kSlotsCopied;  // offset to top and type info, then the functions
constexpr int kHostVtableLimit = 32;

void Refuse(const char* message) {
    (void)!write(2, message, __builtin_strlen(message));
    _exit(70);
}

}  // namespace

extern "C" void sly2_host_set_vptr(void* object, void* const* retail) {
    static void* tables[kHostVtableLimit][kHostVtableWords];
    static int used = 0;
    static void* const* built[kHostVtableLimit];
    for (int index = 0; index < used; ++index) {
        if (built[index] == retail) {
            *static_cast<void***>(object) = tables[index] + 2;
            return;
        }
    }
    if (used == kHostVtableLimit) Refuse("sly2: sly2_host_set_vptr: out of host vtables\n");
    void** table = tables[used];
    for (int slot = 1; slot <= kSlotsCopied; ++slot) {
        if (retail[2 * slot] != nullptr) Refuse("sly2: sly2_host_set_vptr: a vtable slot with a this adjustment has no host code\n");
        table[2 + slot - 1] = retail[2 * slot + 1];
    }
    built[used++] = retail;
    *static_cast<void***>(object) = table + 2;
}
