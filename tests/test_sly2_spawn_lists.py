# SPDX-License-Identifier: AGPL-3.0-or-later
"""The lists a level's options fill on a spawn point, read back by the game's own search. A level is entered at a spawn point that lists the
default id beside its own: when the lists land elsewhere, no spawn is found and the entrance of the level never runs. Needs a sly2-decomp
checkout (the program includes the staged unit) and clang++."""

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
import sly2  # noqa: E402
import stage_sly2  # noqa: E402

UNRESOLVED = ["-Wl,-undefined,dynamic_lookup"] if sys.platform == "darwin" else ["-Wl,--unresolved-symbols=ignore-all"]

PROGRAM = r"""
#include "new_2271f8/PloFindSpawn_file.cpp"
#include <stdio.h>

alignas(16) static char spawn_bytes[sizeof(SPAWN) + 0x100];
static SPAWN *const spawn = (SPAWN *)spawn_bytes;

// the data the rest of the unit names; bytes under the camera's name, as an object of its class would need the whole camera code
#ifdef __APPLE__
#define SYMBOL(name) "_" name
#else
#define SYMBOL(name) name
#endif
alignas(16) char camera_bytes[sizeof(CM)] __asm__(SYMBOL("g_cm"));
CLOCK g_2dded0;
SW g_sw;
u8 g_jobmgr[1], g_mpeg[1];
s32 g_cinitSlotheapPair = 1, g_cinitSlotheapVarb = 1, g_cinitSlotheapFrame = 1, g_cinitSlotheapProc = 1, g_cinitSlotheapSidebag = 1,
    g_cinitSlotheapMethod = 1;
SLOTHEAP g_slotheapPair, g_slotheapVarb, g_slotheapFrame, g_slotheapProc, g_slotheapSidebag, g_slotheapMethod;

// the world of the test holds this one spawn point
extern "C" int CploFindSwObjectsByClass(SW *, int, int, LO *, int, LO **found) {
    found[0] = spawn;
    return 1;
}

int main() {
    spawn->oid = 33697;
    printf("before %d\n", PloFindSpawn(nullptr, 0x189, -1) == spawn);
    func_002289B0((BRK *)(void *)spawn);
    printf("default %d\n", PloFindSpawn(nullptr, 0x189, -1) == spawn);
    for (int id = 1; id <= 4; id++) AddBrkTouchClass((BRK *)(void *)spawn, id);
    printf("listed %d, the fourth %d, one too many %d\n", spawn->coid, PloFindSpawn(nullptr, 3, -1) == spawn, PloFindSpawn(nullptr, 4, -1) == spawn);
    AddBrkTouchObject((BRK *)(void *)spawn, (OID)7, 34528);
    printf("links %d: %d from %d\n", spawn->clink, spawn->alink[0].oidObject, spawn->alink[0].oidSource);
}
"""


def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


@unittest.skipUnless(shutil.which("clang++") and source_checkout(), "needs a sly2-decomp checkout and clang++")
class SpawnLists(unittest.TestCase):
    def test_the_ids_and_links_options_add_are_the_ones_the_search_reads(self):
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            source = source_checkout().resolve()
            classified = sly2.classify_functions(sly2.read_tsv(source / sly2.MANIFEST), sly2.read_tsv(source / sly2.INLINE_FUNCTIONS),
                                                 sly2.read_tsv(source / sly2.BLOCKERS))
            staged = Path(stage_sly2.stage(source, build / "stage", classified)["staged_root"])
            (build / "program.cpp").write_text(PROGRAM)
            command = ["clang++", "-std=c++20", "-w", "-I", str(staged / "include"), "-I", str(staged / "src"), "-I", str(HOST),
                       str(build / "program.cpp"), *UNRESOLVED, "-o", str(build / "program")]
            done = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr[:3000])
            done = subprocess.run([str(build / "program")], capture_output=True, text=True, timeout=20)
            self.assertEqual(done.stdout.split("\n")[:-1],
                             ["before 0", "default 1", "listed 4, the fourth 1, one too many 0", "links 1: 7 from 34528"], done.stderr)


if __name__ == "__main__":
    unittest.main()
