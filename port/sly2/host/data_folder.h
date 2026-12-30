// SPDX-License-Identifier: AGPL-3.0-or-later
// Where the saves and the settings are kept when the player names no folder: the place each system gives programs for their data.
#pragma once

#include <cstdlib>
#include <string>

namespace sly2::host {

// Empty when there is no home directory to put them in.
inline std::string default_data_folder() {
    const char *home = std::getenv("HOME");
#if defined(__APPLE__)
    return home == nullptr || *home == 0 ? "" : std::string(home) + "/Library/Application Support/OpenThievius/sly2";
#else
    const char *data = std::getenv("XDG_DATA_HOME");
    if (data != nullptr && *data == '/') return std::string(data) + "/openthievius/sly2";
    return home == nullptr || *home == 0 ? "" : std::string(home) + "/.local/share/openthievius/sly2";
#endif
}

}  // namespace sly2::host
