// SPDX-License-Identifier: AGPL-3.0-or-later
// Controller input from a text file: see input_script.h.

#include "input_script.h"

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
        if (!(first >> step.first) || !first.eof() || !(words >> step.count)) {
            return fail("expected a time and a duration");
        }
        while (words >> word) {
            if (const auto found = buttons.find(word); found != buttons.end()) {
                step.buttons |= static_cast<std::uint16_t>(found->second);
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

Pad InputScript::pad(std::uint64_t read) const {
    Pad pad;
    pad.connected = true;
    for (const Step& step : m_steps) {
        if (read < step.first || read - step.first >= step.count) {
            continue;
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
