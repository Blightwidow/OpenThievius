# SPDX-License-Identifier: AGPL-3.0-or-later
"""The game's own memory card code, built from the staged decompilation, run against the host card.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp) and clang. It stages the
decompilation, keeps the card units, links them with the host memcard service (port/sly2/host) and
replays the calls the game makes to save, load, list and delete.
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

UNITS = """memcard/McSync.cpp memcard/McOpenFile.c memcard/McClose.c memcard/McErrorFromResult.cpp
memcard/ClassifyMcStart.cpp memcard/ClassifyMcSync.cpp memcard/CheckCardStatus.cpp memcard/GetCardFreeBytes.cpp
memcard/ReadMemcardDirectory.cpp memcard/ConvertMcDirEntry.c memcard/MakeMemcardDirectory.c
memcard/WriteMemcardFile.cpp memcard/McRead.cpp memcard/McWrite.cpp memcard/FindMemcardFile.cpp
memcard-memory/ReadMemcardFile.cpp memcard-memory/DeleteMemcardFile.c""".split()

SAVE_DIRECTORY = "/BASCUS-97316YAOTWTD!"

PROGRAM = r"""
#include <stdio.h>
#include <string.h>
#include "memcard.h"
#include "memcard_services.h"
extern "C" {
char B_002E6500[0x100];
char B_002E6080[0x480];
float g_2ddf0c = 0.0f;
int MakeMemcardDirectory(SAVE *, const char *);
int DeleteMemcardFile(SAVE *, const char *);
int FindMemcardFile(SAVE *, const char *, MCFILEINFO *);
}
int CheckCardStatus(SAVE *);
int GetCardFreeBytes(SAVE *, int *);
int WriteMemcardFile(SAVE *, const char *, void *, int);
int ReadMemcardFile(SAVE *, const char *, void *, int);
int ReadMemcardDirectory(SAVE *, const char *, int, MCFILEINFO *, int *);

#define DIRECTORY "/BASCUS-97316YAOTWTD!"
#define FILE_PATH DIRECTORY "/save0"

int main(int argc, char **argv) {
    static SAVE save;
    memset(&save, 0, sizeof save);
    const char *scenario = argv[1];
    int formatted = strcmp(scenario, "unformatted") != 0;
    if (strcmp(scenario, "small_card") == 0) sly2_host_memcard_set_capacity(16);
    if (strcmp(scenario, "no_card") != 0) sly2_host_memcard_insert(0, 0, argv[2], formatted);
    int err = CheckCardStatus(&save);
    printf("check %d state %d type %d formatted %d free %d\n", err, save.cardState, save.cardType, save.formatted, save.cFree);
    if (err) return 0;
    char data[0x5408];
    for (int i = 0; i < (int)sizeof data; i++) data[i] = (char)(i * 13);
    char back[0x5408];
    memset(back, 0, sizeof back);
    MCFILEINFO info[4];
    int found = -1;
    if (!strcmp(scenario, "save_cycle")) {
        int bytes = -1;
        printf("free bytes %d -> %d\n", GetCardFreeBytes(&save, &bytes), bytes);
        printf("mkdir %d\n", MakeMemcardDirectory(&save, DIRECTORY));
        printf("mkdir again %d\n", MakeMemcardDirectory(&save, DIRECTORY));
        printf("find before %d\n", FindMemcardFile(&save, FILE_PATH, info));
        printf("write %d\n", WriteMemcardFile(&save, FILE_PATH, data, sizeof data));
        printf("find after %d size %d\n", FindMemcardFile(&save, FILE_PATH, info), info[0].size);
        printf("read %d same %d\n", ReadMemcardFile(&save, FILE_PATH, back, sizeof back), memcmp(data, back, sizeof data) == 0);
        printf("read too much %d\n", ReadMemcardFile(&save, FILE_PATH, back, sizeof back + 100));
        printf("read missing %d\n", ReadMemcardFile(&save, DIRECTORY "/save9", back, 4));
        int result = ReadMemcardDirectory(&save, DIRECTORY "/*", 4, info, &found);
        printf("dir %d found %d\n", result, found);
        for (int i = 0; i < found; i++) printf("  %s size %d\n", info[i].name, info[i].size);
        printf("delete %d, again %d\n", DeleteMemcardFile(&save, FILE_PATH), DeleteMemcardFile(&save, FILE_PATH));
    } else if (!strcmp(scenario, "small_card")) {
        printf("mkdir %d\n", MakeMemcardDirectory(&save, DIRECTORY));
        printf("write %d\n", WriteMemcardFile(&save, FILE_PATH, data, sizeof data));
    } else if (!strcmp(scenario, "survives_reinsert")) {
        MakeMemcardDirectory(&save, DIRECTORY);
        printf("write %d\n", WriteMemcardFile(&save, FILE_PATH, data, sizeof data));
        sly2_host_memcard_remove(0, 0);
        printf("check without card %d\n", CheckCardStatus(&save));
        sly2_host_memcard_insert(0, 0, argv[2], 1);
        printf("check again %d\n", CheckCardStatus(&save));
        printf("read %d same %d\n", ReadMemcardFile(&save, FILE_PATH, back, sizeof back), memcmp(data, back, sizeof data) == 0);
    }
    return 0;
}
"""

EXPECTED = {
    "save_cycle": [
        "check 0 state 3 type 2 formatted 1 free 8192",
        "free bytes 0 -> 8388608",
        "mkdir 0",
        "mkdir again 0",
        "find before 14",
        "write 0",
        "find after 0 size 21512",
        "read 0 same 1",
        "read too much 8",
        "read missing 13",
        "dir 0 found 3",
        "  . size 0",
        "  .. size 0",
        "  save0 size 21512",
        "delete 0, again 0",
    ],
    "survives_reinsert": ["check 0 state 3 type 2 formatted 1 free 8192", "write 0", "check without card 11",
                          "check again 0", "read 0 same 1"],
}


def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


@unittest.skipUnless(source_checkout() and shutil.which("clang++") and shutil.which("clang"),
                     "needs a sly2-decomp checkout and clang")
class CardGameCodeTest(unittest.TestCase):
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
        (mini / "src").mkdir(parents=True)
        os.symlink(staged / "include", mini / "include")
        for unit in UNITS:
            (mini / "src" / unit).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(staged / "src" / unit, mini / "src" / unit)
        empty = cls.build / "empty"
        (empty / "src").mkdir(parents=True)
        objects_directory = cls.build / "objects"
        result = link_report.analyse(empty, mini, objects_directory, set())
        assert not result["failed"], result["failed"]
        link_report.write_aliases(str(cls.build / "aliases.c"), result)
        # the program calls FindMemcardFile as C (its callers declare it so) and the game defines it as C++: the one alias the report cannot see
        with open(cls.build / "aliases.c", "a") as handle:
            handle.write('SLY2_ALIAS("FindMemcardFile", "_Z15FindMemcardFileP4SAVEPKcP10MCFILEINFO");\n')
        program = cls.build / "program.cpp"
        program.write_text(PROGRAM)
        include = ["-I", str(staged / "include"), "-I", str(mini / "src"), "-I", str(HOST)]
        steps = [
            ["clang", "-c", "-w", "-x", "c", str(cls.build / "aliases.c"), "-o", str(cls.build / "aliases.o")],
            ["clang++", "-std=c++20", "-w", "-c", *include, str(program), "-o", str(cls.build / "program.o")],
            ["clang++", "-std=c++20", "-w", "-c", *include, str(HOST / "memcard_services.cpp"),
             "-o", str(cls.build / "services.o")],
        ]
        for step in steps:
            done = subprocess.run(step, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr[:2000]
        objects = sorted(str(path) for path in objects_directory.rglob("*.o"))
        done = subprocess.run(["clang++", *objects, str(cls.build / "aliases.o"), str(cls.build / "program.o"),
                               str(cls.build / "services.o"), "-o", str(cls.build / "game_card")],
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:2000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        with tempfile.TemporaryDirectory() as card:
            done = subprocess.run([str(self.build / "game_card"), name, card], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def test_the_game_saves_loads_lists_and_deletes(self):
        self.assertEqual(self.run_scenario("save_cycle"), EXPECTED["save_cycle"])

    def test_a_save_survives_taking_the_card_out_and_putting_it_back(self):
        self.assertEqual(self.run_scenario("survives_reinsert"), EXPECTED["survives_reinsert"])

    def test_the_game_sees_no_card(self):
        self.assertEqual(len(self.run_scenario("no_card")), 1)
        self.assertNotIn("check 0 ", self.run_scenario("no_card")[0])

    def test_an_unformatted_card_is_reported_not_used(self):
        lines = self.run_scenario("unformatted")
        self.assertEqual(len(lines), 1)
        self.assertNotIn("check 0 ", lines[0])

    def test_a_write_that_does_not_fit_fails(self):
        self.assertEqual(self.run_scenario("small_card"),
                         ["check 0 state 3 type 2 formatted 1 free 16", "mkdir 0", "write 1"])


if __name__ == "__main__":
    unittest.main()
