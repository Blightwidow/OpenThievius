# SPDX-License-Identifier: AGPL-3.0-or-later
"""The game's own sound library wrappers, built from the staged decompilation, run against the host sound module.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp) and clang. The wrappers (snd_PlaySoundVolPanPMPB,
snd_SetMasterVolume, ...) are the game's; the transport under them is the host's (port/sly2/host/sound_services.cpp).
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"
sys.path.insert(0, str(ROOT / "port" / "tools"))

import link_report  # noqa: E402
import sly2  # noqa: E402
import stage_sly2  # noqa: E402

PROGRAM = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "sound_services.h"

extern "C" {
void snd_SetMasterVolume(int, int);
int snd_GetMasterVolume(int);
void snd_SetPlaybackMode(int);
void snd_PlaySoundVolPanPMPB(int, int, int, int, int, int);
void snd_StopSound(int);
void snd_PauseSound(int);
void snd_ContinueSound(int);
void snd_PauseAllSoundsInGroup(int);
void snd_ContinueAllSoundsInGroup(int);
void snd_StopAllStreams(void);
void snd_AutoVol(int, int, int, int);
int snd_UnloadBank(int);
void snd_ResolveBankXREFS(void);
void snd_SoundIsStillPlaying_CB(int, void (*)(int, uint64_t), uint64_t);
void snd_InitMovieSound(int, int, int, int, int);
void snd_ResetMovieSound(void);
void snd_CloseMovieSound(void);
int snd_StreamSafeCheckCDIdle(int);
int sceCdSync(int) { return 0; }
}

static char log[1024];
static void Observe(void *, int command, const void *payload, int size, int result) {
    char line[96];
    int first = size >= 4 ? *static_cast<const int *>(payload) : -1;
    snprintf(line, sizeof line, "%x/%d/%d=%d ", command, size, first, result);
    strncat(log, line, sizeof log - strlen(log) - 1);
}

static void Polled(int result, uint64_t argument) { printf("polled %d argument %llu\n", result, (unsigned long long)argument); }

int main(int, char **argv) {
    const char *scenario = argv[1];
    sly2_host_sound_set_observer(Observe, nullptr);
    snd_StartSoundSystem(2);
    log[0] = 0;
    if (!strcmp(scenario, "volume")) {
        printf("start %d\n", snd_GetMasterVolume(3));
        snd_SetMasterVolume(3, 0x200);
        printf("set %d other group %d\n", snd_GetMasterVolume(3), snd_GetMasterVolume(4));
        snd_SetPlaybackMode(2);
        printf("mode %d\n", sly2_host_sound_playback_mode());
    } else if (!strcmp(scenario, "sounds")) {
        snd_PlaySoundVolPanPMPB(10, 20, 30, 40, 50, 60);
        snd_PlaySoundVolPanPMPB(11, 21, 31, 41, 51, 61);
        snd_StopSound(7);
        snd_PauseSound(8);
        snd_ContinueSound(9);
        snd_PauseAllSoundsInGroup(2);
        snd_ContinueAllSoundsInGroup(2);
        snd_StopAllStreams();
        snd_AutoVol(1, 2, 3, 4);
        printf("started %d\n", sly2_host_sound_sounds_started());
        printf("%s\n", log);
    } else if (!strcmp(scenario, "callback")) {
        snd_SoundIsStillPlaying_CB(5, Polled, 77);
        printf("pending %d, not called yet\n", sly2_host_sound_callbacks_pending());
        printf("flush %d\n", snd_FlushSoundCommands());
        printf("flush again %d\n", snd_FlushSoundCommands());
    } else if (!strcmp(scenario, "movie_and_banks")) {
        snd_InitMovieSound(1, 2, 3, 4, 5);
        snd_ResetMovieSound();
        snd_CloseMovieSound();
        snd_ResolveBankXREFS();
        int bank = snd_BankLoadByLoc(100, 0);
        printf("bank %d loaded %d\n", bank, sly2_host_sound_banks_loaded());
        snd_UnloadBank(bank);
        printf("unloaded, loaded %d\n", sly2_host_sound_banks_loaded());
        printf("%s\n", log);
        printf("cd idle %d\n", snd_StreamSafeCheckCDIdle(1));
    }
    printf("flags %u\n", sly2_host_sound_flags());
    return 0;
}
"""

EXPECTED = {
    "volume": ["start 1024", "set 512 other group 1024", "mode 2", "flags 2"],
    "sounds": ["started 2",
               "3b/24/10=1 3b/24/11=2 15/4/7=0 13/4/8=0 14/4/9=0 16/4/2=0 17/4/2=0 18/0/-1=0 22/16/1=0 ", "flags 2"],
    "callback": ["pending 1, not called yet", "polled 0 argument 77", "flush 1", "flush again 0", "flags 2"],
    "movie_and_banks": ["bank 1 loaded 1", "unloaded, loaded 0",
                        "3e/20/1=0 3d/0/-1=0 3c/0/-1=0 8/0/-1=0 3/8/100=0 6/4/1=0 ", "cd idle 0", "flags 2"],
}


def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


@unittest.skipUnless(source_checkout() and shutil.which("clang++") and shutil.which("clang"),
                     "needs a sly2-decomp checkout and clang")
class SoundGameCodeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        source = source_checkout().resolve()
        classified = sly2.classify_functions(sly2.read_tsv(source / sly2.MANIFEST),
                                             sly2.read_tsv(source / sly2.INLINE_FUNCTIONS),
                                             sly2.read_tsv(source / sly2.BLOCKERS))
        report = stage_sly2.stage(source, cls.build / "stage", classified)
        staged = Path(report["staged_root"])
        mini = cls.build / "mini"
        (mini / "src" / "sdk").mkdir(parents=True)
        os.symlink(staged / "include", mini / "include")
        left_out = set(report["left_out"])
        cls.wrappers = sorted(path.name for path in (staged / "src" / "sdk").iterdir()
                              if (path.name.startswith("snd_") or path.name in WRAPPER_FUNCTIONS)
                              # the SDK's own batch sender reads SDK data; the host service replaces the whole batch
                              and not path.name.startswith("snd_SendCurrentBatch"))
        for name in cls.wrappers:
            shutil.copy(staged / "src" / "sdk" / name, mini / "src" / "sdk" / name)
        empty = cls.build / "empty"
        (empty / "src").mkdir(parents=True)
        result = link_report.analyse(empty, mini, cls.build / "objects", left_out)
        assert not result["failed"], result["failed"]
        link_report.write_aliases(str(cls.build / "aliases.c"), result)
        (cls.build / "program.cpp").write_text(PROGRAM)
        include = ["-I", str(staged / "include"), "-I", str(HOST)]
        steps = [
            ["clang", "-c", "-w", "-x", "c", str(cls.build / "aliases.c"), "-o", str(cls.build / "aliases.o")],
            ["clang++", "-std=c++20", "-w", "-c", *include, str(cls.build / "program.cpp"), "-o", str(cls.build / "program.o")],
            ["clang++", "-std=c++20", "-w", "-c", *include, str(HOST / "sound_services.cpp"), "-o", str(cls.build / "services.o")],
        ]
        for step in steps:
            done = subprocess.run(step, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr[:2000]
        objects = sorted(str(path) for path in (cls.build / "objects").rglob("*.o"))
        done = subprocess.run(["clang++", *objects, str(cls.build / "aliases.o"), str(cls.build / "program.o"),
                               str(cls.build / "services.o"), "-o", str(cls.build / "game_sound")], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:3000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        done = subprocess.run([str(self.build / "game_sound"), name], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def test_the_master_volume_and_the_playback_mode(self):
        self.assertEqual(self.run_scenario("volume"), EXPECTED["volume"])

    def test_each_wrapper_sends_its_command(self):
        self.assertEqual(self.run_scenario("sounds"), EXPECTED["sounds"])

    def test_a_callback_is_called_by_the_next_flush_with_the_result(self):
        self.assertEqual(self.run_scenario("callback"), EXPECTED["callback"])

    def test_movie_sound_and_banks(self):
        self.assertEqual(self.run_scenario("movie_and_banks"), EXPECTED["movie_and_banks"])


# the wrappers the game names by address (src/sdk/fun_*.cpp) that only pack a command (not fun_00232500, which calls
# func_00232520 while that unit names its function snd_SendIOPCommand21: the decompilation's own naming)
WRAPPER_FUNCTIONS = {"fun_002322a0.cpp", "fun_002322f0.cpp", "fun_00232320.cpp", "fun_00232520.cpp",
                     "fun_00232fc0.cpp", "fun_00232fe8.cpp", "fun_00233018.cpp"}

if __name__ == "__main__":
    unittest.main()
