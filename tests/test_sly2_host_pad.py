# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the host pad services (port/sly2/host/pad_services.cpp, pad_source.cpp)."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"

PROGRAM = r"""
#include <stdio.h>
#include <string.h>
#include "pad_services.h"
#include "pad_source.h"

using openrac::platform::Button;
using openrac::platform::Pad;

static Pad g_pad;
static int g_rumble_small = -1, g_rumble_large = -1;

static void Install() {
    sly2::host::use_platform_pad(
        [](int, int) { return g_pad; },
        [](int, int, bool small_motor, std::uint8_t large_motor) {
            g_rumble_small = small_motor;
            g_rumble_large = large_motor;
        });
}

int main(int argc, char **argv) {
    const char *scenario = argc > 1 ? argv[1] : "";
    uint8_t buffer[64];
    g_pad.connected = true;
    if (!strcmp(scenario, "negotiation")) {
        // the calls and comparisons of StartupJoy, InitJoy and UpdateJoy (src/joy), in the order the game makes them
        printf("init %d\n", scePadInit(0));
        printf("open %d\n", scePadPortOpen(0, 0, buffer));
        printf("state without a source %d\n", func_00243388(0, 0));
        Install();
        printf("state %d\n", func_00243388(0, 0));
        int a = scePadInfoMode(0, 0, 1, 0);
        int b = scePadInfoMode(0, 0, 2, 0);
        printf("mode %d, extended %d, game accepts %d\n", a, b, b > 0 && (b == 4 || b == 7));
        printf("main mode %d\n", scePadSetMainMode(0, 0, 1, 3));
        printf("request state %d\n", scePadGetState(0, 0));
        int count = scePadInfoAct(0, 0, -1, 0);
        int mode = 1, n = 2;
        bool actuators_ok = count == n && scePadInfoAct(0, 0, 0, 1) == mode && scePadInfoAct(0, 0, 0, 2) == n &&
                            scePadInfoAct(0, 0, 0, 3) == 0 && scePadInfoAct(0, 0, 1, 1) == mode &&
                            scePadInfoAct(0, 0, 1, 2) == mode && scePadInfoAct(0, 0, 1, 3) == mode;
        printf("actuators %d, game accepts %d\n", count, actuators_ok);
        uint8_t align[6];
        memset(align, 0xFF, 6);
        for (int i = 0; i < count; i++) align[i] = i;
        printf("align %d\n", scePadSetActAlign(0, 0, align));
        printf("press mode supported %d, entered %d\n", scePadInfoPressMode(0, 0) == mode, scePadEnterPressMode(0, 0));
    } else if (!strcmp(scenario, "read")) {
        scePadPortOpen(0, 0, buffer);
        g_pad.set(Button::Cross, true);
        g_pad.set(Button::L2, true, 0x80);
        g_pad.left_x = 0x20;
        g_pad.right_y = 0xE0;
        Install();
        memset(buffer, 0, sizeof buffer);
        int bytes = scePadRead(0, 0, buffer);
        int held = ((buffer[2] << 8) | buffer[3]) ^ 0xFFFF;
        printf("bytes %d status %02x mode %02x\n", bytes, buffer[0], buffer[1]);
        printf("held %04x\n", held);
        printf("left x %02x, right y %02x\n", buffer[6], buffer[5]);
        printf("pressure cross %02x l2 %02x\n", buffer[8 + 6], buffer[8 + 10]);
        printf("beyond the buffer %02x\n", buffer[32]);
    } else if (!strcmp(scenario, "disconnected")) {
        scePadPortOpen(0, 0, buffer);
        g_pad.connected = false;
        Install();
        printf("state %d read %d mode %d\n", func_00243388(0, 0), scePadRead(0, 0, buffer), scePadInfoMode(0, 0, 1, 0));
    } else if (!strcmp(scenario, "no_other_pad")) {
        Install();
        printf("open %d state %02x read %d\n", scePadPortOpen(1, 0, buffer), func_00243388(1, 0), scePadRead(1, 0, buffer));
        printf("slot 1 open %d\n", scePadPortOpen(0, 1, buffer));
    } else if (!strcmp(scenario, "not_opened")) {
        Install();
        printf("state %02x read %d mode %d\n", func_00243388(0, 0), scePadRead(0, 0, buffer), scePadInfoMode(0, 0, 1, 0));
    } else if (!strcmp(scenario, "no_source")) {
        scePadPortOpen(0, 0, buffer);
        printf("state %d read %d mode %d press %d\n", func_00243388(0, 0), scePadRead(0, 0, buffer),
               scePadInfoMode(0, 0, 1, 0), scePadInfoPressMode(0, 0));
    } else if (!strcmp(scenario, "snapshots")) {
        // an input script counts the snapshots, so only a read of the game may take one
        static int snapshots = 0;
        scePadPortOpen(0, 0, buffer);
        sly2::host::use_platform_pad([](int, int) { ++snapshots; return g_pad; }, nullptr, [](int, int) { return g_pad.connected; });
        printf("state %d mode %d press %d\n", func_00243388(0, 0), scePadInfoMode(0, 0, 1, 0), scePadInfoPressMode(0, 0));
        scePadRead(0, 0, buffer);
        printf("snapshots %d\n", snapshots);
        g_pad.connected = false;
        printf("state without a pad %d\n", func_00243388(0, 0));
    } else if (!strcmp(scenario, "rumble")) {
        scePadPortOpen(0, 0, buffer);
        Install();
        uint8_t strong[6] = {1, 200, 0, 0, 0, 0};
        printf("before align %d\n", scePadSetActDirect(0, 0, strong));
        uint8_t align[6] = {0, 1, 0xFF, 0xFF, 0xFF, 0xFF};
        scePadSetActAlign(0, 0, align);
        printf("after align %d\n", scePadSetActDirect(0, 0, strong));
        printf("small %d large %d\n", g_rumble_small, g_rumble_large);
        uint8_t off[6] = {0, 0, 0, 0, 0, 0};
        scePadSetActDirect(0, 0, off);
        printf("small %d large %d\n", g_rumble_small, g_rumble_large);
    } else if (!strcmp(scenario, "digital_mode")) {
        scePadPortOpen(0, 0, buffer);
        Install();
        printf("set digital %d\n", scePadSetMainMode(0, 0, 0, 3));
        printf("mode %d extended %d index %d\n", scePadInfoMode(0, 0, 1, 0), scePadInfoMode(0, 0, 2, 0), scePadInfoMode(0, 0, 3, 0));
        printf("actuators %d\n", scePadInfoAct(0, 0, -1, 0));
        printf("modes %d: %d %d\n", scePadInfoMode(0, 0, 4, -1), scePadInfoMode(0, 0, 4, 0), scePadInfoMode(0, 0, 4, 1));
        printf("set invalid %d\n", scePadSetMainMode(0, 0, 5, 3));
    } else if (!strcmp(scenario, "reopen_resets")) {
        scePadPortOpen(0, 0, buffer);
        Install();
        scePadSetMainMode(0, 0, 0, 3);
        scePadPortOpen(0, 0, buffer);
        printf("mode after reopening %d\n", scePadInfoMode(0, 0, 1, 0));
    } else if (!strcmp(scenario, "removed")) {
        scePadPortOpen(0, 0, buffer);
        Install();
        printf("state %d\n", func_00243388(0, 0));
        sly2::host::use_platform_pad(nullptr, nullptr);
        printf("state after the source is removed %d\n", func_00243388(0, 0));
    }
    return 0;
}
"""

SCENARIOS = {
    "negotiation": [
        "init 1", "open 1", "state without a source 0", "state 6", "mode 7, extended 7, game accepts 1", "main mode 1",
        "request state 0", "actuators 2, game accepts 1", "align 1", "press mode supported 1, entered 1",
    ],
    "read": ["bytes 32 status 00 mode 79", "held 0041", "left x 20, right y e0", "pressure cross ff l2 80",
             "beyond the buffer 00"],
    "disconnected": ["state 0 read 0 mode 0"],
    "no_other_pad": ["open 0 state 63 read 0", "slot 1 open 0"],
    "not_opened": ["state 63 read 0 mode 0"],
    "no_source": ["state 0 read 0 mode 0 press 0"],
    "snapshots": ["state 6 mode 7 press 1", "snapshots 1", "state without a pad 0"],
    "rumble": ["before align 0", "after align 1", "small 1 large 200", "small 0 large 0"],
    "digital_mode": ["set digital 1", "mode 4 extended 4 index 0", "actuators 0", "modes 2: 4 7", "set invalid 0"],
    "reopen_resets": ["mode after reopening 7"],
    "removed": ["state 6", "state after the source is removed 0"],
}


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class HostPadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        build = Path(cls.directory.name)
        (build / "program.cpp").write_text(PROGRAM)
        command = ["clang++", "-std=c++20", "-Wno-everything", "-I", str(ROOT / "port"), "-I", str(HOST),
                   str(build / "program.cpp"), str(HOST / "pad_services.cpp"), str(HOST / "pad_source.cpp"),
                   str(ROOT / "port" / "platform" / "pad.cpp"), "-o", str(build / "program")]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stderr)
        cls.program = build / "program"

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_scenario(self, name):
        result = subprocess.run([str(self.program), name], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_scenarios(self):
        for name, expected in SCENARIOS.items():
            with self.subTest(scenario=name):
                self.assertEqual(self.run_scenario(name), expected)


if __name__ == "__main__":
    unittest.main()
