# SPDX-License-Identifier: AGPL-3.0-or-later
"""The host's answer to the SDK's file calls (port/sly2/host/sdk_services.cpp): the console's ROM version file, and nothing else."""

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
#include "sdk_services.h"
int main() {
    printf("other %d\n", func_00237EA8("host0:file", 1));
    int fd = func_00237EA8("rom0:ROMVER", 1);
    printf("open %d, again %d\n", fd, func_00237EA8("rom0:ROMVER", 1));
    char buffer[20];
    memset(buffer, 'x', sizeof buffer);
    for (int index = 0; index < 18; index++) sceRead(fd, buffer + index, 1);
    printf("text %.14s, then %d %d %d %d\n", buffer, buffer[14], buffer[15], buffer[16], buffer[17]);
    printf("wrong fd %d %d\n", sceRead(99, buffer, 1), sceClose(99));
    printf("close %d, closed again %d, read after close %d\n", sceClose(fd), sceClose(fd), sceRead(fd, buffer, 1));
    return 0;
}
"""


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class RomVersionTest(unittest.TestCase):
    def test_the_rom_version_file_reads_as_text_then_zeros_and_nothing_else_opens(self):
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            (build / "program.cpp").write_text(PROGRAM)
            done = subprocess.run(["clang++", "-std=c++20", "-w", "-I", str(HOST), str(build / "program.cpp"), str(HOST / "sdk_services.cpp"),
                                   "-o", str(build / "program")], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr[:2000])
            result = subprocess.run([str(build / "program")], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            "other -1",
            "open 3, again -1",
            "text 0100JC19940101, then 0 0 0 0",
            "wrong fd -1 -1",
            "close 0, closed again -1, read after close -1",
        ])


if __name__ == "__main__":
    unittest.main()
