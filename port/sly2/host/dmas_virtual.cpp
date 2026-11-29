// SPDX-License-Identifier: AGPL-3.0-or-later
// The one virtual function of DMAS (the DMA tag buffer builder) that the matched C does not define.
//
// Retail's vtable for DMAS holds a function that does nothing: a buffer that is not a GIFS has no open primitive to close, and
// EndDmaCnt calls this only when the buffer's fEndPrim is set (GIFS sets it and overrides the call). The matched C declares
// DMAS::EndPrim in dmas.h and never defines it, so a host build supplies the empty one here. Build it with the staged include
// directory (it reads the staged dmas.h).

#include "dmas.h"

void DMAS::EndPrim(int) {}
