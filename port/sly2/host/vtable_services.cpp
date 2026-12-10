// SPDX-License-Identifier: AGPL-3.0-or-later
// Retail's vtables are data in the game's own format: a table of {delta, function} pairs, one pair per virtual from slot 1 (slot k has its delta at
// index 2k and its function at index 2k + 1), stored by hand in a field at offset 0xC. A host compiler's virtual call reads its own format instead: a
// vptr at the start of the object that points at the functions in slot order. Where the game's code stores a retail table into an object that C++ code
// then calls through a virtual, this makes the host's table from the retail one and stores it in the vptr.

#include <stdlib.h>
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

// The same for a table whose length is known (`words` entries, from its definition): every slot of the class, not the first few.
extern "C" void sly2_host_member_attach(void* object, void* const* own);  // member_services.cpp: the second base of the attachment classes

extern "C" void sly2_host_set_vptr_sized(void* object, void* const* retail, int words);

extern "C" void sly2_host_note_table(void* const* retail, void** host);

namespace {
void SetVptrSized(void* object, void* const* retail, int words) {
    static constexpr int kLimit = 256;
    static void* const* built[kLimit];
    static void** tables[kLimit];
    static int used = 0;
    for (int index = 0; index < used; ++index) {
        if (built[index] == retail) {
            *static_cast<void***>(object) = tables[index] + 2;
            return;
        }
    }
    if (used == kLimit) Refuse("sly2: sly2_host_set_vptr_sized: out of host vtables\n");
    int slots = words / 2 - 1;
    void** table = static_cast<void**>(calloc(2 + slots, sizeof(void*)));
    for (int slot = 1; slot <= slots; ++slot) {
        if (retail[2 * slot] != nullptr) Refuse("sly2: sly2_host_set_vptr_sized: a vtable slot with a this adjustment has no host code\n");
        table[2 + slot - 1] = retail[2 * slot + 1];
    }
    built[used] = retail;
    tables[used++] = table;
    sly2_host_note_table(retail, table);
    *static_cast<void***>(object) = table + 2;
}
}  // namespace

extern "C" void sly2_host_set_vptr_sized(void* object, void* const* retail, int words) {
    SetVptrSized(object, retail, words);
    sly2_host_member_attach(object, retail);
}

// A class factory's new object on a host: zeroed (the factory's own stores of retail's layout then land in zeros).
extern "C" void* sly2_host_object(void* object, unsigned size) {
    __builtin_memset(object, 0, size);
    return object;
}

// The retail table an object's vptr was made from (nullptr for an object whose vptr did not come from SetVptrSized): the class of the object, for the tables
// the staging generates by class (the host offsets of the members retail's offsets name).
namespace {
void* const* g_retailTables[256];
void** g_hostTables[256];
int g_retailTableCount = 0;
}  // namespace

extern "C" void sly2_host_note_table(void* const* retail, void** host) {
    for (int index = 0; index < g_retailTableCount; ++index)
        if (g_retailTables[index] == retail) return;
    if (g_retailTableCount < 256) {
        g_retailTables[g_retailTableCount] = retail;
        g_hostTables[g_retailTableCount++] = host;
    }
}

extern "C" void* const* sly2_host_retail_table(void* object) {
    if (object == nullptr) return nullptr;
    void** vptr = *static_cast<void***>(object);
    for (int index = 0; index < g_retailTableCount; ++index)
        if (g_hostTables[index] + 2 == vptr) return g_retailTables[index];
    return nullptr;
}
