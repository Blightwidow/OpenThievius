# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the texture pack's reader thread and cache (port/renderer/texture_pack.cpp), with a stand-in for the PNG reader."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# A "picture" file holds one number: the side of the square picture it stands for, or 0 for a file that cannot be read.
DRIVER = r"""
#include <cstdio>
#include <fstream>
#include <string>
#include "common/crash.h"
#include "renderer/texture_pack.h"
namespace openrac::crash { const char *report(const char *, Kind) { return nullptr; } }
namespace pack = openrac::renderer::texture_pack;
using openrac::renderer::Rgba8Image;

static std::optional<Rgba8Image> load(const std::filesystem::path &file) {
    int side = 0;
    std::ifstream(file) >> side;
    if (side == 0) return std::nullopt;
    return Rgba8Image(side, side);
}

int main(int, char **arguments) {
    const std::string mode = arguments[2];
    pack::Options options;
    options.read_ahead = mode == "ahead";
    options.budget = 16 * 16 * 4 * 2;  // two pictures of side 16
    pack::configure(arguments[1], "", {load, nullptr}, options);
    pack::wait_idle();
    const auto say = [](std::uint64_t hash) {
        const pack::Fetched fetched = pack::fetch(hash);
        puts(fetched.picture ? "ready" : fetched.loading ? "loading" : "none");
    };
    const auto settle = [&](std::uint64_t hash) {
        say(hash);
        pack::wait_idle();
        say(hash);
    };
    if (mode == "ahead") {  // what was read ahead is there at the first asking
        say(1), say(2), say(3);
    } else if (mode == "asked") {
        settle(1), settle(9), settle(4);
    } else {  // a third picture drops the one used longest ago
        settle(1), settle(2);
        say(1);
        settle(3);
        say(1), say(2);
    }
}
"""


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class TexturePackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        build = Path(cls.directory.name)
        (build / "driver.cpp").write_text(DRIVER)
        port = ROOT / "port"
        subprocess.run(["clang++", "-std=c++20", "-O1", "-w", "-pthread", "-I", str(port), "-I", str(port / "common"), str(build / "driver.cpp"),
                        str(port / "renderer" / "texture_pack.cpp"), str(port / "common" / "log.cpp"), str(port / "common" / "env.cpp"), "-o", str(build / "driver")], check=True)
        cls.pack = build / "pack"
        cls.pack.mkdir()
        # hashes 1 to 3: pictures of side 16 (file sizes make 1 and 2 the smallest); 4: one that cannot be read
        for name, text in ((1, "16"), (2, "16 "), (3, "16    "), (4, "0")):
            (cls.pack / f"{name:016x}.png").write_text(text)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def answers(self, mode):
        done = subprocess.run([str(Path(self.directory.name) / "driver"), str(self.pack), mode], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return [line for line in done.stdout.splitlines() if line in ("ready", "loading", "none")]

    def test_reading_ahead_takes_the_smallest_files_until_the_budget_is_full(self):
        self.assertEqual(self.answers("ahead"), ["ready", "ready", "loading"])

    def test_a_picture_is_read_when_first_asked_for(self):
        self.assertEqual(self.answers("asked"), ["loading", "ready", "none", "none", "loading", "none"])

    def test_the_least_recently_used_picture_makes_room(self):
        self.assertEqual(self.answers("full"), ["loading", "ready", "loading", "ready", "ready", "loading", "ready", "ready", "loading"])


if __name__ == "__main__":
    unittest.main()
