// SPDX-License-Identifier: AGPL-3.0-or-later
// Controller input from a text file: see input_script.h.

#include "input_script.h"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <map>
#include <sstream>

namespace sly2::host {

using openrac::platform::Button;
using openrac::platform::Pad;
using openrac::platform::Pressure;

bool InputScript::parse(const std::string& text, std::string& error) {
    static const std::map<std::string, Button> buttons = {
        {"select", Button::Select}, {"l3", Button::L3}, {"r3", Button::R3}, {"start", Button::Start}, {"up", Button::Up}, {"right", Button::Right},
        {"down", Button::Down}, {"left", Button::Left}, {"l2", Button::L2}, {"r2", Button::R2}, {"l1", Button::L1}, {"r1", Button::R1},
        {"triangle", Button::Triangle}, {"circle", Button::Circle}, {"cross", Button::Cross}, {"square", Button::Square}};
    static const std::map<std::string, int> changes = {{"place", 3}, {"enter", 1}, {"restart", 1}, {"level", 1}};  // with how many numbers follow
    std::vector<Step> steps;
    std::istringstream lines(text);
    std::string line;
    for (int number = 1; std::getline(lines, line); ++number) {
        std::istringstream words(line.substr(0, line.find('#')));
        std::string word;
        if (!(words >> word)) {
            continue;
        }
        const auto fail = [&](const std::string& reason) {
            error = "line " + std::to_string(number) + ": " + reason;
            return false;
        };
        Step step;
        std::istringstream first(word);
        step.follows = word == "then";
        if (step.follows && steps.empty()) {
            return fail("then needs a line before it");
        }
        if ((!step.follows && (!(first >> step.first) || !first.eof())) || !(words >> step.count)) {
            return fail("expected a time and a duration");
        }
        while (words >> word) {
            if (const auto found = buttons.find(word); found != buttons.end()) {
                step.buttons |= static_cast<std::uint16_t>(found->second);
                continue;
            }
            if (word == "goto") {
                if (!(words >> step.target_x >> step.target_y)) {
                    return fail("goto needs two numbers");
                }
                step.travels = true;
                continue;
            }
            if (word == "await") {
                if (!(words >> step.task) || step.task < 0) {
                    return fail("await needs the number of a task");
                }
                continue;
            }
            if (word == "within") {
                if (!step.travels || !(words >> step.radius)) {
                    return fail("within needs a goto before it and a number after it");
                }
                continue;
            }
            if (const auto change = changes.find(word); change != changes.end()) {
                step.action = word;
                for (int index = 0; index < change->second; ++index) {
                    if (!(words >> step.numbers[static_cast<std::size_t>(index)])) {
                        return fail(word + " needs " + std::to_string(change->second) + (change->second == 1 ? " number" : " numbers"));
                    }
                }
                continue;
            }
            if (word != "stick" && word != "camera") {
                return fail("no button is called " + word);
            }
            int x = -1, y = -1;
            if (!(words >> x >> y) || x < 0 || x > 255 || y < 0 || y > 255) {
                return fail(word + " needs two numbers from 0 to 255");
            }
            (word == "stick" ? step.stick_x : step.camera_x) = x;
            (word == "stick" ? step.stick_y : step.camera_y) = y;
        }
        steps.push_back(step);
    }
    m_steps = std::move(steps);
    return true;
}

bool InputScript::load(const char* path, std::string& error) {
    std::ifstream file(path);
    if (!file) {
        error = "it cannot be read";
        return false;
    }
    std::stringstream text;
    text << file.rdbuf();
    return parse(text.str(), error);
}

Pad InputScript::pad(std::uint64_t read, const Situation& situation) {
    Pad pad;
    pad.connected = true;
    const Step* before = nullptr;
    for (Step& step : m_steps) {
        if (step.follows && !step.started) {
            const bool waits = before->follows && !before->started;
            if (waits || (!before->arrived && read < before->first + before->count)) {
                break;  // the lines after it wait too, or start at a time of their own that a script puts before them
            }
            step.started = true;
            step.first = read;
            if (!step.action.empty() && m_action) {
                m_action(step.action, step.numbers);
            }
        } else if (!step.started && read >= step.first && !step.action.empty()) {
            step.started = true;
            if (m_action) {
                m_action(step.action, step.numbers);
            }
        }
        before = &step;
        if (step.arrived || read < step.first || read - step.first >= step.count) {
            continue;
        }
        if (step.task >= 0 && m_task_opened && m_task_opened(step.task)) {
            step.arrived = true;
            continue;
        }
        if (step.travels && situation.known) {
            const float east = step.target_x - situation.x, north = step.target_y - situation.y;
            const float distance = std::hypot(east, north), ahead = std::hypot(situation.ahead_x, situation.ahead_y);
            if (distance <= step.radius) {
                step.arrived = true;
                continue;
            }
            if (ahead > 0) {
                // the parts of the way that lead ahead and to the right of what the camera sees (up is the third axis)
                const float forward = (east * situation.ahead_x + north * situation.ahead_y) / (distance * ahead);
                const float right = (east * situation.ahead_y - north * situation.ahead_x) / (distance * ahead);
                const auto axis = [](float value) { return static_cast<std::uint8_t>(std::clamp(std::lround(128 + 127 * value), 0L, 255L)); };
                pad.left_x = axis(right);
                pad.left_y = axis(-forward);
            }
        }
        pad.buttons = static_cast<std::uint16_t>(pad.buttons & ~step.buttons);
        for (int bit = 0; bit < 16; ++bit) {
            const Pressure pressure = openrac::platform::pressure_of(static_cast<Button>(1u << bit));
            if ((step.buttons >> bit & 1) != 0 && pressure != Pressure::Count) {
                pad.pressure[static_cast<std::size_t>(pressure)] = 0xFF;
            }
        }
        if (step.stick_x >= 0) {
            pad.left_x = static_cast<std::uint8_t>(step.stick_x);
            pad.left_y = static_cast<std::uint8_t>(step.stick_y);
        }
        if (step.camera_x >= 0) {
            pad.right_x = static_cast<std::uint8_t>(step.camera_x);
            pad.right_y = static_cast<std::uint8_t>(step.camera_y);
        }
    }
    return pad;
}

}  // namespace sly2::host
