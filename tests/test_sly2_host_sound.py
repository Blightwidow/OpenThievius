# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the host sound module (port/sly2/host/sound_services.cpp)."""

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
#include "sound_services.h"
extern "C" int sceCdSync(int mode) { return mode == 7 ? 5 : 0; }

static int g_calls = 0;
static void Chain(int result, uint64_t argument) {
    g_calls++;
    printf("chain %d %llu\n", result, (unsigned long long)argument);
    if (argument == 1) snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl(0x19, 0, nullptr, Chain, 2);
}

int main(int, char **argv) {
    const char *scenario = argv[1];
    if (!strcmp(scenario, "start_resets")) {
        int volume[2] = {1, 99};
        snd_SendIOPCommandAndWait(9, 8, volume);
        snd_BankLoadByLoc(1, 0);
        snd_StartSoundSystem(3);
        printf("volume %d banks %d flags %u commands %d\n", sly2_host_sound_master_volume(1), sly2_host_sound_banks_loaded(),
               sly2_host_sound_flags(), sly2_host_sound_commands());
    } else if (!strcmp(scenario, "callback_may_send_more")) {
        snd_StartSoundSystem(0);
        snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl(0x19, 0, nullptr, Chain, 1);
        printf("flush %d\n", snd_FlushSoundCommands());
        printf("pending %d\n", sly2_host_sound_callbacks_pending());
        printf("flush %d\n", snd_FlushSoundCommands());
        printf("flush %d calls %d\n", snd_FlushSoundCommands(), g_calls);
    } else if (!strcmp(scenario, "handles")) {
        snd_StartSoundSystem(0);
        int play[6] = {0};
        int first = snd_SendIOPCommandAndWait(0x3B, 24, play), second = snd_SendIOPCommandAndWait(0x3B, 24, play);
        printf("sounds %d %d bank %d %d\n", first, second, snd_BankLoadByLoc(0, 0), snd_BankLoadByLoc(0, 0));
    } else if (!strcmp(scenario, "other")) {
        snd_StartSoundSystem(0);
        printf("returns %d post-message-flush %d cd sync %d\n", snd_GotReturns__Fv(), (snd_PostMessage__Fv(), 0), snd_StreamSafeCdSync(7));
        char big[2000]; memset(big, 1, sizeof big);
        printf("oversized command %d\n", snd_SendIOPCommandAndWait(5, 2000, big));
    }
    return 0;
}
"""

EXPECTED = {
    "start_resets": "volume 1024 banks 0 flags 3 commands 1",
    "callback_may_send_more": "chain 0 1\nflush 1\npending 1\nchain 0 2\nflush 1\nflush 0 calls 2",
    "handles": "sounds 1 2 bank 1 2",
    "other": "returns 1 post-message-flush 0 cd sync 5\noversized command 0",
}


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class SoundModuleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        (cls.build / "program.cpp").write_text(PROGRAM)
        command = ["clang++", "-std=c++20", "-Wno-everything", "-I", str(HOST), str(cls.build / "program.cpp"),
                   str(HOST / "sound_services.cpp"), "-o", str(cls.build / "program")]
        result = subprocess.run(command, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr[:2000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        result = subprocess.run([str(self.build / "program"), name], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_starting_the_sound_system_resets_everything(self):
        self.assertEqual(self.run_scenario("start_resets"), EXPECTED["start_resets"])

    def test_a_callback_that_sends_a_command_is_called_by_the_next_flush(self):
        self.assertEqual(self.run_scenario("callback_may_send_more"), EXPECTED["callback_may_send_more"])

    def test_sounds_and_banks_get_increasing_nonzero_handles(self):
        self.assertEqual(self.run_scenario("handles"), EXPECTED["handles"])

    def test_the_other_calls_and_an_oversized_payload(self):
        self.assertEqual(self.run_scenario("other"), EXPECTED["other"])


if __name__ == "__main__":
    unittest.main()
