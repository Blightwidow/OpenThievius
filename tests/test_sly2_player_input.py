# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the player's keyboard and gamepads (port/sly2/host/player_input.cpp), with made-up events and SDL's virtual gamepad."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"

PROGRAM = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "player_input.h"

using openrac::platform::Button;
using openrac::platform::Pad;
using sly2::host::PlayerInput;

static void Key(PlayerInput &input, SDL_Scancode key, bool down, uint64_t now, SDL_Keymod modifiers = 0) {
    SDL_Event event{};
    event.type = down ? SDL_EVENT_KEY_DOWN : SDL_EVENT_KEY_UP;
    event.key.scancode = key;
    event.key.mod = modifiers;
    input.handle_event(event, now);
}
static void Focus(PlayerInput &input, bool gained) {
    SDL_Event event{};
    event.type = gained ? SDL_EVENT_WINDOW_FOCUS_GAINED : SDL_EVENT_WINDOW_FOCUS_LOST;
    input.handle_event(event, 0);
}
static void Events(PlayerInput &input, uint64_t now) {
    for (SDL_Event event; SDL_PollEvent(&event);) input.handle_event(event, now);
}
static SDL_Joystick *Gamepad() {
    SDL_VirtualJoystickDesc description;
    SDL_INIT_INTERFACE(&description);
    description.type = SDL_JOYSTICK_TYPE_GAMEPAD;
    description.naxes = SDL_GAMEPAD_AXIS_COUNT;
    description.nbuttons = SDL_GAMEPAD_BUTTON_COUNT;
    return SDL_OpenJoystick(SDL_AttachVirtualJoystick(&description));
}
static void Show(const Pad &pad) {
    printf("held %04x left %02x %02x right %02x %02x\n", pad.buttons ^ 0xFFFF, pad.left_x, pad.left_y, pad.right_x, pad.right_y);
}

int main(int, char **argv) {
    const char *scenario = argv[1];
    PlayerInput input;
    if (!strcmp(scenario, "keys")) {
        Key(input, SDL_SCANCODE_SPACE, true, 0), Key(input, SDL_SCANCODE_W, true, 0), Key(input, SDL_SCANCODE_L, true, 0);
        input.update(1000);
        Show(input.pad());
    } else if (!strcmp(scenario, "escape")) {
        Key(input, SDL_SCANCODE_ESCAPE, true, 0);
        input.update(0);
        Show(input.pad());
    } else if (!strcmp(scenario, "opposite keys")) {
        Key(input, SDL_SCANCODE_A, true, 0), Key(input, SDL_SCANCODE_D, true, 0);
        input.update(0);
        Show(input.pad());
    } else if (!strcmp(scenario, "tap")) {
        Key(input, SDL_SCANCODE_SPACE, true, 0), Key(input, SDL_SCANCODE_SPACE, false, 1);
        input.update(20);
        Show(input.pad());
        input.update(PlayerInput::kShortestPressMilliseconds);
        Show(input.pad());
    } else if (!strcmp(scenario, "focus")) {
        Key(input, SDL_SCANCODE_SPACE, true, 0);
        Focus(input, false);
        input.update(1);
        Show(input.pad());
    } else if (!strcmp(scenario, "shortcut")) {
        Key(input, SDL_SCANCODE_LSHIFT, true, 0), Key(input, SDL_SCANCODE_3, true, 0, SDL_KMOD_LGUI);
        input.update(1);
        Show(input.pad());
    } else if (!strcmp(scenario, "both pads")) {
        Pad scripted, player;
        scripted.set(Button::Cross, true), scripted.left_x = 0xFF, scripted.right_x = 0xFF;
        player.set(Button::Square, true), player.left_x = 0x00, player.right_x = 0x84;
        Show(sly2::host::both_pads(scripted, player));
    } else {
        SDL_SetHint(SDL_HINT_VIDEO_DRIVER, "dummy");
        SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1");
        if (!SDL_Init(SDL_INIT_GAMEPAD)) return printf("no SDL: %s\n", SDL_GetError()), 1;
        SDL_Joystick *first = Gamepad(), *second = Gamepad();
        Events(input, 0);
        if (!strcmp(scenario, "gamepad")) {
            SDL_SetJoystickVirtualButton(first, SDL_GAMEPAD_BUTTON_SOUTH, true);
            SDL_SetJoystickVirtualAxis(first, SDL_GAMEPAD_AXIS_LEFTX, 32767);
            SDL_SetJoystickVirtualAxis(first, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, 16384);
            Events(input, 0);
            input.update(1000);
            Show(input.pad());
            printf("pressure %02x\n", input.pad().pressure[static_cast<size_t>(openrac::platform::Pressure::R2)]);
        } else if (!strcmp(scenario, "last gamepad")) {
            SDL_SetJoystickVirtualButton(first, SDL_GAMEPAD_BUTTON_SOUTH, true);
            Events(input, 0);
            SDL_SetJoystickVirtualButton(second, SDL_GAMEPAD_BUTTON_WEST, true);
            Events(input, 0);
            input.update(1000);
            Show(input.pad());
        } else if (!strcmp(scenario, "gamepad without focus")) {
            SDL_SetJoystickVirtualButton(first, SDL_GAMEPAD_BUTTON_SOUTH, true);
            Events(input, 0);
            Focus(input, false);
            input.update(1);
            Show(input.pad());
        }
    }
    fflush(stdout);
    _Exit(0);
}
"""


def sdl_flags():
    if not shutil.which("pkg-config"):
        return None
    result = subprocess.run(["pkg-config", "--cflags", "--libs", "sdl3"], capture_output=True, text=True)
    return result.stdout.split() if result.returncode == 0 else None


@unittest.skipUnless(shutil.which("clang++") and sdl_flags(), "needs clang++ and SDL3")
class PlayerInputTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        build = Path(cls.directory.name)
        (build / "program.cpp").write_text(PROGRAM)
        cls.program = build / "program"
        result = subprocess.run(["clang++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "port"), "-I", str(HOST),
                                 str(build / "program.cpp"), str(HOST / "player_input.cpp"), str(ROOT / "port" / "platform" / "pad.cpp"),
                                 *sdl_flags(), "-o", str(cls.program)], capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def output(self, scenario):
        result = subprocess.run([str(self.program), scenario], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout.splitlines()

    def test_keys_hold_buttons_and_push_the_sticks(self):
        self.assertEqual(self.output("keys"), ["held 4000 left 80 00 right ff 80"])

    def test_escape_is_start(self):
        self.assertEqual(self.output("escape"), ["held 0008 left 80 80 right 80 80"])

    def test_opposite_keys_leave_the_stick_in_the_centre(self):
        self.assertEqual(self.output("opposite keys"), ["held 0000 left 80 80 right 80 80"])

    def test_a_quick_tap_lasts_long_enough_to_be_read(self):
        self.assertEqual(self.output("tap"), ["held 4000 left 80 80 right 80 80", "held 0000 left 80 80 right 80 80"])

    def test_losing_the_focus_releases_the_keys(self):
        self.assertEqual(self.output("focus"), ["held 0000 left 80 80 right 80 80"])

    def test_a_system_shortcut_is_not_played(self):
        self.assertEqual(self.output("shortcut"), ["held 0000 left 80 80 right 80 80"])

    def test_the_player_adds_to_a_script_and_takes_its_stick(self):
        self.assertEqual(self.output("both pads"), ["held c000 left 00 80 right ff 80"])

    def test_a_gamepad_holds_the_pad_with_the_pressure_of_its_trigger(self):
        # a joystick's axis goes from -32768 to 32767 where a trigger goes from 0: 16384 is three quarters of the way
        self.assertEqual(self.output("gamepad"), ["held 4200 left ff 80 right 80 80", "pressure bf"])

    def test_the_last_gamepad_pressed_counts(self):
        self.assertEqual(self.output("last gamepad"), ["held 8000 left 80 80 right 80 80"])

    def test_a_gamepad_does_not_play_without_the_focus(self):
        self.assertEqual(self.output("gamepad without focus"), ["held 0000 left 80 80 right 80 80"])


if __name__ == "__main__":
    unittest.main()
