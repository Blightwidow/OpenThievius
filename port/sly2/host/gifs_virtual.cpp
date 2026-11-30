// SPDX-License-Identifier: AGPL-3.0-or-later
// The one virtual function of GIFS (the GIF packet builder) that the matched C declares as a member and defines outside the class,
// so that the host's compiler emits GIFS's vtable.
//
// GIFS overrides DMAS::EndPrim; its override is the matched C function EndPrim__4GIFSi, which sly2-decomp defines outside the class
// on purpose (as a member it would make g++ 2.95 emit a second vtable). The host's compiler needs the member to emit the one vtable
// GIFS has, so the member calls the C function. Link it with the unit that defines EndPrim__4GIFSi (gifs/__4GIFS_file.cpp) and
// build it with the staged include directory (it reads the staged gifs.h).

#include "gifs.h"

extern "C" void EndPrim__4GIFSi(GIFS *self, int eop);

void GIFS::EndPrim(int eop) { EndPrim__4GIFSi(this, eop); }
