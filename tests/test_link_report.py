# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for port/tools/link_report.py. The pure functions need nothing; the analysis needs clang and nm."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "port" / "tools"))
import link_report  # noqa: E402


class SymbolNamesTest(unittest.TestCase):
    def test_a_plain_mangled_name_gives_its_function(self):
        self.assertEqual(link_report.mangled_base("_Z10McOpenFileP4SAVEPKciPi"), "McOpenFile")
        self.assertIsNone(link_report.mangled_base("McOpenFile"))
        self.assertIsNone(link_report.mangled_base("_ZN4CRef6DecrefEv"))

    def test_a_nested_name_gives_its_class_and_method(self):
        self.assertEqual(link_report.nested_name("_ZN4CRef6DecrefEv"), ["CRef", "Decref"])
        self.assertEqual(link_report.nested_name("_ZN4CRefaSERKS_"), None)
        self.assertIsNone(link_report.nested_name("_Z6Simplev"))

    def test_gcc2_method_names_are_indexed_by_method_and_class(self):
        methods = link_report.gcc2_methods({"Decref__4CRef", "AddIntcHandler", "Update__FP3JOY", "Load__6SpriteP3Fnt"})
        self.assertEqual(methods[("Decref", "CRef")], ["Decref__4CRef"])
        self.assertEqual(methods[("Load", "Sprite")], ["Load__6SpriteP3Fnt"])
        overloads = link_report.gcc2_methods({"Set__4CRefi", "Set__4CRefPc"})
        self.assertEqual(overloads[("Set", "CRef")], ["Set__4CRefPc", "Set__4CRefi"])
        self.assertNotIn(("AddIntcHandler", ""), methods)

    def test_a_c_plus_plus_function_with_a_gcc2_name_is_indexed_by_its_base_name(self):
        methods = link_report.gcc2_methods({"_Z31FSpooling__18CBinaryAsyncStreamP18CBinaryAsyncStream"})
        self.assertEqual(methods[("FSpooling", "CBinaryAsyncStream")], ["_Z31FSpooling__18CBinaryAsyncStreamP18CBinaryAsyncStream"])

    def test_a_global_the_decompilation_named_is_data_not_a_function(self):
        for symbol in ("g_slotheapPair", "g_2f6380", "D_FLT_002BDA10", "RO_STR_002A8910"):
            self.assertIsNotNone(link_report.DATA_SYMBOL.match(symbol), symbol)

    def test_a_read_only_table_named_ro_aliases_the_definition_at_its_address(self):
        defined = {"D_002A3868", "D_002A38A8", "other"}
        self.assertEqual(link_report.same_address_data("RO_002A3868", defined), "D_002A3868")
        self.assertEqual(link_report.same_address_data("RO_002a38a8", defined), "D_002A38A8")

    def test_a_written_variable_or_an_ambiguous_address_gets_no_data_alias(self):
        defined = {"D_002A3868", "g_2a3868_x", "D_002C0000", "E_002C0000"}
        self.assertIsNone(link_report.same_address_data("B_002A3868", defined))
        self.assertIsNone(link_report.same_address_data("RO_002C0000", defined))
        self.assertIsNone(link_report.same_address_data("RO_002A9999", defined))

    def test_a_function_recorded_under_another_name_aliases_the_definition_of_that_name(self):
        defined = {"_Z13func_0011CDB8P8SLOTHEAP"}
        mangled_defined = {"func_0011CDB8": ["_Z13func_0011CDB8P8SLOTHEAP"]}
        self.assertEqual(link_report.alias_target("ResetSlotheap", defined, mangled_defined, {}, renamed={"ResetSlotheap": "func_0011CDB8"}),
                         "_Z13func_0011CDB8P8SLOTHEAP")

    def test_nm_output_gives_defined_and_undefined_symbols(self):
        output = "                 U needed\n0000000000000000 T made\n0000000000000010 D table\n                 w optional\n"
        self.assertEqual(link_report.parse_nm(output), ({"made", "table"}, {"needed"}))


    def test_a_retail_name_is_an_alias_of_its_one_definition_with_a_gcc2_argument_suffix(self):
        defined = {"RunNextBootQueueEntry__FP5BOOTQ", "Other__Fi"}
        self.assertEqual(link_report.alias_target("RunNextBootQueueEntry", defined, {}, None), "RunNextBootQueueEntry__FP5BOOTQ")

    def test_a_cplusplus_call_is_an_alias_of_the_gcc2_suffixed_definition(self):
        self.assertEqual(link_report.alias_target("_Z9UpdateJoyP3JOY", {"UpdateJoy__FP3JOY"}, {}, None), "UpdateJoy__FP3JOY")

    def test_a_cplusplus_function_named_with_a_gcc2_suffix_is_found_too(self):
        self.assertEqual(link_report.alias_target("_Z8UpdateCdv", set(), {"UpdateCd__Fv": ["_Z10UpdateCd__Fv"]}, None), "_Z10UpdateCd__Fv")

    def test_a_libc_function_declared_as_cplusplus_is_the_c_library_function(self):
        self.assertEqual(link_report.alias_target("_Z6memsetPvij", set(), {}, None), "memset")

    def test_overloads_with_gcc2_suffixes_make_no_alias_for_the_bare_name(self):
        defined = {"Draw__Fi", "Draw__Ff"}
        self.assertIsNone(link_report.alias_target("Draw", defined, {}, None))


class ClassifyTest(unittest.TestCase):
    METADATA = {"matched": {"InBad": "bad.c", "Left": "gone.c"}, "blockers": {"func_00001000": "vu"}, "unmatched": {"Unmatched"}}

    def classify(self, symbol, defined=(), mangled=None, host=(), methods=None):
        return link_report.classify(symbol, set(defined), mangled or {}, set(host), self.METADATA, {"bad.c"}, {"gone.c"}, methods)

    def test_each_category(self):
        self.assertEqual(self.classify("SignalSema", host={"SignalSema"})[0], link_report.CATEGORY_HOST)
        self.assertEqual(self.classify("memcpy")[0], link_report.CATEGORY_LIBC)
        self.assertEqual(self.classify("_Znwm")[0], link_report.CATEGORY_RUNTIME)
        self.assertEqual(self.classify("D_002C7940")[0], link_report.CATEGORY_DATA)
        self.assertEqual(self.classify("B_003DD490")[0], link_report.CATEGORY_DATA)
        self.assertEqual(self.classify("func_00001000"), (link_report.CATEGORY_BLOCKER, "vu"))
        self.assertEqual(self.classify("InBad"), (link_report.CATEGORY_FAILED_UNIT, "bad.c"))
        self.assertEqual(self.classify("Left"), (link_report.CATEGORY_LEFT_OUT, "gone.c"))
        self.assertEqual(self.classify("Unmatched")[0], link_report.CATEGORY_UNMATCHED)
        self.assertEqual(self.classify("NoWhere")[0], link_report.CATEGORY_UNKNOWN)

    def test_a_call_as_c_plus_plus_of_a_c_function_is_a_linkage_mismatch(self):
        category, detail = self.classify("_Z6McOpeni", defined={"McOpen"})
        self.assertEqual(category, link_report.CATEGORY_MISMATCH)
        self.assertIn("McOpen", detail)

    def test_a_call_as_c_of_a_c_plus_plus_function_is_a_linkage_mismatch(self):
        self.assertEqual(self.classify("McOpen", mangled={"McOpen": ["_Z6McOpeni"]})[0], link_report.CATEGORY_MISMATCH)

    def test_a_method_called_by_its_clang_name_but_defined_gcc2_style_is_a_linkage_mismatch(self):
        methods = link_report.gcc2_methods({"Decref__4CRef"})
        category, detail = self.classify("_ZN4CRef6DecrefEv", methods=methods)
        self.assertEqual((category, detail.endswith("Decref__4CRef")), (link_report.CATEGORY_MISMATCH, True))

    def test_a_gcc2_method_name_called_as_c_but_defined_as_a_clang_member_is_a_linkage_mismatch(self):
        members = link_report.cxx_members({"_ZN4GIFS11AddPrimPackEiim"})
        symbol = "AddPrimPack__4GIFSiiUl"
        category, detail = link_report.classify(symbol, set(), {}, set(), self.METADATA, set(), set(), None, members)
        self.assertEqual((category, detail.endswith("_ZN4GIFS11AddPrimPackEiim")), (link_report.CATEGORY_MISMATCH, True))
        self.assertEqual(link_report.alias_target(symbol, set(), {}, None, members), "_ZN4GIFS11AddPrimPackEiim")

    def test_the_retail_address_tells_the_float_overload_from_the_double_one(self):
        defined = {"_Z6GTruncd", "_Z13GTrunc_11D7F0f"}
        mangled = {"GTrunc": ["_Z6GTruncd"]}
        address = {"GTrunc__Ff": "11D7F0", "GTrunc__Fd": "11D740"}
        # by name alone the one mangled definition (the double overload) is the candidate: the wrong function for a float argument
        self.assertEqual(link_report.alias_target("GTrunc__Ff", defined, mangled, None), "_Z6GTruncd")
        self.assertEqual(link_report.alias_target("GTrunc__Ff", defined, mangled, None, None, address), "_Z13GTrunc_11D7F0f")

    def test_a_table_of_a_class_named_with_the_address_is_not_the_function_at_it(self):
        symbol, function = "GetSeqnodeObjectPosRad", "_Z22GetSeqnodeObjectPosRadP14SEQNODE_1E4D40"
        found = link_report.alias_target(symbol, {function, "g_offsets_SEQNODE_1E4D40"}, {symbol: [function]}, None, None, {symbol: "1E4D40"})
        self.assertEqual(found, function)

    def test_a_constructor_by_its_retail_name_or_its_callers_is_a_linkage_mismatch(self):
        defined = {"_ZN5OSTRMC1Ei", "_ZN5OSTRMC1EPvi"}
        for symbol, target in (("__5OSTRMi", "_ZN5OSTRMC1Ei"), ("c21EBB8__5OSTRMi", "_ZN5OSTRMC1Ei"), ("__5OSTRMPvi", "_ZN5OSTRMC1EPvi")):
            self.assertEqual(link_report.alias_target(symbol, defined, {}, None), target, symbol)
            self.assertEqual(link_report.classify(symbol, defined, {}, set(), self.METADATA, set(), set())[0], link_report.CATEGORY_MISMATCH)

    def test_a_constructor_defined_as_a_c_function_behind_a_callers_prefix(self):
        self.assertEqual(link_report.alias_target("c21EBB8__5OSTRMi", {"__5OSTRMi"}, {}, None), "__5OSTRMi")

    def test_a_constructor_nothing_defines_is_not_aliased(self):
        self.assertIsNone(link_report.alias_target("__5OSTRMl", {"_ZN5OSTRMC1Ei"}, {}, None))

    def test_overloaded_members_give_no_alias(self):
        members = link_report.cxx_members({"_ZN4GIFS3AddEi", "_ZN4GIFS3AddEl"})
        self.assertIsNone(link_report.alias_target("Add__4GIFSi", set(), {}, None, members))

    def test_a_method_nothing_defines_is_not_a_mismatch(self):
        self.assertEqual(self.classify("_ZN4CRef6DecrefEv", methods={})[0], link_report.CATEGORY_UNKNOWN)

    def test_a_unique_candidate_gives_an_alias(self):
        target = link_report.alias_target
        self.assertEqual(target("_Z6McOpeni", {"McOpen"}, {}, {}), "McOpen")
        self.assertEqual(target("McOpen", set(), {"McOpen": ["_Z6McOpeni"]}, {}), "_Z6McOpeni")
        self.assertEqual(target("_ZN4CRef6DecrefEv", set(), {}, {("Decref", "CRef"): ["Decref__4CRef"]}), "Decref__4CRef")

    def test_a_name_with_the_address_of_its_callers_file_is_a_mismatch_with_the_function_it_names(self):
        target = link_report.alias_target
        self.assertEqual(target("EndDmaCnt__4DMAS_157348", {"EndDmaCnt__4DMAS"}, {}, {}), "EndDmaCnt__4DMAS")
        self.assertEqual(target("McOpen_157348", set(), {"McOpen": ["_Z6McOpeni"]}, {}), "_Z6McOpeni")
        self.assertIsNone(target("McOpen_157348", set(), {"McOpen": ["_Z6McOpeni", "_Z6McOpenf"]}, {}))
        self.assertIsNone(target("Missing_157348", set(), {}, {}))
        category, detail = self.classify("EndDmaCnt__4DMAS_157348", defined={"EndDmaCnt__4DMAS"})
        self.assertEqual(category, link_report.CATEGORY_MISMATCH)
        self.assertIn("EndDmaCnt__4DMAS", detail)

    def test_a_function_named_the_gcc2_way_is_a_mismatch_with_the_function_of_that_name(self):
        target = link_report.alias_target
        self.assertEqual(target("InitCritSect__FP8CRITSECT", set(), {"InitCritSect": ["_Z12InitCritSectP8CRITSECT"]}, {}),
                         "_Z12InitCritSectP8CRITSECT")
        self.assertEqual(target("Reset__FPv", {"Reset"}, {}, {}), "Reset")
        self.assertIsNone(target("Over__Fi", set(), {"Over": ["_Z4Overi", "_Z4Overf"]}, {}))
        self.assertIsNone(target("Missing__Fi", set(), {}, {}))
        category, detail = self.classify("InitCritSect__FP8CRITSECT", mangled={"InitCritSect": ["_Z12InitCritSectP8CRITSECT"]})
        self.assertEqual(category, link_report.CATEGORY_MISMATCH)
        self.assertIn("_Z12InitCritSectP8CRITSECT", detail)

    def test_a_data_symbol_is_not_taken_for_an_address_suffixed_function(self):
        self.assertEqual(self.classify("D_002C6710", defined={"D"})[0], link_report.CATEGORY_DATA)

    def test_overloads_and_missing_definitions_give_no_alias(self):
        target = link_report.alias_target
        self.assertIsNone(target("McOpen", set(), {"McOpen": ["_Z6McOpeni", "_Z6McOpenf"]}, {}))
        self.assertIsNone(target("_ZN4CRef3SetEi", set(), {}, {("Set", "CRef"): ["Set__4CRefi", "Set__4CRefPc"]}))
        self.assertIsNone(target("_Z6McOpeni", set(), {}, {}))
        self.assertIsNone(target("_ZN4CRef6DecrefEv", set(), {}, {}))
        self.assertIsNone(target("SomethingPlain", {"x"}, {}, {}))

    def test_only_functions_get_trap_stubs(self):
        for category in (link_report.CATEGORY_BLOCKER, link_report.CATEGORY_UNMATCHED, link_report.CATEGORY_UNKNOWN):
            self.assertIn(category, link_report.FAKEABLE)
        for category in (link_report.CATEGORY_DATA, link_report.CATEGORY_MISMATCH, link_report.CATEGORY_HOST):
            self.assertNotIn(category, link_report.FAKEABLE)


@unittest.skipUnless(shutil.which("clang") and link_report.nm_executable(), "needs clang and nm")
class SymbolsOfAllTest(unittest.TestCase):
    def test_many_objects_give_the_symbols_of_each(self):
        with tempfile.TemporaryDirectory() as directory:
            objects = []
            for name in ("first", "second", "third"):
                source = Path(directory) / (name + ".c")
                source.write_text("void needed_by_%s(void); void %s(void) { needed_by_%s(); }" % (name, name, name))
                objects.append(source.with_suffix(".o"))
                subprocess.run(["clang", "-c", str(source), "-o", str(objects[-1])], check=True)
            symbols = link_report.read_symbols_of_all(link_report.nm_executable(), objects, sys.platform == "darwin")
        self.assertEqual(symbols, [({name}, {"needed_by_" + name}) for name in ("first", "second", "third")])


@unittest.skipUnless(shutil.which("clang") and shutil.which("clang++") and (shutil.which("llvm-nm") or shutil.which("nm")),
                     "needs clang and nm")
class AnalysisTest(unittest.TestCase):
    A = """
extern int func_00001000(void);
extern int Unmatched(void);
extern int InBad(void);
extern int NoWhere(void);
extern int D_00000010;
extern int SignalSema(int);
extern int McOpen(int);
int Defined(void) { return 1; }
int f(void) { return func_00001000() + Unmatched() + InBad() + NoWhere() + D_00000010 + Defined() + SignalSema(1) + McOpen(1); }
"""

    def make(self, directory):
        root = Path(directory)
        staged = root / "staged"
        (staged / "include").mkdir(parents=True)
        (staged / "src").mkdir()
        (staged / "src" / "a.c").write_text(self.A)
        (staged / "src" / "b.cpp").write_text("int McOpen(int x) { return x; }\n")  # C++ linkage: _Z6McOpeni
        (staged / "src" / "c.cpp").write_text("int CFunc(int);\nint g() { return CFunc(1); }\n")
        (staged / "src" / "d.c").write_text("int CFunc(int x) { return x; }\n")
        (staged / "src" / "bad.c").write_text("int bad( {\n")
        source = root / "decomp"
        (source / "src").mkdir(parents=True)
        (source / "config" / "us").mkdir(parents=True)
        (source / "progress" / "us").mkdir(parents=True)
        (source / "src" / "MANIFEST.tsv").write_text("address\tname\tsize\tfile\twhole_file\tsymbol\n0X1\tInBad\t4\tbad.c\t\t\n")
        (source / "config" / "us" / "blockers.tsv").write_text("address\tname\tsize\tkind\n0X2\tfunc_00001000\t16\tvu\n")
        (source / "progress" / "us" / "report.json").write_text(json.dumps({"units": [{"name": "u", "functions": [
            {"name": "Unmatched", "size": "4", "fuzzy_match_percent": 40.0}]}]}))
        return source, staged

    def test_classifies_what_a_link_would_miss(self):
        with tempfile.TemporaryDirectory() as directory:
            source, staged = self.make(directory)
            result = link_report.analyse(source, staged, Path(directory) / "objects", set())
        self.assertEqual((result["units"], result["objects"]), (5, 4))
        self.assertEqual(list(result["failed"]), ["bad.c"])
        categories = {row["symbol"]: row["category"] for row in result["missing"]}
        self.assertEqual(categories["func_00001000"], link_report.CATEGORY_BLOCKER)
        self.assertEqual(categories["Unmatched"], link_report.CATEGORY_UNMATCHED)
        self.assertEqual(categories["InBad"], link_report.CATEGORY_FAILED_UNIT)
        self.assertEqual(categories["NoWhere"], link_report.CATEGORY_UNKNOWN)
        self.assertEqual(categories["D_00000010"], link_report.CATEGORY_DATA)
        self.assertEqual(categories["SignalSema"], link_report.CATEGORY_HOST)
        self.assertEqual(categories["McOpen"], link_report.CATEGORY_MISMATCH)
        self.assertEqual(categories["_Z5CFunci"], link_report.CATEGORY_MISMATCH)
        self.assertNotIn("Defined", categories)
        summary = link_report.summarise(result, 3)
        self.assertEqual(summary["still_missing"], len(result["missing"]) - 1)

    def test_aliases_make_the_two_linkages_meet_and_the_program_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            staged = root / "staged"
            (staged / "include").mkdir(parents=True)
            (staged / "src").mkdir()
            (staged / "src" / "callee.cpp").write_text("int McOpen(int x) { return x + 1; }\n")      # C++ linkage
            (staged / "src" / "caller.c").write_text("extern int McOpen(int);\nint run(void) { return McOpen(41); }\n")
            (staged / "src" / "cdef.c").write_text("int CFunc(int x) { return x * 2; }\n")            # C linkage
            (staged / "src" / "ccaller.cpp").write_text("int CFunc(int);\nextern \"C\" int run2() { return CFunc(21); }\n")
            source = root / "decomp"
            (source / "src").mkdir(parents=True)
            result = link_report.analyse(source, staged, root / "objects", set())
            self.assertEqual(sorted(row["symbol"] for row in result["missing"]), ["McOpen", "_Z5CFunci"])
            aliases = root / "aliases.c"
            self.assertEqual(link_report.write_aliases(aliases, result), 2)
            (root / "main.c").write_text('#include <stdio.h>\nint run(void);\nint run2(void);\n'
                                         'int main(void) { printf("%d %d\\n", run(), run2()); return 0; }\n')
            built = [str(path) for path in sorted((root / "objects").glob("*.o"))]
            for name in ("aliases", "main"):
                compiled = subprocess.run(["clang", "-w", "-c", str(root / (name + ".c")), "-o", str(root / (name + ".o"))],
                                          capture_output=True, text=True)
                self.assertEqual(compiled.returncode, 0, compiled.stderr)
            linked = subprocess.run(["clang++", *built, str(root / "aliases.o"), str(root / "main.o"), "-o", str(root / "program")],
                                    capture_output=True, text=True)
            self.assertEqual(linked.returncode, 0, linked.stderr)
            ran = subprocess.run([str(root / "program")], capture_output=True, text=True)
        self.assertEqual(ran.stdout.strip(), "42 42")

    def test_the_summary_counts_what_aliases_would_settle(self):
        rows = [
            {"symbol": "a", "category": link_report.CATEGORY_MISMATCH, "detail": "", "units": 1, "alias": "x"},
            {"symbol": "b", "category": link_report.CATEGORY_MISMATCH, "detail": "", "units": 1, "alias": ""},
            {"symbol": "c", "category": link_report.CATEGORY_DATA, "detail": "", "units": 1, "alias": ""},
            {"symbol": "d", "category": link_report.CATEGORY_HOST, "detail": "", "units": 1, "alias": ""},
        ]
        summary = link_report.summarise({"units": 1, "objects": 1, "failed": {}, "defined": 0, "missing": rows}, 3)
        self.assertEqual((summary["still_missing"], summary["aliasable"], summary["ambiguous_mismatches"],
                          summary["still_missing_with_aliases"]), (3, 1, 1, 2))

    def test_stubs_trap_the_missing_functions_and_name_them(self):
        with tempfile.TemporaryDirectory() as directory:
            source, staged = self.make(directory)
            result = link_report.analyse(source, staged, Path(directory) / "objects", set())
            stubs = Path(directory) / "stubs.c"
            functions, data = link_report.write_stubs(stubs, result, placeholders=True)
            text = stubs.read_text()
            self.assertIn('void NoWhere(void) { sly2_host_trap("NoWhere"); }', text)
            self.assertIn('void func_00001000(void)', text)
            self.assertNotIn("void McOpen(", text)       # a linkage mismatch is a bug to fix, not code to fake
            self.assertNotIn("void SignalSema(", text)   # the host has it
            self.assertIn("unsigned char D_00000010[0x1000]", text)
            self.assertEqual(data, 1)
            program = Path(directory) / "main.c"
            program.write_text("extern int NoWhere(void);\nint main(void) { return NoWhere(); }\n")
            binary = Path(directory) / "program"
            host = ROOT / "port" / "sly2" / "host"
            commands = [
                ["clang", "-w", "-c", str(stubs), "-o", str(Path(directory) / "stubs.o")],
                ["clang", "-w", "-c", str(program), "-o", str(Path(directory) / "main.o")],
                ["clang++", "-std=c++20", "-c", str(host / "trap.cpp"), "-o", str(Path(directory) / "trap.o")],
                ["clang++", str(Path(directory) / "stubs.o"), str(Path(directory) / "main.o"), str(Path(directory) / "trap.o"),
                 "-o", str(binary)],
            ]
            for command in commands:
                build = subprocess.run(command, capture_output=True, text=True)
                self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("no host code: NoWhere", run.stderr)


if __name__ == "__main__":
    unittest.main()
