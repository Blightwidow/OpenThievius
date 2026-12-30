// SPDX-License-Identifier: AGPL-3.0-or-later
// The player's keyboard and gamepads: see player_input.h.

#include "player_input.h"

#include <algorithm>
#include <utility>

namespace sly2::host {

using openrac::platform::Button;
using openrac::platform::kStickCentre;
using openrac::platform::Pad;

namespace {

constexpr std::uint8_t kTriggerThreshold = 0x20;  // of 0xFF: a trigger pulled less far is not held
constexpr std::uint32_t kRumbleMilliseconds = 100;  // renewed each frame, so the motors stop soon after the last update

constexpr std::pair<SDL_GamepadButton, Button> kGamepadButtons[] = {
    {SDL_GAMEPAD_BUTTON_SOUTH, Button::Cross},          {SDL_GAMEPAD_BUTTON_EAST, Button::Circle},
    {SDL_GAMEPAD_BUTTON_WEST, Button::Square},          {SDL_GAMEPAD_BUTTON_NORTH, Button::Triangle},
    {SDL_GAMEPAD_BUTTON_LEFT_SHOULDER, Button::L1},     {SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER, Button::R1},
    {SDL_GAMEPAD_BUTTON_LEFT_STICK, Button::L3},        {SDL_GAMEPAD_BUTTON_RIGHT_STICK, Button::R3},
    {SDL_GAMEPAD_BUTTON_START, Button::Start},          {SDL_GAMEPAD_BUTTON_BACK, Button::Select},
    {SDL_GAMEPAD_BUTTON_DPAD_UP, Button::Up},           {SDL_GAMEPAD_BUTTON_DPAD_DOWN, Button::Down},
    {SDL_GAMEPAD_BUTTON_DPAD_LEFT, Button::Left},       {SDL_GAMEPAD_BUTTON_DPAD_RIGHT, Button::Right},
};

constexpr std::pair<SDL_Scancode, Button> kKeys[] = {
    {SDL_SCANCODE_SPACE, Button::Cross},      {SDL_SCANCODE_E, Button::Circle},
    {SDL_SCANCODE_F, Button::Square},         {SDL_SCANCODE_R, Button::Triangle},
    {SDL_SCANCODE_LSHIFT, Button::L1},        {SDL_SCANCODE_Q, Button::R1},
    {SDL_SCANCODE_1, Button::L2},             {SDL_SCANCODE_3, Button::R2},
    {SDL_SCANCODE_C, Button::L3},             {SDL_SCANCODE_V, Button::R3},
    {SDL_SCANCODE_RETURN, Button::Start},     {SDL_SCANCODE_ESCAPE, Button::Start},
    {SDL_SCANCODE_BACKSPACE, Button::Select}, {SDL_SCANCODE_UP, Button::Up},
    {SDL_SCANCODE_DOWN, Button::Down},        {SDL_SCANCODE_LEFT, Button::Left},
    {SDL_SCANCODE_RIGHT, Button::Right},
};

void apply_trigger(std::int16_t axis, Button button, Pad& pad) {
    const auto pull = static_cast<std::uint8_t>(std::max<int>(axis, 0) >> 7);
    if (pull >= kTriggerThreshold) pad.set(button, true, pull);
}

// Two opposite keys leave the stick where it is.
void apply_stick_keys(const KeysHeld& keys, SDL_Scancode negative, SDL_Scancode positive, std::uint8_t& axis) {
    if (keys[negative] != keys[positive]) axis = keys[positive] ? 0xFF : 0x00;
}

}  // namespace

void apply_gamepad(const GamepadReading& reading, Pad& pad) {
    for (const auto& [from, to] : kGamepadButtons) {
        if (reading.buttons[from]) pad.set(to, true);
    }
    apply_trigger(reading.axes[SDL_GAMEPAD_AXIS_LEFT_TRIGGER], Button::L2, pad);
    apply_trigger(reading.axes[SDL_GAMEPAD_AXIS_RIGHT_TRIGGER], Button::R2, pad);
    pad.left_x = openrac::platform::stick_byte(reading.axes[SDL_GAMEPAD_AXIS_LEFTX]);
    pad.left_y = openrac::platform::stick_byte(reading.axes[SDL_GAMEPAD_AXIS_LEFTY]);
    pad.right_x = openrac::platform::stick_byte(reading.axes[SDL_GAMEPAD_AXIS_RIGHTX]);
    pad.right_y = openrac::platform::stick_byte(reading.axes[SDL_GAMEPAD_AXIS_RIGHTY]);
}

void apply_keyboard(const KeysHeld& keys, Pad& pad) {
    for (const auto& [from, to] : kKeys) {
        if (keys[from]) pad.set(to, true);
    }
    apply_stick_keys(keys, SDL_SCANCODE_A, SDL_SCANCODE_D, pad.left_x);
    apply_stick_keys(keys, SDL_SCANCODE_W, SDL_SCANCODE_S, pad.left_y);
    apply_stick_keys(keys, SDL_SCANCODE_J, SDL_SCANCODE_L, pad.right_x);
    apply_stick_keys(keys, SDL_SCANCODE_I, SDL_SCANCODE_K, pad.right_y);
}

Pad both_pads(const Pad& first, const Pad& second) {
    constexpr int kStickRest = 0x18;  // a stick at rest is not quite in the centre
    const auto pushed = [](std::uint8_t x, std::uint8_t y) {
        return std::max(std::abs(x - kStickCentre), std::abs(y - kStickCentre)) > kStickRest;
    };
    Pad both = first;
    both.connected = first.connected || second.connected;
    both.buttons = static_cast<std::uint16_t>(first.buttons & second.buttons);  // a held button's bit is clear
    for (std::size_t index = 0; index < both.pressure.size(); ++index) both.pressure[index] = std::max(first.pressure[index], second.pressure[index]);
    if (pushed(second.left_x, second.left_y)) both.left_x = second.left_x, both.left_y = second.left_y;
    if (pushed(second.right_x, second.right_y)) both.right_x = second.right_x, both.right_y = second.right_y;
    return both;
}

PlayerInput::~PlayerInput() {
    for (SDL_Gamepad* gamepad : m_gamepads) SDL_CloseGamepad(gamepad);
}

void PlayerInput::release_everything() {
    m_keys.fill(false);
    m_key_held_until.fill(0);
    m_button_held_until.fill(0);
}

void PlayerInput::handle_event(const SDL_Event& event, std::uint64_t now_milliseconds) {
    const auto find = [this](SDL_JoystickID which) {
        return std::find_if(m_gamepads.begin(), m_gamepads.end(), [which](SDL_Gamepad* gamepad) { return SDL_GetGamepadID(gamepad) == which; });
    };
    switch (event.type) {
        case SDL_EVENT_KEY_DOWN:
            // A shortcut of the system is not the game's, and the release of its keys may never come.
            if ((event.key.mod & SDL_KMOD_GUI) != 0) {
                release_everything();
            } else if (!event.key.repeat && event.key.scancode < SDL_SCANCODE_COUNT) {
                m_keys[event.key.scancode] = true;
                m_key_held_until[event.key.scancode] = now_milliseconds + kShortestPressMilliseconds;
            }
            break;
        case SDL_EVENT_KEY_UP:
            if (event.key.scancode < SDL_SCANCODE_COUNT) m_keys[event.key.scancode] = false;
            break;
        case SDL_EVENT_WINDOW_FOCUS_LOST:
            m_focused = false;
            release_everything();
            break;
        case SDL_EVENT_WINDOW_FOCUS_GAINED:
            m_focused = true;
            break;
        case SDL_EVENT_GAMEPAD_ADDED:
            if (SDL_Gamepad* gamepad = SDL_OpenGamepad(event.gdevice.which)) m_gamepads.push_back(gamepad);
            break;
        case SDL_EVENT_GAMEPAD_REMOVED:
            if (const auto gone = find(event.gdevice.which); gone != m_gamepads.end()) {
                if (gone == m_gamepads.begin()) m_button_held_until.fill(0);
                SDL_CloseGamepad(*gone);
                m_gamepads.erase(gone);
            }
            break;
        case SDL_EVENT_GAMEPAD_BUTTON_DOWN:
            if (const auto pressed = find(event.gbutton.which); m_focused && pressed != m_gamepads.end() && event.gbutton.button < SDL_GAMEPAD_BUTTON_COUNT) {
                if (pressed != m_gamepads.begin()) m_button_held_until.fill(0);
                std::rotate(m_gamepads.begin(), pressed, pressed + 1);
                m_button_held_until[event.gbutton.button] = now_milliseconds + kShortestPressMilliseconds;
            }
            break;
        default:
            break;
    }
}

void PlayerInput::update(std::uint64_t now_milliseconds) {
    Pad pad;
    pad.connected = true;
    SDL_Gamepad* gamepad = m_gamepads.empty() ? nullptr : m_gamepads.front();
    if (gamepad != nullptr && m_focused) {
        GamepadReading reading;
        for (std::size_t button = 0; button < reading.buttons.size(); ++button) {
            reading.buttons[button] = SDL_GetGamepadButton(gamepad, static_cast<SDL_GamepadButton>(button)) || now_milliseconds < m_button_held_until[button];
        }
        for (std::size_t axis = 0; axis < reading.axes.size(); ++axis) {
            reading.axes[axis] = SDL_GetGamepadAxis(gamepad, static_cast<SDL_GamepadAxis>(axis));
        }
        apply_gamepad(reading, pad);
    }
    KeysHeld keys = m_keys;
    for (std::size_t key = 0; key < keys.size(); ++key) keys[key] |= now_milliseconds < m_key_held_until[key];
    apply_keyboard(keys, pad);

    bool small_motor = false;
    std::uint8_t large_motor = 0;
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        m_pad = pad;
        small_motor = m_small_motor;
        large_motor = m_large_motor;
    }
    if (gamepad != nullptr) SDL_RumbleGamepad(gamepad, static_cast<Uint16>(large_motor * 257), small_motor ? 0xFFFF : 0, kRumbleMilliseconds);
}

Pad PlayerInput::pad() const {
    std::lock_guard<std::mutex> lock(m_mutex);
    return m_pad;
}

void PlayerInput::set_rumble(bool small_motor, std::uint8_t large_motor) {
    std::lock_guard<std::mutex> lock(m_mutex);
    m_small_motor = small_motor;
    m_large_motor = large_motor;
}

}  // namespace sly2::host
