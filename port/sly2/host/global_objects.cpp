// SPDX-License-Identifier: AGPL-3.0-or-later
// The game's global objects of a class with a virtual function, built before main.
//
// Retail's C runtime calls the constructors of the globals (its constructor list) before the game's main; the host program calls the
// game's main directly, so those constructors never run and an object keeps zeroed bytes where its vtable pointer belongs. The frame's
// GIF and VIF packet builders are two: CloseFrame calls the virtual EndPrim of them. Each is built in place by the decompilation's own
// constructor. Build this with the staged include directory (it reads the staged gifs.h and vifs.h). Add an object here when a run
// dies calling a virtual function through a null vtable.

#include <new>

#include "gifs.h"
#include "vifs.h"

extern "C" GIFS B_002DEA00;  // the frame's GIF packet builder (0x2DEA00)
extern "C" VIFS g_2dea28;    // the frame's VIF packet builder (0x2DEA28)

namespace {

__attribute__((constructor)) void construct_global_objects() {
    new (&B_002DEA00) GIFS();
    new (&g_2dea28) VIFS();
}

}  // namespace
