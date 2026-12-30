// SPDX-License-Identifier: AGPL-3.0-or-later
// The port's own settings, which the game's save has no variable for: a text file of `name value` lines. Without a file they last as
// long as the program.
#pragma once

#include <string>

namespace sly2::host {

struct Settings {
    bool camera_reversed = false;  // the right stick turns the camera the other way, left and right only
};

Settings &settings();
void open_settings(const std::string &path);  // reads the file, if there is one, and stores there from now on
bool store_settings();                        // false when the file could not be written

}  // namespace sly2::host
