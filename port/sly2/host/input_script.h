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
//
// `then` in place of the time starts a line when the one before it has ended. `goto X Y` pushes the left stick towards a point of the world
// and ends its line on arrival (within 60 units, or `goto X Y within R`), or when its duration is over:
//
//     4250 600 goto 1200 -350
//     then 5 cross
//
// `await TASK` ends its line as soon as the game has opened that task (or its duration is over):
//
//     then 1500 await 1703
//
// `chase OBJECT` pushes the left stick towards an object of the game, wherever it goes, and `chase guard` towards the nearest guard; near it (`within R`,
// 60 units if not said) the stick rests. When something is in the way it goes sideways for a moment. The line ends when there is no such object. `tap` presses the line's buttons again and again instead of
// holding them:
//
//     then 1200 chase guard within 120 tap square
//
// Five more words change the game instead of the controller, once, when their line starts. They are for looking at a place without playing
// up to it: `place X Y Z` moves the player, `enter VOLUME` moves the player into a volume that starts something, wherever it is by then (one rides
// on a van), `restart TASK` starts again at a task, `level ROW` goes to a level. `advance` moves the player to what an open task waits for (a volume,
// a point to take hold of, what an arrow stands over), and does so again every six seconds while its line lasts, each time to what it tried least.
#pragma once

#include <array>
#include <cstdint>
#include <functional>
#include <string>
#include <vector>

#include "platform/pad.h"

namespace sly2::host {

// Where the player is and which way the camera looks, both on the ground plane, for `goto`.
struct Situation {
    bool known = false;
    float x = 0, y = 0;
    float ahead_x = 0, ahead_y = 0;  // of any length: from the camera to the player
};

class InputScript {
public:
    using Action = std::function<void(const std::string& name, const std::array<float, 3>& numbers)>;

    // False, with the reason, when the text is not a script.
    bool parse(const std::string& text, std::string& error);
    bool load(const char* path, std::string& error);

    // Called for the words that change the game.
    void set_action(Action action) { m_action = std::move(action); }

    // Says whether the game has opened a task, for `await`.
    void set_task_opened(std::function<bool(int task)> opened) { m_task_opened = std::move(opened); }

    // Gives the place of an object, or of the nearest guard for kNearestGuard, for `chase`; false when there is none
    // Of several guards with one number it is the nearest.
    static constexpr int kNearestGuard = -1;
    void set_find(std::function<bool(int object, float& x, float& y)> find) { m_find = std::move(find); }

    // What is held at a read of the controller, counted from 0. A script with `then`, `goto` or a change of the game needs every read in order.
    openrac::platform::Pad pad(std::uint64_t read, const Situation& situation = {});

private:
    struct Step {
        std::uint64_t first = 0, count = 0;
        bool follows = false;  // starts when the line before it ends
        bool started = false;  // `first` holds for a line that follows; its change of the game is made
        bool arrived = false;
        bool travels = false;
        bool chases = false, taps = false;
        int object = kNearestGuard;
        // of a chase: where the player was when it was last seen to move, and at which read; the read a step aside ends at, and which way it goes
        float seen_x = 0, seen_y = 0;
        std::uint64_t seen = 0, aside_until = 0;
        int aside = 1;
        int task = -1;  // what `await` waits for
        float target_x = 0, target_y = 0, radius = 60;
        std::string action;
        std::array<float, 3> numbers{};
        std::uint64_t acted = 0;  // the read of the last `advance`
        std::uint16_t buttons = 0;  // a bit set for each one held
        int stick_x = -1, stick_y = -1, camera_x = -1, camera_y = -1;
    };
    std::vector<Step> m_steps;
    Action m_action;
    std::function<bool(int task)> m_task_opened;
    std::function<bool(int object, float& x, float& y)> m_find;
};

}  // namespace sly2::host
