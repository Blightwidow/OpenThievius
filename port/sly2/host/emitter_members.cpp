// SPDX-License-Identifier: AGPL-3.0-or-later
// CloneSuv increments "a count shared by an object and its clones" that retail keeps at 0xE4 of the object: that word is the emitter's block pointer
// (EMITTER::pemitb), and the count is the block's first word (EMITB::cref). The decompilation's view of the object (include/suv.h) is a padded struct
// with the pointer at 0xE4, which a host's object does not have there (its XFM base is wider), so the staged CloneSuv asks for the count here.

#include "emitter.h"

// A clone made by PloNew has no block yet (nothing copies the pointer on the console either): retail then increments the word at address 0, which is
// readable and writable memory there. A host counts into a word of its own.
extern "C" int *sly2_host_suv_share_count(void *suv) {
    static int unshared;
    EMITB *block = static_cast<EMITTER *>(suv)->pemitb;
    return block != nullptr ? &block->cref : &unshared;
}
