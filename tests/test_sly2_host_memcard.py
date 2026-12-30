# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the host memory card services (port/sly2/host/memcard_services.cpp)."""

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
#include <stdint.h>
#include <unistd.h>
#include <string>
#include "memcard_services.h"

static const char *kDir = "/BASCUS-97316YAOTWTD!";

// What the game's FinishMemoryCardCall does after a start call: the start must be 0, then sceMcSync gives the command and result.
static int Sync(int start, int *command = nullptr) {
    if (start != 0) return 1000 + start;
    int sync[2] = {-99, -99};
    int status = sceMcSync(0, &sync[0], &sync[1]);
    if (status != 1) return 2000 + status;
    if (command) *command = sync[0];
    return sync[1];
}

static int WriteFile(const char *path, const void *data, int size) {
    int fd = Sync(sceMcOpen(0, 0, path, 0x202));
    if (fd < 0) return fd;
    int written = Sync(sceMcWrite(fd, data, size));
    Sync(sceMcClose(fd));
    return written;
}

static uint16_t U16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static int32_t S32(const uint8_t *p) { int32_t v; memcpy(&v, p, 4); return v; }

int main(int argc, char **argv) {
    const char *scenario = argc > 1 ? argv[1] : "";
    const char *card = argc > 2 ? argv[2] : "";
    char path[256];
    if (!strcmp(scenario, "no_card")) {
        int command = 0;
        printf("info %d command %d\n", Sync(sceMcGetInfo(0, 0, nullptr, nullptr, nullptr), &command), command);
        printf("open %d\n", Sync(sceMcOpen(0, 0, "/x", 1)));
        printf("start with no command pending: sync %d\n", sceMcSync(0, nullptr, nullptr));
    } else if (!strcmp(scenario, "entry_space")) {
        int command = 0;
        printf("no card %d\n", Sync(sceMcGetEntSpace(0, 0, "/")));
        sly2_host_memcard_insert(0, 0, card, 1);
        int space = Sync(sceMcGetEntSpace(0, 0, "/"), &command);
        printf("root %d command %d\n", space, command);
        printf("missing directory %d\n", Sync(sceMcGetEntSpace(0, 0, "/nothing")));
    } else if (!strcmp(scenario, "info")) {
        sly2_host_memcard_insert(0, 0, card, 1);
        int type = 0, free_clusters = 0, formatted = 0;
        int command = 0;
        int result = Sync(sceMcGetInfo(0, 0, &type, &free_clusters, &formatted), &command);
        printf("result %d command %d type %d free %d formatted %d\n", result, command, type, free_clusters, formatted);
        Sync(sceMcMkdir(0, 0, kDir));
        snprintf(path, sizeof path, "%s/save0", kDir);
        char data[3000]; memset(data, 'x', sizeof data);
        WriteFile(path, data, sizeof data);
        Sync(sceMcGetInfo(0, 0, &type, &free_clusters, &formatted));
        printf("free after a 3000-byte file and a directory %d\n", free_clusters);
    } else if (!strcmp(scenario, "unformatted")) {
        sly2_host_memcard_insert(0, 0, card, 0);
        int type = 0, free_clusters = 0, formatted = 1;
        printf("info %d formatted %d\n", Sync(sceMcGetInfo(0, 0, &type, &free_clusters, &formatted)), formatted);
        printf("open %d mkdir %d dir %d\n", Sync(sceMcOpen(0, 0, "/x", 0x202)), Sync(sceMcMkdir(0, 0, kDir)),
               Sync(sceMcGetDir(0, 0, "/*", 0, -1, nullptr)));
        int command = 0;
        printf("format %d command %d\n", Sync(sceMcFormat(0, 0), &command), command);
        printf("info %d formatted %d\n", Sync(sceMcGetInfo(0, 0, &type, &free_clusters, &formatted)), formatted);
    } else if (!strcmp(scenario, "file_roundtrip")) {
        sly2_host_memcard_insert(0, 0, card, 1);
        printf("mkdir %d\n", Sync(sceMcMkdir(0, 0, kDir)));
        snprintf(path, sizeof path, "%s/save0", kDir);
        int command = 0;
        int fd = Sync(sceMcOpen(0, 0, path, 0x202), &command);
        printf("open fd %d command %d\n", fd, command);
        printf("read from a write-only handle %d\n", Sync(sceMcRead(fd, path, 4)));
        printf("write %d\n", Sync(sceMcWrite(fd, "hello", 5), &command));
        printf("write command %d\n", command);
        printf("close %d\n", Sync(sceMcClose(fd), &command));
        printf("close command %d\n", command);
        fd = Sync(sceMcOpen(0, 0, path, 1));
        char buffer[16] = {0};
        printf("write to a read-only handle %d\n", Sync(sceMcWrite(fd, "no", 2)));
        printf("read %d '%s'\n", Sync(sceMcRead(fd, buffer, 10), &command), buffer);
        printf("read command %d\n", command);
        printf("read at the end %d\n", Sync(sceMcRead(fd, buffer, 10)));
        Sync(sceMcClose(fd));
        fd = Sync(sceMcOpen(0, 0, path, 0x202));
        Sync(sceMcWrite(fd, "J", 1));
        Sync(sceMcClose(fd));
        fd = Sync(sceMcOpen(0, 0, path, 1));
        memset(buffer, 0, sizeof buffer);
        Sync(sceMcRead(fd, buffer, 10));
        printf("overwritten from the start, size kept: '%s'\n", buffer);
        Sync(sceMcClose(fd));
        fd = Sync(sceMcOpen(0, 0, path, 0x603));
        memset(buffer, 0, sizeof buffer);
        printf("truncated read %d\n", Sync(sceMcRead(fd, buffer, 10)) );
    } else if (!strcmp(scenario, "not_found_and_exists")) {
        sly2_host_memcard_insert(0, 0, card, 1);
        printf("open missing %d\n", Sync(sceMcOpen(0, 0, "/nothing", 1)));
        printf("create with no parent %d\n", Sync(sceMcOpen(0, 0, "/no/dir/file", 0x202)));
        printf("mkdir %d, again %d\n", Sync(sceMcMkdir(0, 0, kDir)), Sync(sceMcMkdir(0, 0, kDir)));
        printf("delete missing %d\n", Sync(sceMcDelete(0, 0, "/nothing")));
        snprintf(path, sizeof path, "%s/f", kDir);
        WriteFile(path, "a", 1);
        printf("delete a directory with a file %d\n", Sync(sceMcDelete(0, 0, kDir)));
        printf("open a directory %d\n", Sync(sceMcOpen(0, 0, kDir, 1)));
        printf("delete the file %d, then the directory %d\n", Sync(sceMcDelete(0, 0, path)), Sync(sceMcDelete(0, 0, kDir)));
        printf("close a handle that is not open %d\n", Sync(sceMcClose(2)));
    } else if (!strcmp(scenario, "fd_limit")) {
        sly2_host_memcard_insert(0, 0, card, 1);
        int a = Sync(sceMcOpen(0, 0, "/a", 0x202)), b = Sync(sceMcOpen(0, 0, "/b", 0x202)), c = Sync(sceMcOpen(0, 0, "/c", 0x202));
        printf("handles %d %d %d, fourth %d\n", a, b, c, Sync(sceMcOpen(0, 0, "/d", 0x202)));
        Sync(sceMcClose(b));
        printf("reused %d\n", Sync(sceMcOpen(0, 0, "/d", 0x202)));
    } else if (!strcmp(scenario, "busy_and_sync")) {
        sly2_host_memcard_insert(0, 0, card, 1);
        printf("first start %d\n", sceMcGetInfo(0, 0, nullptr, nullptr, nullptr));
        printf("second start while one is pending %d\n", sceMcGetInfo(0, 0, nullptr, nullptr, nullptr));
        printf("sync %d\n", sceMcSync(0, nullptr, nullptr));
        printf("sync again %d\n", sceMcSync(0, nullptr, nullptr));
        printf("bad port %d\n", sceMcGetInfo(7, 0, nullptr, nullptr, nullptr));
    } else if (!strcmp(scenario, "full_card")) {
        sly2_host_memcard_set_capacity(4);
        sly2_host_memcard_insert(0, 0, card, 1);
        printf("mkdir %d\n", Sync(sceMcMkdir(0, 0, "/d")));
        int a = Sync(sceMcOpen(0, 0, "/d/a", 0x202)); Sync(sceMcClose(a));
        int b = Sync(sceMcOpen(0, 0, "/d/b", 0x202)); Sync(sceMcClose(b));
        int c = Sync(sceMcOpen(0, 0, "/d/c", 0x202)); Sync(sceMcClose(c));
        printf("files %d %d %d\n", a, b, c);
        printf("one too many %d, directory %d\n", Sync(sceMcOpen(0, 0, "/d/e", 0x202)), Sync(sceMcMkdir(0, 0, "/e")));
        char big[2048]; memset(big, 1, sizeof big);
        int fd = Sync(sceMcOpen(0, 0, "/d/a", 0x2));
        printf("growing a file past the end %d\n", Sync(sceMcWrite(fd, big, sizeof big)));
        printf("one cluster fits %d\n", Sync(sceMcWrite(fd, big, 1000)));
    } else if (!strcmp(scenario, "directory_listing")) {
        sly2_host_memcard_insert(0, 0, card, 1);
        Sync(sceMcMkdir(0, 0, kDir));
        char big[3000]; memset(big, 'x', sizeof big);
        snprintf(path, sizeof path, "%s/icon.sys", kDir); WriteFile(path, "0123456789", 10);
        snprintf(path, sizeof path, "%s/save1", kDir); WriteFile(path, "b", 1);
        snprintf(path, sizeof path, "%s/save0", kDir); WriteFile(path, big, sizeof big);
        snprintf(path, sizeof path, "%s/*", kDir);
        printf("count only %d\n", Sync(sceMcGetDir(0, 0, path, 0, -1, nullptr)));
        uint8_t table[0x40 * 8];
        int count = Sync(sceMcGetDir(0, 0, path, 0, 8, table));
        printf("entries %d\n", count);
        for (int i = 0; i < count; i++) {
            const uint8_t *e = table + i * 0x40;
            printf("%s size %d attributes %04x year %s\n", (const char *)(e + 0x20), S32(e + 0x10), U16(e + 0x14),
                   U16(e + 6) >= 2024 && U16(e + 0xE) >= 2024 ? "ok" : "bad");
        }
        snprintf(path, sizeof path, "%s/save?", kDir);
        printf("pattern with ? %d\n", Sync(sceMcGetDir(0, 0, path, 0, -1, nullptr)));
        printf("root pattern %d\n", Sync(sceMcGetDir(0, 0, "BASCUS-97316*", 0, 8, table)));
        printf("it is a directory %04x named %s\n", U16(table + 0x14), (const char *)(table + 0x20));
        snprintf(path, sizeof path, "%s/*", kDir);
        printf("pages %d", Sync(sceMcGetDir(0, 0, path, 0, 2, table)));
        printf(" %d", Sync(sceMcGetDir(0, 0, path, 1, 2, table)));
        printf(" %d", Sync(sceMcGetDir(0, 0, path, 1, 2, table)));
        printf(" %d\n", Sync(sceMcGetDir(0, 0, path, 1, 2, table)));
        printf("no match %d\n", Sync(sceMcGetDir(0, 0, "/zzz*", 0, 8, table)));
        printf("missing directory %d\n", Sync(sceMcGetDir(0, 0, "/nope/*", 0, 8, table)));
    } else if (!strcmp(scenario, "path_safety")) {
        sly2_host_memcard_insert(0, 0, card, 1);
        printf("dotdot %d\n", Sync(sceMcOpen(0, 0, "/../escape", 0x202)));
        printf("dot %d\n", Sync(sceMcOpen(0, 0, "/./x", 0x202)));
        char longname[64]; memset(longname, 'n', 40); longname[40] = 0; snprintf(path, sizeof path, "/%s", longname);
        printf("long name %d\n", Sync(sceMcOpen(0, 0, path, 0x202)));
        printf("the card's marker %d\n", Sync(sceMcOpen(0, 0, "/.sly2-memory-card", 1)));
        printf("no path %d\n", Sync(sceMcOpen(0, 0, nullptr, 1)));
        printf("outside file made: %d\n", access((std::string(card) + "/../escape").c_str(), F_OK) == 0);
    } else if (!strcmp(scenario, "insert_refuses_a_plain_directory")) {
        printf("plain directory with a file %d\n", sly2_host_memcard_insert(0, 0, card, 1));
        printf("bad port %d\n", sly2_host_memcard_insert(5, 0, card, 1));
    } else if (!strcmp(scenario, "insert_adopts_an_empty_directory_and_its_own_card")) {
        printf("first %d\n", sly2_host_memcard_insert(0, 0, card, 1));
        WriteFile("/keep", "k", 1);
        sly2_host_memcard_remove(0, 0);
        printf("again with files, as a card %d\n", sly2_host_memcard_insert(0, 0, card, 1));
        printf("the file survived %d\n", Sync(sceMcOpen(0, 0, "/keep", 1)) >= 0);
    } else if (!strcmp(scenario, "format")) {
        sly2_host_memcard_insert(0, 0, card, 1);
        Sync(sceMcMkdir(0, 0, kDir));
        snprintf(path, sizeof path, "%s/save0", kDir); WriteFile(path, "abc", 3);
        printf("before %d\n", Sync(sceMcGetDir(0, 0, "/*", 0, -1, nullptr)));
        printf("format %d\n", Sync(sceMcFormat(0, 0)));
        printf("after %d\n", Sync(sceMcGetDir(0, 0, "/*", 0, -1, nullptr)));
        printf("still a card %d\n", Sync(sceMcGetInfo(0, 0, nullptr, nullptr, nullptr)));
        printf("handles were closed, so reopening gives fd %d\n", Sync(sceMcOpen(0, 0, "/x", 0x202)));
    } else if (!strcmp(scenario, "remove")) {
        sly2_host_memcard_insert(0, 0, card, 1);
        int fd = Sync(sceMcOpen(0, 0, "/a", 0x202));
        sly2_host_memcard_remove(0, 0);
        printf("info %d, read %d, fd %d\n", Sync(sceMcGetInfo(0, 0, nullptr, nullptr, nullptr)), Sync(sceMcRead(fd, path, 1)), fd);
    } else if (!strcmp(scenario, "stopped_while_saving")) {
        sly2_host_memcard_insert(0, 0, card, 1);
        WriteFile("/save", "first", 5);
        WriteFile("/save", "other", 5);
        int fd = Sync(sceMcOpen(0, 0, "/save", 0x602));
        Sync(sceMcWrite(fd, "ha", 2));  // and the program ends here, before the close
    } else if (!strcmp(scenario, "two_cards")) {
        char second[300]; snprintf(second, sizeof second, "%s/b", card);
        char first[300]; snprintf(first, sizeof first, "%s/a", card);
        sly2_host_memcard_insert(0, 0, first, 1);
        sly2_host_memcard_insert(1, 0, second, 1);
        Sync(sceMcMkdir(0, 0, "/one"));
        Sync(sceMcMkdir(1, 0, "/two"));
        printf("card 0 %d, card 1 %d\n", Sync(sceMcGetDir(0, 0, "one", 0, -1, nullptr)), Sync(sceMcGetDir(1, 0, "one", 0, -1, nullptr)));
        printf("slot 1 has no card %d\n", Sync(sceMcGetInfo(0, 1, nullptr, nullptr, nullptr)));
    }
    return 0;
}
"""

SCENARIOS = {
    "entry_space": ["no card -5", "root 1 command 18", "missing directory -4"],
    "no_card": ["info -5 command 1", "open -5", "start with no command pending: sync -1"],
    "info": ["result 0 command 1 type 2 free 8192 formatted 1", "free after a 3000-byte file and a directory 8188"],
    "unformatted": ["info -2 formatted 0", "open -2 mkdir -2 dir -2", "format 0 command 16", "info 0 formatted 1"],
    "file_roundtrip": [
        "mkdir 0", "open fd 0 command 2", "read from a write-only handle -5", "write 5", "write command 6", "close 0",
        "close command 3", "write to a read-only handle -5", "read 5 'hello'", "read command 5", "read at the end 0",
        "overwritten from the start, size kept: 'Jello'", "truncated read 0",
    ],
    "not_found_and_exists": [
        "open missing -4", "create with no parent -4", "mkdir 0, again -4", "delete missing -4",
        "delete a directory with a file -6", "open a directory -5", "delete the file 0, then the directory 0",
        "close a handle that is not open -4",
    ],
    "fd_limit": ["handles 0 1 2, fourth -7", "reused 1"],
    "busy_and_sync": ["first start 0", "second start while one is pending 1", "sync 1", "sync again -1", "bad port -1"],
    "full_card": ["mkdir 0", "files 0 0 0", "one too many -3, directory -3", "growing a file past the end -3",
                  "one cluster fits 1000"],
    "directory_listing": [
        "count only 5", "entries 5",
        ". size 0 attributes 8427 year ok", ".. size 0 attributes 8427 year ok",
        "icon.sys size 10 attributes 8497 year ok", "save0 size 3000 attributes 8497 year ok",
        "save1 size 1 attributes 8497 year ok", "pattern with ? 2", "root pattern 1",
        "it is a directory 8427 named BASCUS-97316YAOTWTD!", "pages 2 2 1 0", "no match 0", "missing directory -4",
    ],
    "path_safety": ["dotdot -4", "dot -4", "long name -4", "the card's marker -4", "no path -4", "outside file made: 0"],
    "insert_refuses_a_plain_directory": ["plain directory with a file -1", "bad port -1"],
    "insert_adopts_an_empty_directory_and_its_own_card": ["first 0", "again with files, as a card 0", "the file survived 1"],
    "format": ["before 1", "format 0", "after 0", "still a card 0",
               "handles were closed, so reopening gives fd 0"],
    "remove": ["info -5, read -4, fd 0"],
    "two_cards": ["card 0 1, card 1 0", "slot 1 has no card -5"],
}


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class HostMemoryCardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        build = Path(cls.directory.name)
        (build / "program.cpp").write_text(PROGRAM)
        command = ["clang++", "-std=c++20", "-Wno-everything", "-I", str(HOST), str(build / "program.cpp"),
                   str(HOST / "memcard_services.cpp"), "-o", str(build / "program")]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stderr)
        cls.program = build / "program"

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_scenario(self, name):
        with tempfile.TemporaryDirectory() as parent:
            card = Path(parent) / "card"
            if name == "insert_refuses_a_plain_directory":
                card.mkdir()
                (card / "somebody-elses-file").write_text("do not touch")
            elif name == "insert_adopts_an_empty_directory_and_its_own_card":
                card.mkdir()
            elif name == "two_cards":
                card = Path(parent)
            result = subprocess.run([str(self.program), name, str(card)], capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            if name == "insert_refuses_a_plain_directory":
                self.assertEqual((card / "somebody-elses-file").read_text(), "do not touch")
            if name == "path_safety":
                self.assertFalse((Path(parent) / "escape").exists())
            return result.stdout.splitlines()

    def test_scenarios(self):
        for name, expected in SCENARIOS.items():
            with self.subTest(scenario=name):
                self.assertEqual(self.run_scenario(name), expected)

    def test_format_keeps_the_marker_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as parent:
            card = Path(parent) / "card"
            subprocess.run([str(self.program), "format", str(card)], capture_output=True, text=True, check=True)
            self.assertEqual(sorted(path.name for path in card.iterdir()), [".sly2-memory-card", "x"])

    def test_a_program_that_stops_while_saving_leaves_the_last_save_and_the_one_before(self):
        with tempfile.TemporaryDirectory() as parent:
            card = Path(parent) / "card"
            subprocess.run([str(self.program), "stopped_while_saving", str(card)], capture_output=True, text=True, check=True)
            saves = ((card / "save").read_text(), (Path(parent) / "card.previous" / "save").read_text())
            self.assertEqual(saves, ("other", "first"))


if __name__ == "__main__":
    unittest.main()
