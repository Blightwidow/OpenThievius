# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for port/tools/stage_sly2.py. The staging tests need no sister checkout."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "port" / "tools"))
import sly2  # noqa: E402
import sly2_edit_blocks  # noqa: E402
import stage_sly2  # noqa: E402

TYPES = "#ifndef T\n#define T\ntypedef s32 sptr;\ntypedef u32 uptr;\n#endif\n"


def row(file, name="F"):
    return {"address": "0X100", "name": name, "size": "4", "file": file, "whole_file": "", "symbol": ""}


class SelectionTest(unittest.TestCase):
    def select(self, classified, sources):
        return stage_sly2.select_files(classified, lambda file: sources.get(file, ""))

    def test_a_file_of_plain_functions_is_staged_with_its_function_count(self):
        staged, left_out = self.select([(row("a.cpp"), "plain"), (row("a.cpp"), "plain")], {})
        self.assertEqual((staged, left_out), ({"a.cpp": 2}, {}))

    def test_a_file_holding_helper_users_is_staged_too(self):
        staged, left_out = self.select([(row("a.cpp"), "plain"), (row("a.cpp"), "helper-vu"),
                                        (row("b.cpp"), "helper-mmi"), (row("c.cpp"), "helper-system")], {})
        self.assertEqual((staged, left_out), ({"a.cpp": 2, "b.cpp": 1, "c.cpp": 1}, {}))

    def test_a_file_with_a_function_that_is_also_a_blocker_is_left_out_whole(self):
        _, left_out = self.select([(row("a.cpp"), "plain"), (row("a.cpp"), "blocker-with-c")], {})
        self.assertEqual(left_out, {"a.cpp": stage_sly2.REASON_NOT_STAGEABLE})

    def test_a_file_with_assembly_of_its_own_is_left_out(self):
        _, left_out = self.select([(row("a.cpp"), "plain")], {"a.cpp": 'float f() { asm volatile("sqrt.s"); }'})
        self.assertEqual(left_out, {"a.cpp": stage_sly2.REASON_LOCAL_ASSEMBLY})

    def test_a_file_with_one_function_of_assembly_keeps_its_others(self):
        staged, _ = self.select([(row("a.cpp"), "plain")], {"a.cpp": 'void f() { asm volatile("sync"); }\nvoid g() { }\n'})
        self.assertEqual(staged, {"a.cpp": 1})

    def test_assembly_in_a_comment_does_not_count(self):
        staged, _ = self.select([(row("a.cpp"), "plain")], {"a.cpp": "/* an asm helper */ int x;\n// asm\n"})
        self.assertEqual(staged, {"a.cpp": 1})


class ClassTableTest(unittest.TestCase):
    def records(self):
        base, size = stage_sly2.CLASS_TABLE_ADDRESS, stage_sly2.CLASS_TABLE_SIZE
        records = {base: ["0", "0", "199", "16", "0"]}
        for index in range(1, stage_sly2.CLASS_TABLE_COUNT - 1):
            records[base + index * size] = ["(void *)D_%08X" % base, "(void *)%d" % index, "(void *)%d" % (index + 1), "(void *)32", "(void *)func_%08X" % index]
        return records

    def test_a_parent_record_becomes_an_element_of_the_array(self):
        text = stage_sly2.class_table_unit(self.records(), ["(void *)g_aclassinfo", "(void *)198", "(void *)199", "(void *)64", "(void *)func_000000C6"],
                                           names={stage_sly2.CLASS_TABLE_ADDRESS: "g_aclassinfo"},
                                           addresses={"g_aclassinfo": stage_sly2.CLASS_TABLE_ADDRESS})
        self.assertIn("{&g_aclassinfo[0], 1, 2, 32, (void *(*)(void))func_00000001},", text)

    def test_the_unit_builds_as_cplusplus98(self):
        text = stage_sly2.class_table_unit(self.records(), ["0", "198", "199", "64", "0"])
        self.assertNotIn("static_assert", text)

    def test_every_record_but_the_first_and_last_is_aliased_into_the_array(self):
        text = stage_sly2.class_table_unit(self.records(), ["0", "198", "199", "64", "0"])
        self.assertEqual(text.count(".set "), stage_sly2.CLASS_TABLE_COUNT - 2)

    def test_a_gap_in_the_records_is_refused(self):
        records = self.records()
        del records[stage_sly2.CLASS_TABLE_ADDRESS + stage_sly2.CLASS_TABLE_SIZE]
        with self.assertRaises(AssertionError):
            stage_sly2.class_table_unit(records, ["0", "198", "199", "64", "0"])


class RenamedSymbolsTest(unittest.TestCase):
    def test_a_table_the_decompilation_named_counts_as_a_vtable(self):
        self.assertEqual(stage_sly2.VTABLE_STORE.findall("pobject->pvtbl = g_vtableLight;"), ["g_vtableLight"])

    def test_packed_members_stay_in_the_class(self):
        body = "struct {\n    s32 kept;\n} __attribute__((packed));\n"
        self.assertIn("kept", stage_sly2.without_named_members(body))

    def test_members_of_a_named_struct_are_not_the_classes(self):
        body = "struct {\n    s32 inner;\n} named;\n"
        self.assertNotIn("inner", stage_sly2.without_named_members(body))

    def test_the_label_of_an_extern_c_declaration_is_not_assembly(self):
        text = 'extern "C" void LoadGroupMembers(void *, void *) __asm__("LoadGroupMembers");\n'
        self.assertNotIn("__asm__", stage_sly2.without_asm_labels(text))


class ConstructorFactoryTest(unittest.TestCase):
    def unit(self, vtable, factory):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "src" / "sdk").mkdir(parents=True)
            (source / "src" / "new.c").write_text(factory)
            (source / "src" / "sdk" / "ConstructGuard.cpp").write_text(
                "    pguard->vptr = D_00000001;\n    pguard->vptr = D_00000002;\n    psub->vptr = D_00000003;\n")
            row = {"source": "new.c", "vtable": vtable, "cid": "60", "factory": "New", "size": "0x10"}
            return stage_sly2.constructor_factory_unit(source, row, {"D_00000002": 4, "D_00000009": 6})

    def test_a_guard_class_gets_the_table_its_factory_stores(self):
        self.assertIn("(void *const *)D_00000009, 6);", self.unit("D_00000009", "ConstructGuard(pobject);"))

    def test_the_guard_itself_gets_the_last_table_its_constructor_stores(self):
        self.assertIn("(void *const *)D_00000002, 4);", self.unit("", "return ConstructGuard(__builtin_new(0x10));"))

    def test_a_guards_parts_are_built_by_the_host(self):
        self.assertIn("    sly2_host_construct_guard(object);\n    return object;", self.unit("D_00000009", "ConstructGuard(pobject);"))

    def test_another_chain_is_left_to_the_class_table(self):
        self.assertIsNone(self.unit("D_00000009", "return ConstructOther(pobject);"))


class RewriteTest(unittest.TestCase):
    def test_a_unit_that_returns_the_inverse_by_value_calls_the_by_value_function(self):
        text, count = stage_sly2.inverse_by_value("MATRIX4 InvertMatrix4Affine(const MATRIX4 *);\nx = InvertMatrix4Affine(&m);\n")
        self.assertEqual((text.count("InvertMatrix4AffineByValue"), count), (2, 2))

    def test_a_unit_that_returns_the_rotation_rows_by_value_calls_the_by_value_function(self):
        text, count = stage_sly2.inverse_by_value("MATRIX3Q LoadRotateMatrixRad(QW axis, float rad);\nMATRIX3Q m = LoadRotateMatrixRad(a, 1.0f);\n")
        self.assertEqual((text.count("LoadRotateMatrixRadByValue"), count), (2, 2))

    def test_a_by_value_caller_is_found_whatever_it_names_the_rows(self):
        text, count = stage_sly2.inverse_by_value("ROWS3 ConvertXfMat(int, XF *, ROWS3 *);\nframe = ConvertXfMat(0, parent, target);\n")
        self.assertEqual((text.count("ConvertXfMatByValue"), count), (2, 2))

    def test_an_assembler_label_on_a_by_value_inverse_names_the_by_value_function(self):
        text, count = stage_sly2.inverse_by_value('MATRIX3Q InverseOf(const MATRIX3Q &mat) SLY2_ASM_LABEL("InvertMatrix3");\n')
        self.assertEqual((text, count), ('MATRIX3Q InverseOf(const MATRIX3Q &mat) SLY2_ASM_LABEL("InvertMatrix3ByValue");\n', 1))

    def test_a_unit_that_passes_a_rotation_result_pointer_keeps_the_name(self):
        text, count = stage_sly2.inverse_by_value('extern "C" void LoadRotateMatrixRad(M3 *, float, QW);\n')
        self.assertEqual(count, 0)

    def test_a_unit_that_passes_two_pointers_keeps_the_inverse_name(self):
        text, count = stage_sly2.inverse_by_value("void InvertMatrix4Affine(float *, float *);\n")
        self.assertEqual(count, 0)

    def test_gnu_minimum_and_maximum_of_expressions_become_conditionals(self):
        text, count = stage_sly2.standard_min_max("x = a->b[1] <? c[d]; y = e >? (g - h);")
        self.assertEqual((text, count), ("x = ((a->b[1] < c[d]) ? a->b[1] : c[d]); y = ((e > (g - h)) ? e : (g - h));", 2))

    def test_a_named_return_value_becomes_a_local_that_every_return_names(self):
        text, count = stage_sly2.standard_named_returns("M f(int s) return r;\n{\n    if (s) { return; }\n}\n")
        self.assertEqual((text, count), ("M f(int s)\n{\n    M r;\n    if (s) { return r; }\n    return r;\n}\n", 1))

    def test_the_consoles_named_return_beside_a_host_form_is_left_alone(self):
        source = "#ifdef __mips__\nM f(int s) return r\n{\n#else\nM f(int s)\n{\n#endif\n}\n"
        self.assertEqual(stage_sly2.standard_named_returns(source), (source, 0))

    def test_a_variable_with_c_linkage_somewhere_has_it_everywhere(self):
        text, count = stage_sly2.one_linkage('extern int g;\nextern "C" int g;\n')
        self.assertEqual((text, count), ('extern "C" int g;\nextern "C" int g;\n', 1))

    def test_a_function_of_assembly_becomes_a_declaration_and_the_others_stay(self):
        text, count = stage_sly2.without_assembly_functions(
            'void a(int x)\n{\n    if (x) {\n        register int r asm("vf1");\n    }\n}\nvoid b() { c(); }\n')
        self.assertEqual((text, count), ("void a(int x);\nvoid b() { c(); }\n", 1))

    def test_address_integers_become_pointer_wide_and_assertion_macros_are_defined(self):
        text = stage_sly2.widen_address_integers(TYPES)
        self.assertIn("typedef __INTPTR_TYPE__ sptr;", text)
        self.assertIn("#define SLY2_OFFSET_CHECK(type, field, offset)", text)
        self.assertTrue(text.rstrip().endswith("#endif"))

    def test_a_types_header_without_the_expected_text_is_refused(self):
        with self.assertRaises(RuntimeError):
            stage_sly2.widen_address_integers("typedef int sptr;\n")

    def test_sizeof_padding_is_dropped(self):
        text, count = stage_sly2.drop_sizeof_padding("struct A : SO {\n    u8 unknown_0x150[0x184 - sizeof(SO)];\n    s32 x;\n};\n")
        self.assertEqual(count, 1)
        self.assertIn("padding unknown_0x150 to 0x184 dropped", text)
        self.assertIn("s32 x;", text)

    def test_fixed_padding_is_kept(self):
        text, count = stage_sly2.drop_sizeof_padding("    u8 pad[0x34];\n")
        self.assertEqual((text, count), ("    u8 pad[0x34];\n", 0))

    def test_layout_assertions_are_dropped_in_both_spellings(self):
        text, count = stage_sly2.drop_layout_assertions(
            "typedef char check_A_size[(sizeof(A) == 0x1C) ? 1 : -1];\nint x;\n  typedef char check_B[sizeof(B) == 4 ? 1 : -1];\n")
        self.assertEqual(count, 2)
        self.assertIn("int x;", text)
        self.assertNotIn("check_", text)


class UnitRewriteTest(unittest.TestCase):
    def adapt(self, text, name="a.cpp"):
        return stage_sly2.adapt_unit(text, name)

    def test_gcc_min_and_max_on_plain_operands_become_conditionals(self):
        text, counts = self.adapt("static inline float GMin(float a, float b) { return a <? b; }\n"
                                  "static inline float GMax(float a, float b) { return a >? b; }\n")
        self.assertIn("return ((a < b) ? a : b);", text)
        self.assertIn("return ((a > b) ? a : b);", text)
        self.assertEqual(counts, {"gcc min and max": 2})

    def test_gcc_min_and_max_on_calls_or_compound_assignment_are_left_alone(self):
        text = "x = f(a) <? b;\ny >?= z;\n"
        self.assertEqual(self.adapt(text), (text, {}))

    def test_a_call_with_no_declaration_gets_one_in_the_language_of_the_file(self):
        text, counts = self.adapt("float f(float v) { return -fabsf(v); }\n", "a.cpp")
        self.assertTrue(text.startswith('extern "C" float fabsf(float);\n'))
        self.assertEqual(counts, {"libc declarations": 1})
        c_text, _ = self.adapt("char *g(char *d, char *s) { return strcpy(d, s); }\n", "a.c")
        self.assertTrue(c_text.startswith("char *strcpy(char *, const char *);\n"))

    def test_a_declared_function_is_not_declared_again(self):
        text = 'extern "C" float fabsf(float);\nfloat f(float v) { return fabsf(v); }\n'
        self.assertEqual(self.adapt(text), (text, {}))
        for declaration in ('char *strcpy(char *, char *);', 'extern "C" char* strcpy(char* d, const char* s);',
                            'extern char *strcpy(char *, const char *);'):
            text = declaration + "\nvoid f(char *a, char *b) { strcpy(a, b); }\n"
            self.assertEqual(self.adapt(text, "a.c"), (text, {}), declaration)

    def test_a_call_that_looks_like_a_declaration_does_not_count_as_one(self):
        for body in ("return strcpy(a, b);", "x = strcpy(a, b);", "(void)strcpy(a, b);"):
            text = "void f(char *a, char *b) {\n    %s\n}\n" % body
            adapted, counts = self.adapt(text, "a.c")
            self.assertEqual(counts, {"libc declarations": 1}, body)

    def test_operator_new_takes_a_size_t_and_the_games_main_is_renamed(self):
        text, counts = self.adapt("inline void *operator new(unsigned int cb, SLOTHEAP *p) { return 0; }\n"
                                  "int main(int argc, char **argv) { return 0; }\n")
        self.assertIn("operator new(__SIZE_TYPE__ cb, SLOTHEAP *p)", text)
        self.assertIn("int sly2_game_main(int argc, char **argv)", text)
        self.assertEqual(counts, {"operator new size": 1, "game main renamed": 1})


class HostFactoryTest(unittest.TestCase):
    FACTORY = ("struct Obj { int first; int second; int pad0x8; void *vtable; };\n"
               "extern \"C\" void *__builtin_new(unsigned int);\n"
               "extern char D_002CE2F8[];\n"
               "Obj *func_001129A8()\n{\n"
               "    Obj *object = (Obj *)__builtin_new(0x70);\n"
               "    object->vtable = D_002CE2F8;\n"
               "    object->first = 0;\n"
               "    return object;\n}\n")
    LENGTHS = {"D_002CE2F8": 100}

    def test_vtable_lengths_come_from_the_definitions(self):
        text = "void *D_002CE2F8[100] = {0, 0};\nvoid *g_vtableLight[104] = {0};\nchar other[3];\n"
        self.assertEqual(stage_sly2.vtable_lengths([text]), {"D_002CE2F8": 100, "g_vtableLight": 104})

    def test_an_edit_that_joins_a_cut_table_gives_its_whole_length(self):
        relative = "data/new_100008_2d77d8_2d77d8.cpp"
        old = stage_sly2.TYPED_EDITS[relative][0][0]
        self.assertTrue(re.search(r"g_vtableHub\\\[43", old), old[:80])
        joined = "".join(replacement if isinstance(replacement, str) else replacement(None) for _, replacement, _ in stage_sly2.TYPED_EDITS[relative])
        self.assertEqual(stage_sly2.vtable_lengths([joined])["g_vtableHub"], 166)

    def test_the_vptr_is_set_from_the_whole_table_after_the_stores(self):
        text, count = stage_sly2.host_factory(self.FACTORY, self.LENGTHS)
        self.assertEqual(count, 1)
        self.assertIn("__builtin_new(0x70 * 2)", text)
        self.assertLess(text.index("object->first = 0;"), text.index("sly2_host_object(object, 0x70 * 2);"))
        self.assertLess(text.index("sly2_host_object(object, 0x70 * 2);"), text.index("sly2_host_set_vptr_sized(object, (void *const *)D_002CE2F8, 100);"))
        self.assertLess(text.index("sly2_host_set_vptr_sized(object"), text.rindex("return object;"))

    def test_an_object_is_cleared_before_a_constructor_that_fills_it(self):
        factory = self.FACTORY.replace("    object->vtable", "    Blot_Construct((struct BLOTVIEW *)object);\n    object->pvtbl")
        text, _ = stage_sly2.host_factory(factory.replace("object->first = 0", "object->psidebag = 0"), self.LENGTHS)
        self.assertLess(text.index("sly2_host_object(object, 0x70 * 2);"), text.index("Blot_Construct("))
        self.assertNotIn("object->psidebag", text)

    def test_a_host_form_or_an_unknown_table_is_left_alone(self):
        self.assertEqual(stage_sly2.host_factory("#ifndef __mips__\n" + self.FACTORY, self.LENGTHS), ("#ifndef __mips__\n" + self.FACTORY, 0))
        self.assertEqual(stage_sly2.host_factory(self.FACTORY, {}), (self.FACTORY, 0))


class VariableArgumentsTest(unittest.TestCase):
    def adapt(self, text):
        return stage_sly2.adapt_unit(text, "sdk/example.c")

    def test_a_format_variadic_asks_for_format_slots(self):
        text, counts = self.adapt("int f(const char *format, ...) {\n    char *args = (char *)__builtin_next_arg(format) - 56;\n"
                                  "    return _vformat(0, 0, 0, format, args);\n}\n")
        self.assertIn("(char *)SLY2_FORMAT_ARGUMENTS(format);", text)
        self.assertNotIn("__builtin_next_arg", text)
        self.assertTrue(text.startswith('#include "sly2_host_varargs.h"\n'))
        self.assertEqual(counts["variable arguments"], 1)

    def test_a_consumer_before_the_call_still_makes_it_a_format(self):
        text, _ = self.adapt("void f(int format, ...) {\n    _vformat(0, 0, 0, format, (char *)__builtin_next_arg(format) - 56);\n}\n")
        self.assertIn("SLY2_FORMAT_ARGUMENTS(format)", text)

    def test_any_other_variadic_reads_pointer_slots(self):
        text, _ = self.adapt("void f(void *a, ...) {\n    char *ap = (char *)__builtin_next_arg(a) - 32;\n    g(ap);\n}\n")
        self.assertIn("(char *)SLY2_POINTER_ARGUMENTS(a);", text)

    def test_a_source_without_variable_arguments_is_left_alone(self):
        text, counts = self.adapt("int f(void) { return 1; }\n")
        self.assertEqual(text, "int f(void) { return 1; }\n")
        self.assertNotIn("variable arguments", counts)


class RegisterAddressTest(unittest.TestCase):
    def adapt(self, text, relative="sdk/example.cpp"):
        return stage_sly2.adapt_unit(text, relative)

    def test_a_cast_of_a_register_constant_becomes_the_same_place_in_the_host_block(self):
        text, counts = self.adapt("void f(void) { *(volatile u32 *)0x1000F590 = *(volatile unsigned *)0x1000F520 | 1; }\n")
        self.assertIn("*(volatile u32 *)SLY2_MMIO(0x1000F590) = *(volatile unsigned *)SLY2_MMIO(0x1000F520) | 1;", text)
        self.assertTrue(text.startswith('#include "sly2_host_mmio.h"\n'))
        self.assertEqual(counts["register addresses"], 2)

    def test_the_gs_registers_and_the_end_of_the_range(self):
        text, _ = self.adapt("void f(void) { *(volatile u64 *)0x12001000 = 0x200; *(s64 *)0x12002000 = 1; }\n")
        self.assertIn("(volatile u64 *)SLY2_MMIO(0x12001000)", text)
        self.assertIn("(s64 *)0x12002000", text)

    def test_a_constant_that_is_a_value_and_not_cast_to_a_pointer_is_left_alone(self):
        text, counts = self.adapt("void f(s64 *tag) { *(s64 *)tag = 0x10000000; *tag |= 0x11000000; }\n")
        self.assertNotIn("SLY2_MMIO", text)
        self.assertNotIn("register addresses", counts)

    def test_the_dma_channel_table_of_typed_pointers_points_into_the_host_block(self):
        table = "DMACHANNEL *g_apdmachanRegisters[12] = {(DMACHANNEL *)0x10008000, (DMACHANNEL *)0x10009000, 0, 0};\n"
        text, counts = self.adapt(table, "data/sdk.cpp")
        self.assertIn("{(DMACHANNEL *)SLY2_MMIO(0x10008000), (DMACHANNEL *)SLY2_MMIO(0x10009000), 0, 0}", text)
        self.assertEqual(counts["register addresses"], 2)

    def test_the_dma_channel_handles_become_pointers(self):
        text, counts = self.adapt("s32 sceDmaGetChan(s32);\nextern s32 g_2de59c;\nextern s32 other;\n")
        self.assertIn("void *sceDmaGetChan(s32);", text)
        self.assertIn("extern void *g_2de59c;", text)
        self.assertIn("extern s32 other;", text)
        self.assertEqual(counts["DMA channel handles"], 2)


class HostMacroTest(unittest.TestCase):
    def test_the_staged_types_header_includes_the_hosts_definitions_of_the_decompilations_address_macros(self):
        widened = stage_sly2.widen_address_integers("#ifndef X\ntypedef s32 sptr;\ntypedef u32 uptr;\n#endif\n")
        self.assertIn('#include "sly2_host_ee.h"', widened)
        self.assertLess(widened.index("__INTPTR_TYPE__"), widened.index("sly2_host_ee.h"))

    def test_the_host_header_defines_every_macro_the_decompilation_lets_a_host_replace(self):
        header = (stage_sly2.HOST_HELPERS / "sly2_host_ee.h").read_text()
        for macro in ("EE_REGISTER", "DMA_ADDRESS", "EE_UNCACHED", "EE_MEMORY_END"):
            self.assertIn("#define %s(" % macro if macro != "EE_MEMORY_END" else "#define EE_MEMORY_END", header)

    def test_the_host_header_is_copied_into_the_staged_include_directory(self):
        self.assertIn("sly2_host_ee.h", stage_sly2.HOST_HELPER_FILES)


class StageableHandlerTest(unittest.TestCase):
    def test_the_interrupt_handlers_listed_as_blockers_are_counted_as_plain(self):
        rows = [({"name": "VBlankS_Interrupt__Fi", "file": "gs/x.cpp"}, "blocker-with-c"),
                ({"name": "ResetGs__Fv", "file": "gs/x.cpp"}, "blocker-with-c"),
                ({"name": "Other__Fv", "file": "gs/y.cpp"}, "blocker-with-c"),
                ({"name": "Plain__Fv", "file": "gs/x.cpp"}, "plain")]
        self.assertEqual([name for _, name in stage_sly2.with_stageable_handlers(rows)], ["plain", "plain", "blocker-with-c", "plain"])


class TypedEditsTest(unittest.TestCase):
    def test_the_allocators_edits_apply_to_the_text_they_know(self):
        unit = stage_sly2.ALLOCATOR_FILE
        edit_file = sly2_edit_blocks.DIRECTORY / (unit.replace("/", "@") + ".edit")
        text = "".join(old for old, _ in sly2_edit_blocks.BLOCK.findall(edit_file.read_text()))
        edited, applied = stage_sly2.apply_typed_edits(text, unit)
        self.assertEqual(applied, len(stage_sly2.TYPED_EDITS[unit]))
        self.assertIn("(sptr)sly2_host_heap_begin() & ~0xF", edited)
        self.assertNotIn("_1AE168", edited)

    def test_a_file_that_changed_is_left_alone_and_counted(self):
        text, applied = stage_sly2.apply_typed_edits("int nothing_like_the_allocator;\n", stage_sly2.ALLOCATOR_FILE)
        self.assertEqual((text, applied), ("int nothing_like_the_allocator;\n", 0))

    def test_a_file_with_no_edits_is_untouched(self):
        self.assertEqual(stage_sly2.apply_typed_edits("int x;\n", "other/file.cpp"), ("int x;\n", 0))

    def test_an_undefined_retail_address_cast_to_a_pointer_becomes_a_placeholder(self):
        stage_sly2.PLACEHOLDER_CASTS.clear()
        stage_sly2.PLACEHOLDER_CASTS["data/table.cpp"] = {0x2BD4C8}
        try:
            text, count = stage_sly2.placeholder_data("void *table[2] = {(void *)0x2bd4c8, (void *)6};\n", "data/table.cpp")
        finally:
            stage_sly2.PLACEHOLDER_CASTS.clear()
        self.assertEqual(count, 1)
        self.assertIn("(void *)sly2_host_data_2BD4C8, (void *)6", text)
        self.assertIn('extern "C" __attribute__((weak)) char sly2_host_data_2BD4C8[256] = {};', text)

    def test_a_file_with_no_undefined_cast_is_untouched(self):
        self.assertEqual(stage_sly2.placeholder_data("int x;\n", "data/other.cpp"), ("int x;\n", 0))


class TypedEditsAgainstTheCheckoutTest(unittest.TestCase):
    """The keyed edits do nothing once their text changes (they refuse and the file is staged as it is): against a real checkout every
    one must still apply, or the host build silently runs retail's pointer arithmetic."""

    @staticmethod
    def checkout():
        candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
        return candidate if (candidate / sly2.MANIFEST).exists() else None

    def test_every_edit_applies_to_the_checkouts_text(self):
        source = self.checkout()
        if source is None:
            self.skipTest("needs a sly2-decomp checkout")
        for file, edits in stage_sly2.TYPED_EDITS.items():
            location = source / file if file.startswith("include/") else source / "src" / file
            if not location.exists():  # a unit the decompilation has only as a draft (staged from nonmatching/)
                location = source / "nonmatching" / file
            _, applied = stage_sly2.apply_typed_edits(location.read_text(errors="replace"), file)
            self.assertEqual(applied, len(edits), file)


class XfmPaddingTest(unittest.TestCase):
    def test_a_view_of_an_xfm_derived_from_lo_leaves_a_host_xfm_s_bytes(self):
        for size in ("0x90", "0xE0 - 0x50"):
            text = stage_sly2.widen_xfm_padding("struct TN : LO {\n    u8 unknown_0x50[%s];\n    int first;\n};\n" % size)
            self.assertIn("u8 unknown_0x50[0x98] __attribute__((aligned(8)));", text)

    def test_the_bytes_of_an_xfm_s_own_class_follow_it(self):
        text = stage_sly2.widen_xfm_padding("struct CLUE : LO {\n    u8 unknown_0x50[0xB0];\n};\n")
        self.assertIn("u8 unknown_0x50[0xB8]", text)

    def test_bytes_that_end_before_an_xfm_does_are_left_alone(self):
        text = "struct SMALL : LO {\n    u8 unknown_0x50[0x10];\n};\n"
        self.assertEqual(stage_sly2.widen_xfm_padding(text), text)

    def test_other_padding_after_lo_is_left_alone(self):
        text = "struct BRK : LO {\n    u8 unknown_0x50[0x148 - 0x50];\n};\n"
        self.assertEqual(stage_sly2.widen_xfm_padding(text), text)


class BspWalkEndTest(unittest.TestCase):
    def test_retail_s_no_end_address_does_not_stop_a_host_walk(self):
        source = ("typedef unsigned u32; typedef __INTPTR_TYPE__ sptr; typedef __UINTPTR_TYPE__ uptr; struct BSP { BSP *child; };\n"
                  "int Depth(BSP *pbsp, BSP *pbspMax) {\n" + stage_sly2.BSP_NO_END % {"end": "pbspMax", "node": "BSP"} +
                  "    int depth = 0;\n    while (pbsp) { depth++; pbsp = pbsp->child < pbspMax ? pbsp->child : 0; }\n    return depth;\n}\n"
                  "int main() { static BSP nodes[2] = {{&nodes[1]}, {0}}; return Depth(nodes, (BSP *)0x7FFFFFFF) == 2 && Depth(nodes, &nodes[1]) == 1 ? 0 : 1; }\n")
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory) / "walk"
            subprocess.run(["clang++", "-x", "c++", "-", "-o", str(program)], input=source, text=True, check=True)
            self.assertEqual(subprocess.run([str(program)]).returncode, 0)


class PointerArrayTest(unittest.TestCase):
    def test_a_request_for_pointers_takes_the_host_s_size(self):
        text, count = stage_sly2.widen_pointer_arrays("    req.cb = cgeom << 2;\n    req.cbAlign = 0x10;\n    SO **apso = (SO **)PvAllocStack(&req);\n")
        self.assertEqual(count, 1)
        self.assertIn("req.cb = cgeom * (int)sizeof(void *);", text)

    def test_an_argument_for_pointers_takes_the_host_s_size(self):
        text, _ = stage_sly2.widen_pointer_arrays("ACT **apact = (ACT **)PvAllocStack(&req, cact * 4);\n")
        self.assertIn("(&req, cact * (int)sizeof(void *));", text)

    def test_an_array_of_words_keeps_its_size(self):
        text = "    req.cb = pcrv->ccv * 4;\n    req.cbAlign = 0x10;\n    pcrv->au = (f32 *)PvAllocSwImpl(&req);\n"
        self.assertEqual(stage_sly2.widen_pointer_arrays(text), (text, 0))


class HostSoundUnitsTest(unittest.TestCase):
    def test_a_queued_callbacks_argument_is_as_wide_as_a_pointer(self):
        text, count = stage_sly2.widen_callback_arguments(
            "void QueueSwCallback(SW *, void *, PMFARG, int);\n"
            "void QueueSwCallbackOnce(struct SW *psw, void *plo, PMFARG pmfArg, s32 arg)\n{\n}\n"
            "void CancelSwCallbacks(SW *, unsigned, SO *, PMFARG, int);\n")
        self.assertEqual(count, 3)
        self.assertEqual(text.count("sptr"), 3)
        self.assertNotRegex(text, r"\b(int|s32)\b")

    def test_a_callback_argument_that_is_a_pointer_already_is_left(self):
        text = "void QueueSwCallback(void *, BLOT *, PMFARG, void *);\n    QueueSwCallback(psw, so, PMF_ARG(D, D.v), 0);\n"
        self.assertEqual(stage_sly2.widen_callback_arguments(text), (text, 0))

    def test_the_sound_transport_and_its_data_are_left_out_and_the_wrappers_stay(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "decomp"
            (source / "include").mkdir(parents=True)
            (source / "include" / "types.h").write_text(TYPES)
            (source / "src" / "sdk").mkdir(parents=True)
            (source / "src" / "data").mkdir(parents=True)
            transport = "sdk/snd_FlushSoundCommands.cpp"
            wrapper = "sdk/snd_StopSound.cpp"
            data = "data/sdk.cpp"
            for file in (transport, wrapper, data):
                (source / "src" / file).write_text("int x;\n")
            out = Path(directory) / "out"
            out.mkdir()
            report = stage_sly2.stage(source, out, [(row(transport), "plain"), (row(wrapper), "plain")])
            self.assertEqual(report["left_out_reasons"], {stage_sly2.REASON_HOST_SOUND: 2})
            self.assertEqual(sorted(report["left_out"]), [data, transport])
            self.assertTrue((out / "staged" / "src" / wrapper).exists())
            self.assertFalse((out / "staged" / "src" / transport).exists())
            self.assertFalse((out / "staged" / "src" / data).exists())

    def test_every_left_out_sound_unit_is_a_file_the_host_module_replaces(self):
        for file in stage_sly2.HOST_SOUND_UNITS:
            self.assertTrue(file.startswith(("sdk/", "data/")), file)


class EmptyPollTest(unittest.TestCase):
    def test_an_empty_loop_on_a_global_calls_the_host_poll(self):
        text, counts = stage_sly2.adapt_unit("void f(void)\n{\n    while (g_2deb20 == 0) {\n    }\n}\n", "frm/example.cpp")
        self.assertIn("while (g_2deb20 == 0) { sly2_host_poll(); }", text)
        self.assertIn('extern "C" void sly2_host_poll(void);', text)
        self.assertEqual(counts["empty poll loops"], 1)

    def test_a_loop_with_a_call_or_a_body_is_left_alone(self):
        text, counts = stage_sly2.adapt_unit("void f(void)\n{\n    while (g() != 0) {\n    }\n    while (x) {\n        y();\n    }\n}\n", "frm/example.cpp")
        self.assertNotIn("sly2_host_poll", text)
        self.assertNotIn("empty poll loops", counts)


class HostDraftUnitsTest(unittest.TestCase):
    DRAFT = "sdk/sceGsSetDefClear.c"

    def stage(self, matched):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        source = Path(directory.name) / "decomp"
        (source / "include").mkdir(parents=True)
        (source / "include" / "types.h").write_text(TYPES)
        (source / "src" / "sdk").mkdir(parents=True)
        (source / "nonmatching" / "sdk").mkdir(parents=True)
        (source / "nonmatching" / self.DRAFT).write_text("int draft;\n")
        if matched:
            (source / "src" / self.DRAFT).write_text("int matched;\n")
        out = Path(directory.name) / "out"
        out.mkdir()
        return stage_sly2.stage(source, out, []), out / "staged" / "src" / self.DRAFT

    def test_a_near_miss_draft_stands_in_for_a_function_that_is_still_assembly(self):
        report, staged = self.stage(matched=False)
        self.assertEqual(report["host_drafts"], [self.DRAFT])
        self.assertEqual(staged.read_text().strip(), "int draft;")

    def test_the_matched_function_wins_once_the_decompilation_has_it(self):
        report, _ = self.stage(matched=True)
        self.assertEqual(report["host_drafts"], [])

    def test_the_named_drafts_start_with_the_two_functions_StartupGs_reaches(self):
        self.assertEqual(sorted(stage_sly2.HOST_DRAFT_UNITS[:2]), ["sdk/sceGsSetDefClear.c", "sdk/sceGsSetDefDispEnv.cpp"])

    def test_near_misses_that_score_low_are_drafts_too(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "nonmatching").mkdir()
            (Path(directory) / "nonmatching" / "MANIFEST.tsv").write_text(
                "address\tname\tsize\tfile\tscore\n0X1\tclose\t8\ta/close.cpp\t9\n0X2\tfar\t8\ta/far.cpp\t31\n0X3\tnone\t8\ta/none.cpp\tx\n")
            self.assertEqual(stage_sly2.near_miss_drafts(Path(directory)), ["a/close.cpp"])


class HelperDriftTest(unittest.TestCase):
    def test_helper_names_are_the_static_inline_definitions(self):
        text = "static inline float Sqrt(float x)\n{\n}\nstatic inline QW *Pointer(void)\n{\n}\nint other(void);\n"
        self.assertEqual(stage_sly2.helper_names(text), {"Sqrt", "Pointer"})

    def test_a_helper_the_port_lacks_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "include").mkdir()
            (source / "include" / "ps2inline.h").write_text("static inline float Sqrt(float x)\n{\n}\n"
                                                           "static inline QW NewHelper(QW q)\n{\n}\n")
            self.assertEqual(stage_sly2.helpers_without_host_version(source), ["NewHelper"])

    def test_the_current_host_headers_cover_a_header_with_their_own_helpers(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "include").mkdir()
            names = stage_sly2.helper_names((stage_sly2.HOST_HELPERS / "ps2inline.h").read_text())
            (source / "include" / "ps2inline.h").write_text("".join("static inline QW %s(QW q)\n{\n}\n" % name
                                                                    for name in sorted(names)))
            self.assertEqual(stage_sly2.helpers_without_host_version(source), [])


class StageTest(unittest.TestCase):
    def make_checkout(self, directory):
        root = Path(directory) / "decomp"
        (root / "include").mkdir(parents=True)
        (root / "include" / "types.h").write_text(TYPES)
        (root / "include" / "ps2inline.h").write_text("asm\n")
        (root / "include" / "vu0inline.h").write_text("asm\n")
        (root / "include" / "thing.h").write_text("struct A { int x; };\ntypedef char check_A[(sizeof(A) == 4) ? 1 : -1];\n")
        for name, text in (("src/lo/a.cpp", "int a() { return 1; }\n"), ("src/lo/b.cpp", "int b() { return 2; }\n"),
                           ("src/data/d.cpp", "int g_table[4] = {1, 2, 3, 4};\n"),
                           ("src/rodata/own_asm.cpp", 'void f() { asm("nop"); }\n')):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        return root

    def test_stages_selected_sources_and_rewrites_the_headers(self):
        with tempfile.TemporaryDirectory() as directory:
            source = self.make_checkout(directory)
            out = Path(directory) / "out"
            out.mkdir()
            report = stage_sly2.stage(source, out, [(row("lo/a.cpp"), "plain"), (row("lo/b.cpp"), "blocker-with-c")])
            staged = out / "staged"
            self.assertTrue((staged / "src" / "lo" / "a.cpp").is_file())
            self.assertFalse((staged / "src" / "lo" / "b.cpp").exists())
            self.assertIn("__INTPTR_TYPE__", (staged / "include" / "types.h").read_text())
            self.assertEqual((staged / "include" / "ps2inline.h").read_text(), "asm\n")  # the checkout's own host forms are used
            self.assertTrue((staged / "include" / "sly2_host_float.h").is_file())
            self.assertNotIn("check_A", (staged / "include" / "thing.h").read_text())
            self.assertTrue((staged / "src" / "data" / "d.cpp").is_file())
            self.assertFalse((staged / "src" / "rodata" / "own_asm.cpp").exists())
        self.assertEqual((report["staged_files"], report["left_out_files"], report["layout_assertions_dropped"]), (1, 2, 1))
        self.assertEqual(report["staged_data_files"], 1)

    def test_staging_twice_starts_from_a_clean_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            source = self.make_checkout(directory)
            out = Path(directory) / "out"
            out.mkdir()
            stage_sly2.stage(source, out, [(row("lo/a.cpp"), "plain"), (row("lo/b.cpp"), "plain")])
            stage_sly2.stage(source, out, [(row("lo/a.cpp"), "plain"), (row("lo/b.cpp"), "blocker-with-c")])
            self.assertFalse((out / "staged" / "src" / "lo" / "b.cpp").exists())

    @unittest.skipUnless(shutil.which("clang"), "needs Clang")
    def test_check_reports_the_units_that_fail_on_a_host(self):
        with tempfile.TemporaryDirectory() as directory:
            staged = Path(directory) / "staged"
            (staged / "include").mkdir(parents=True)
            (staged / "src" / "lo").mkdir(parents=True)
            (staged / "src" / "lo" / "good.cpp").write_text("int good() { return 1; }\n")
            (staged / "src" / "lo" / "bad.cpp").write_text("unsigned bad(void* p) { return (unsigned)p; }\n")
            result = stage_sly2.check(staged)
        self.assertEqual((result["units"], result["clean"]), (2, 1))
        self.assertEqual(list(result["failed"]), ["lo/bad.cpp"])


class AsmLabelTest(unittest.TestCase):
    def test_a_member_or_function_declaration_with_an_asm_label_is_not_assembly(self):
        for text in ('void Init(CPair *) asm("PairHandle_Init");', '    PairHandle &operator=(CPair *) asm("PairHandle_Assign");',
                     'void Load(EXPLG *, void *) __asm__("Load");'):
            self.assertIsNone(stage_sly2.LOCAL_ASSEMBLY.search(stage_sly2.without_asm_labels(text)), text)

    def test_an_asm_statement_stays_assembly(self):
        for text in ('  asm("sync");', '  if (ready) asm("sync");', '    else asm("nop");'):
            self.assertIsNotNone(stage_sly2.LOCAL_ASSEMBLY.search(stage_sly2.without_asm_labels(text)), text)

    def test_a_staged_label_goes_through_the_prefix_macro(self):
        text = stage_sly2.prefix_asm_labels('struct S {\n    S() asm("CStackFrame_Construct");\n};\n')
        self.assertIn('SLY2_ASM_LABEL("CStackFrame_Construct")', text)
        self.assertTrue(text.startswith('#include "asmlabel.h"'))

    def test_a_file_without_a_label_is_left_as_it_is(self):
        self.assertEqual(stage_sly2.prefix_asm_labels("int x;\n"), "int x;\n")


class TypedEditsTableTest(unittest.TestCase):
    def test_no_file_has_two_entries(self):
        """A duplicate key of the dictionary would silently drop the first entry."""
        import re
        source = Path(stage_sly2.__file__).read_text()
        table = source[source.index("TYPED_EDITS = {"):source.index("def apply_typed_edits")]
        keys = re.findall(r'^    "([^"]+)": \[', table, re.MULTILINE)
        self.assertEqual([key for key in set(keys) if keys.count(key) > 1], [])


class Vu1EntryPointsTest(unittest.TestCase):
    def test_an_entry_point_is_its_number(self):
        self.assertEqual(stage_sly2.vu1_entry_points("Call(vifs, VU1_ENTRY_C0); Call(vifs, D_00003AB0);")[0],
                         "Call(vifs, ((char *)0xC0)); Call(vifs, ((char *)0x3AB0));")

    def test_its_declaration_goes_and_the_others_stay(self):
        self.assertEqual(stage_sly2.vu1_entry_points("extern char VU1_START_0[], g_name[];\nextern char D_00001AA0[];\n")[0].split(),
                         ["extern", "char", "g_name[];"])


class ClassOffsetsTest(unittest.TestCase):
    def offsets_of(self, members, records=""):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "include").mkdir()
            (Path(directory) / "include" / "thing.h").write_text(records + "struct THING {\n%s\n};\n" % members)
            units, _ = stage_sly2.class_offset_units(Path(directory))
        return re.findall(r"\{(0x[0-9A-F]+), \(int\)__builtin_offsetof\(THING, ([\w\[\].]+)\)", "".join(units.values()))

    def test_each_element_of_a_pointer_array_has_an_offset(self):
        self.assertEqual(self.offsets_of("    /* 0x10 */ PART *apart[2];"), [("0x10", "apart"), ("0x14", "apart[1]")])

    def test_the_members_of_a_record_have_offsets(self):
        self.assertEqual(self.offsets_of("    /* 0x10 */ PART part;\n    /* 0x18 */ s32 n;", "struct PART {\n    /* 0x0 */ LO *plo;\n    /* 0x4 */ s32 state;\n};\n"),
                         [("0x10", "part"), ("0x14", "part.state"), ("0x18", "n")])

    def test_a_record_that_counts_from_its_owner_is_left_whole(self):
        self.assertEqual(self.offsets_of("    /* 0x10 */ PART part;", "struct PART {\n    /* 0x10 */ LO *plo;\n    /* 0x14 */ s32 state;\n};\n"),
                         [("0x10", "part")])

    def test_a_packed_member_has_an_offset(self):
        self.assertEqual(self.offsets_of("    /* 0x0 */ f32 w;\n    /* 0x4 */ ASEG *paseg __attribute__((packed));"), [("0x0", "w"), ("0x4", "paseg")])

    def test_a_method_has_none(self):
        self.assertEqual(self.offsets_of("    /* 0x0 */ f32 w;\n    /* 0x4 */ virtual void Method(int first);"), [("0x0", "w")])


if __name__ == "__main__":
    unittest.main()
