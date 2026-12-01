// SPDX-License-Identifier: AGPL-3.0-or-later
// The game's constructor list, run before its main.
//
// Retail's C runtime calls the list (D_002C85C0: a count, then that many thunks) from the last entry to the first before `main`; each
// thunk builds one source file's globals (slot heaps, static buffers, objects with a vtable). The host program calls the game's
// main directly, so it runs the list itself, in the same order (config/us/constructor_list.tsv of sly2-decomp says what each entry does).
//
// Entry 179 is skipped: its source writes that static initialiser as the globals' own C++ initialisers, so the host's own static
// initialisation already runs it, and the list's thunk has no function (a call would find none).

extern "C" void *D_002C85C0[];

namespace {

constexpr unsigned long kEntryWithoutFunction = 179;

}  // namespace

// Call on the game's thread before its main, once the host services (kernel, memory, DMA regions) are up.
extern "C" void sly2_host_run_global_constructors(void) {
    for (unsigned long index = reinterpret_cast<unsigned long>(D_002C85C0[0]); index >= 1; --index) {
        if (index == kEntryWithoutFunction) continue;
        reinterpret_cast<void (*)(void)>(D_002C85C0[index])();
    }
}
