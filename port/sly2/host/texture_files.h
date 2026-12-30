// SPDX-License-Identifier: AGPL-3.0-or-later
// The texture pack's PNG files (renderer/texture_pack.h), read and written with SDL.
#pragma once

#include <filesystem>

namespace sly2::host {

// Takes the pack in `pack` and writes the game's textures to `dump`. Either may be null or empty for none.
void use_texture_folders(const char* pack, const char* dump, bool read_ahead = true);

}  // namespace sly2::host
