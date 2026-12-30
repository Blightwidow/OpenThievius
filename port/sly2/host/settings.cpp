// SPDX-License-Identifier: AGPL-3.0-or-later
#include "settings.h"

#include <cstdio>
#include <filesystem>
#include <fstream>

namespace sly2::host {
namespace {
std::string g_path;
}

Settings &settings() {
    static Settings current;
    return current;
}

void open_settings(const std::string &path) {
    g_path = path;
    std::ifstream file(path);
    std::string name;
    int value = 0;
    while (file >> name >> value)
        if (name == "camera_reversed") settings().camera_reversed = value != 0;
}

bool store_settings() {
    if (g_path.empty()) return true;
    std::error_code error;
    std::filesystem::create_directories(std::filesystem::path(g_path).parent_path(), error);
    const std::string written = g_path + ".new";
    {
        std::ofstream file(written);
        file << "camera_reversed " << settings().camera_reversed << "\n";
        if (!file.flush()) return false;
    }
    std::filesystem::rename(written, g_path, error);
    return !error;
}

}  // namespace sly2::host

extern "C" float sly2_host_camera_pan_sign(void) { return sly2::host::settings().camera_reversed ? -1.0f : 1.0f; }
