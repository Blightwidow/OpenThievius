// SPDX-License-Identifier: AGPL-3.0-or-later
// The movie player's entry point on a host, with no decoder behind it yet.
//
// The game plays its queued movies (the publisher logos before the title) through CMpeg::Execute, which drives the SDK's MPEG library
// and the console's picture decoder (the IPU); a host has neither, and sceMpegCreate stops the run. FPlayQueuedMovies (the matched C
// in src/mpeg) already has a way out: it empties the queue and returns 0 when the free memory is too small to decode, and the
// callers go on as if no movie had been queued. This replacement takes that way out every time, so the boot continues to the game
// (host_services in docs/port/SLY2_HOST_BOUNDARY.md lists it). Playing a movie needs a decoder and the MPEG audio path.

#include "cmpeg.h"

extern "C" int FPlayQueuedMovies(CMpeg* pmpeg) {  // the name the callers (ExecuteSwLoadRequest) use; the game's own is the C++ one
    pmpeg->cmovie = 0;
    return 0;
}
