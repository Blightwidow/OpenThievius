// SPDX-License-Identifier: AGPL-3.0-or-later
// The player's keyboard and gamepads as the one DualShock 2 the game reads (platform/pad.h).
//
// The keyboard and a gamepad hold the pad together. Of several gamepads the last one with a button pressed counts. Keys go by
// their place on the keyboard, whatever the layout (the names below are those of a US keyboard):
//
//   left stick  W A S D        right stick  I J K L        directions  the arrows
//   Cross Space, Square F, Circle E, Triangle R, L1 left Shift, R1 Q, L2 1, R2 3, L3 C, R3 V, Start Return or Escape, Select Backspace
//
// Gamepad buttons go by their place too: the lowest of the four face buttons is Cross.

#pragma once

#include <SDL3/SDL.h>

#include <array>
#include <cstdint>
#include <mutex>
#include <vector>

#include "platform/pad.h"

namespace sly2::host {

// A gamepad as SDL reports it, by SDL's numbers.
struct GamepadReading {
    std::array<bool, SDL_GAMEPAD_BUTTON_COUNT> buttons{};
    std::array<std::int16_t, SDL_GAMEPAD_AXIS_COUNT> axes{};
};

using KeysHeld = std::array<bool, SDL_SCANCODE_COUNT>;

void apply_gamepad(const GamepadReading& reading, openrac::platform::Pad& pad);
void apply_keyboard(const KeysHeld& keys, openrac::platform::Pad& pad);

// What either pad holds; a stick that `second` pushes counts before the one of `first`.
openrac::platform::Pad both_pads(const openrac::platform::Pad& first, const openrac::platform::Pad& second);

// handle_event and update belong to the thread that reads SDL's events; pad and set_rumble may be called from any other.
class PlayerInput {
public:
    // A press lasts at least this long for the game, so that a quick tap between two of its reads is not lost.
    static constexpr std::uint64_t kShortestPressMilliseconds = 80;

    PlayerInput() = default;
    ~PlayerInput();
    PlayerInput(const PlayerInput&) = delete;
    PlayerInput& operator=(const PlayerInput&) = delete;

    void handle_event(const SDL_Event& event, std::uint64_t now_milliseconds);
    // Once a frame, after the events: reads the gamepad, makes the pad and runs the motors.
    void update(std::uint64_t now_milliseconds);

    openrac::platform::Pad pad() const;
    void set_rumble(bool small_motor, std::uint8_t large_motor);

private:
    void release_everything();

    std::vector<SDL_Gamepad*> m_gamepads;  // the one that counts comes first
    KeysHeld m_keys{};
    std::array<std::uint64_t, SDL_SCANCODE_COUNT> m_key_held_until{};
    std::array<std::uint64_t, SDL_GAMEPAD_BUTTON_COUNT> m_button_held_until{};
    bool m_focused = true;

    mutable std::mutex m_mutex;  // guards what follows
    openrac::platform::Pad m_pad{.connected = true};
    bool m_small_motor = false;
    std::uint8_t m_large_motor = 0;
};

}  // namespace sly2::host
