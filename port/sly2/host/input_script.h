// SPDX-License-Identifier: AGPL-3.0-or-later
// Controller input from a text file, so that play can be repeated and checked without a person. A line holds a time, how long, and what is held:
//
//     # wait for the prompt, then confirm; walk ahead for two seconds while jumping once
//     240 6 cross
//     400 120 stick 128 0
//     430 6 cross
//
// Times count the game's reads of the controller, one for each of its frames, so that a slow machine changes nothing. What is held is any number of
// buttons (select l3 r3 start up right down left l2 r2 l1 r1 triangle circle cross square) and sticks: `stick X Y` the left one and `camera X Y` the
// right one, each 0 to 255 with 128 at rest. Lines may overlap.
#pragma once

#include <cstdint>
#include <string>
#include <vector>

#include "platform/pad.h"

namespace sly2::host {

class InputScript {
public:
    // False, with the reason, when the text is not a script.
    bool parse(const std::string& text, std::string& error);
    bool load(const char* path, std::string& error);

    // What is held at a read of the controller, counted from 0.
    openrac::platform::Pad pad(std::uint64_t read) const;

private:
    struct Step {
        std::uint64_t first = 0, count = 0;
        std::uint16_t buttons = 0;  // a bit set for each one held
        int stick_x = -1, stick_y = -1, camera_x = -1, camera_y = -1;
    };
    std::vector<Step> m_steps;
};

}  // namespace sly2::host
