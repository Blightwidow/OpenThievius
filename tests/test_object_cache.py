# SPDX-License-Identifier: AGPL-3.0-or-later
"""The compiler result cache of the host build runs the compiler again exactly when something it reads changed (port/tools/object_cache.py)."""
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "port" / "tools"))
import object_cache  # noqa: E402


@unittest.skipUnless(shutil.which("clang"), "needs clang")
class ObjectCache(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "include").mkdir()
        (self.root / "include" / "inner.h").write_text("#define VALUE 1\n")
        (self.root / "include" / "outer.h").write_text('#include "inner.h"\n')
        self.unit = self.root / "unit.c"
        self.unit.write_text('#include "outer.h"\nint value = VALUE;\n')
        self.output = self.root / "unit.o"
        patcher = mock.patch.dict(os.environ, {object_cache.ENVIRONMENT: str(self.root / "cache")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def compile(self, *flags):
        """Whether the compiler ran for this call."""
        command = ["clang", "-c", *flags, "-I", str(self.root / "include"), str(self.unit), "-o", str(self.output)]
        with mock.patch.object(object_cache.subprocess, "run", wraps=object_cache.subprocess.run) as run:
            self.result = object_cache.run(command, self.unit, self.output)
        return any("-c" in call.args[0] for call in run.call_args_list)

    def test_the_same_input_is_found_again(self):
        self.compile()
        first = self.output.read_bytes()
        self.output.unlink()
        self.assertEqual((self.compile(), self.output.read_bytes()), (False, first))

    def test_a_header_included_by_a_header_counts(self):
        self.compile()
        (self.root / "include" / "inner.h").write_text("#define VALUE 22\n")
        self.assertTrue(self.compile())

    def test_a_flag_counts(self):
        self.compile()
        self.assertTrue(self.compile("-DOTHER"))

    def test_another_way_to_compile_counts(self):
        self.compile()
        ways = []

        def compile_unit(command, **options):
            ways.append(command)
            return object_cache.subprocess.run(command, **options)

        command = ["clang", "-c", "-I", str(self.root / "include"), str(self.unit), "-o", str(self.output)]
        for _ in range(2):
            object_cache.run(command, self.unit, self.output, compile_unit, "another way")
        self.assertEqual(len(ways), 1)

    def test_a_failure_is_not_kept(self):
        self.unit.write_text("int value = ;\n")
        self.compile()
        self.assertTrue(self.compile() and self.result.returncode != 0 and "error" in self.result.stderr)

    def test_without_the_environment_the_compiler_always_runs(self):
        with mock.patch.dict(os.environ):
            del os.environ[object_cache.ENVIRONMENT]
            self.compile()
            self.assertTrue(self.compile())

    def preprocessed_text(self):
        """(whether the compiler ran, its status and output) for a source given on standard input."""
        command = ["clang", "-E", "-P", "-I", str(self.root / "include"), "-x", "c", "-"]
        with mock.patch.object(object_cache.subprocess, "run", wraps=object_cache.subprocess.run) as run:
            status, output = object_cache.output_of_text(command, '#include "outer.h"\nint value = VALUE;\n')
        return any("-E" in call.args[0] for call in run.call_args_list), status, output.strip()

    def test_the_output_of_a_text_is_found_again(self):
        self.assertEqual((self.preprocessed_text(), self.preprocessed_text()), ((True, 0, "int value = 1;"), (False, 0, "int value = 1;")))

    def test_the_output_of_a_text_follows_a_header(self):
        self.preprocessed_text()
        (self.root / "include" / "inner.h").write_text("#define VALUE 22\n")
        self.assertEqual(self.preprocessed_text(), (True, 0, "int value = 22;"))

    def test_entries_no_build_uses_are_pruned(self):
        self.compile()
        self.assertEqual((object_cache.prune(self.root / "cache"), object_cache.prune(self.root / "cache", time.time() + 2 * object_cache.KEPT_SECONDS)), (0, 1))


if __name__ == "__main__":
    unittest.main()
