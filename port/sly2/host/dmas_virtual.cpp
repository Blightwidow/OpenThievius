// SPDX-License-Identifier: AGPL-3.0-or-later
// The virtual function of DMAS (the DMA tag buffer builder) and of VIFS, its derived class, that the matched C declares as a member
// and does not define, so that the host's compiler emits their vtables.
//
// Retail's vtable for DMAS holds a function that does nothing: a buffer that is not a GIFS has no open primitive to close, and
// EndDmaCnt calls this only when the buffer's fEndPrim is set (GIFS sets it and overrides the call). VIFS shares DMAS's vtable in
// retail (its constructor stores 0x2CE488), so its override is the same empty function. GIFS's vtable is gifs_virtual.cpp. Build
// this with the staged include directory (it reads the staged dmas.h and vifs.h).

#include "dmas.h"
#include "vifs.h"

void DMAS::EndPrim(int) {}
void VIFS::EndPrim(int) {}
