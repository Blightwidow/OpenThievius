# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stage the host-ready part of sly2-decomp for the native port's 64-bit build.

    python3 port/tools/stage_sly2.py --source DIR --out DIR [--check] [--json]

The decompilation is never edited (docs/port/DESIGN.md). This copies what a host compiler can take
into <out>/staged/ and rewrites the copy, the way compile_decomp_host32.py does for Sly 1. It is a
skeleton: it stages only the plain C of `sly2.py hostable` and says what it left out and why.

Selection. A source file is staged when every matched function it holds is plain or uses only the
shared inline-assembly helpers (`sly2.py hostable`: plain, helper-vu, helper-mmi, helper-system) and it
carries no assembly of its own. A file holding a function that is also a blocker is left out.

Data. The source files of src/ that hold no matched function (src/data and src/rodata: the globals and
literals the decompilation defines in C) are staged too, since the code refers to them; a link has nothing to
resolve those names with otherwise. The same rule about assembly of their own applies.

Rewrites, each keyed to the text it expects and refusing to run when that text is gone:

    types.h        sptr and uptr become as wide as a pointer (docs/PORTING.md in sly2-decomp)
    padding        a member that pads to a retail offset from sizeof of its base, `u8 pad[0x184 -
                   sizeof(SO)];`, is dropped: the host's base is larger, so the array would have a
                   negative size, and nothing may rely on retail's offsets there
    assertions     a `typedef char check_X[...]` layout assertion is dropped from the headers: it asserts retail's
                   layout, which a host does not have (some are behind `__mips__`, some are not), and the
                   macros SLY2_SIZE_CHECK and SLY2_OFFSET_CHECK, which only lo.h defines and only for the EE,
                   are defined empty in types.h so the headers that use them still compile
    include_asm.h  INCLUDE_ASM(address), which marks a function not matched yet for the decompilation's own build to
                   fill in with assembly, becomes empty: the function is then a missing symbol, not an assembler error
    source files   small mechanical fixes of what clang rejects and gcc 2.95 took, each on plain operands or one named
                   function and counted in the report: GCC's `a <? b` and `a >? b` become conditionals, a call of
                   fabsf or strcpy with no declaration gets one, `operator new(unsigned int, ...)` takes a size_t, and the
                   game's own `main` is renamed sly2_game_main so it cannot clash with the port's
    registers      a cast of a constant in the console's register space (`*(volatile u32 *)0x1000F590`: the DMA channels, the DMA
                   controller, the interrupt controller, the IPU, the GS) becomes the same place in a block of host memory
                   (`SLY2_MMIO(0x1000F590)`, include/sly2_host_mmio.h) that the device model in port/sly2/host/mmio.cpp
                   gives its behaviour: a 64-bit macOS host cannot map those addresses. The table of the DMA channels'
                   register blocks holds pointers into it, and sceDmaGetChan and the variables that keep its result are
                   pointers
    DMA addresses  a pointer the game writes into the address field of a DMA tag (`(s64)(sptr)pqw << 32`: AddDmaRefs,
                   AddDmaCall) and the start of a buffer that DMAS_DetachCopy keeps in an unsigned (which the display-list
                   records hold as the chain addresses dmas-dzg writes into tags) become SLY2_DMA_ADDRESS(...), the
                   synthetic 31-bit address of port/sly2/host/dma_address.h; the transfer call that takes a tag address
                   (func_00241728) takes the pointer. Known sites left as they are: SaveSprBuf's argument list (the
                   pointers pass through ints) and the uncached alias `| 0x20000000` (SaveSprBuf, CMpeg_Start)
    handlers       the interrupt handlers VBlankS_Interrupt and ResetGs, which the decompilation lists as blockers (retail ends them
                   with `sync; ei`, which the shared helpers MemoryBarrier and EnableInterrupts stand for), are counted as plain:
                   the host kernel calls a handler as a function, and their file (the game's GS and frame code) is staged
    allocator      the game's heap allocator (src/memcard-memory) is a bump allocator over the range from the image's end to 0x02000000 in
                   32-bit integers: its cursors, the saved tops and what it returns become sptr, the names retail spells with the
                   address of the caller's file (g_2f6384_1AE168) become the one name, its start-up takes the range from
                   port/sly2/host/heap.cpp, one registered block, and its stubs malloc and free (they return 0 and nothing, and on a
                   host would replace the C library's) are dropped (TYPED_EDITS: all of them apply or none does)
    sound library  989snd's client (the transport that batches commands to the IOP and reads their results, and the data it keeps
                   them in) is left out: port/sly2/host/sound_services.cpp answers the commands, and the game's own
                   wrappers that only pack a command (snd_PlaySoundVolPanPMPB, snd_SetMasterVolume, ...) stay
    typed units    seven functions the decompilation declares with ints for pointers are replaced by typed versions of the
                   same few lines, only when the file is exactly the text this knows: three of the memory card (McRead,
                   McWrite, FindMemcardFile: the buffer, the result and the path pass through s32, which truncates a 64-bit
                   pointer; McWrite is `void` and relies on the EE leaving McSync's result in $v0) and two sound wrappers
                   (snd_SoundIsStillPlaying_CB and snd_SendIOPCommand21, whose callback and its argument were ints) sceDmaGetChan (a channel
                   is a pointer to its register block) and func_00241728 (the first tag of a transfer)
    varargs        a variadic function's `__builtin_next_arg(last) - N` (a char * to the first 8-byte slot of the EE's register
                   save area, which the printf core, the save path builder and the splice list read) becomes the slots built
                   from the host's own va_list (port/sly2/host/varargs.cpp): by parsing the format string where a format
                   follows, otherwise as pointer-sized slots
    helper headers include/ps2inline.h and include/vu0inline.h are replaced by the port's host
                   versions (port/sly2/host/include, with sly2_host_float.h), portable C over the PS2
                   float model; the functions that use them link against port/sly2/host/ps2_float_c.cpp

--check compiles every staged unit syntax-only with Clang for x86-64 without `__mips__`, which is the
condition a real host build has (the layout assertions are behind it), and lists what still fails.
"""

import argparse
import collections
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sly2  # noqa: E402
import width_debt  # noqa: E402

TYPES_HEADER = "include/types.h"
NARROW_ADDRESS_INTEGERS = "typedef s32 sptr;\ntypedef u32 uptr;\n"
HOST_ADDRESS_INTEGERS = "typedef __INTPTR_TYPE__ sptr;\ntypedef __UINTPTR_TYPE__ uptr;\n"
HOST_ASSERTION_MACROS = (
    "#ifndef SLY2_OFFSET_CHECK\n"
    "#define SLY2_OFFSET_CHECK(type, field, offset)\n"
    "#define SLY2_SIZE_CHECK(type, size)\n"
    "#endif\n"
)
LAYOUT_ASSERTION_TYPEDEF = re.compile(r"^[ \t]*typedef[ \t]+char[ \t]+check_\w+\[.*\];[ \t]*$", re.MULTILINE)
HOST_HELPERS = Path(__file__).resolve().parents[1] / "sly2" / "host" / "include"
HOST_HELPER_FILES = ("ps2inline.h", "vu0inline.h", "sly2_host_float.h", "sly2_host_varargs.h", "sly2_host_mmio.h", "sly2_host_dma.h")
INCLUDE_ASM_HEADER = "include/include_asm.h"
# headers the port replaces whole: the decompilation's inline assembly and its INCLUDE_ASM marker
REPLACED_HEADERS = ("include/ps2inline.h", "include/vu0inline.h", "include/vu0class.h", INCLUDE_ASM_HEADER)
LIBC_DECLARATIONS = {"fabsf": "float fabsf(float);", "strcpy": "char *strcpy(char *, const char *);"}
# a line shaped like a declaration of NAME (type words, stars, the name, an opening parenthesis), not a call or a return
DECLARATION = (r"^[ \t]*(?:extern\s+(?:\"C\"\s+)?)?(?:static\s+)?(?!return\b|else\b|if\b|while\b|do\b|case\b|goto\b)"
               r"[A-Za-z_]\w*(?:\s+\w+)*[\s*]*\b%s\s*\(")
GCC_MIN_MAX = re.compile(r"(?<![\w.>])([A-Za-z_]\w*)\s*(<\?|>\?)\s*([A-Za-z_]\w*)(?![\w(\[.])")
OPERATOR_NEW_SIZE = re.compile(r"\boperator new\(unsigned int (\w+)")
GAME_MAIN = re.compile(r"^int main\(int (\w+), int (\w+)\)", re.MULTILINE)
STAGEABLE_CLASSES = frozenset({sly2.CLASS_PLAIN, "helper-vu", "helper-mmi", "helper-system"})
SIZEOF_PADDING = re.compile(
    r"^[ \t]*u8[ \t]+(?P<name>\w+)\[[ \t]*(?P<offset>0x[0-9A-Fa-f]+|\d+)[ \t]*-[ \t]*"
    r"sizeof\([ \t]*(?:struct[ \t]+)?\w+[ \t]*\)[ \t]*\];[ \t]*$",
    re.MULTILINE,
)
LOCAL_ASSEMBLY = re.compile(r"\b__asm__\b|\basm\b")

REASON_NOT_STAGEABLE = "holds a function that is also a blocker"
REASON_LOCAL_ASSEMBLY = "carries inline assembly of its own"
REASON_HOST_SOUND = "the sound library's transport, replaced by the host (port/sly2/host/sound_services.cpp)"
# 989snd's client sends its commands in batches over a SIF RPC and reads the results from buffers the IOP writes; its data is
# typed as 32-bit words (callback tables, buffer pointers). The host answers the commands itself, so the transport and its data
# are left out and the game's own wrappers (snd_PlaySoundVolPanPMPB, snd_SetMasterVolume, ...) call the host's.
HOST_SOUND_UNITS = (
    "sdk/snd_StartSoundSystem.cpp", "sdk/snd_FlushSoundCommands.cpp", "sdk/snd_GotReturns__Fv.cpp",
    "sdk/snd_PostMessage__Fv.cpp", "sdk/snd_BankLoadByLoc.cpp", "sdk/snd_StreamSafeCdSync.cpp",
    "sdk/snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl.cpp", "sdk/fun_002325e0.cpp", "sdk/fun_00231f38.cpp", "data/sdk.cpp",
)


# Interrupt handlers the decompilation lists as blockers (retail ends them with `sync; ei`, which the shared helpers
# MemoryBarrier and EnableInterrupts stand for, and the host kernel calls a handler as a plain function): their C is stageable.
HOST_STAGEABLE_HANDLERS = frozenset({"VBlankS_Interrupt__Fi", "ResetGs__Fv"})


def with_stageable_handlers(classified):
    """classified, with the interrupt handlers of HOST_STAGEABLE_HANDLERS counted as plain."""
    return [(row, "plain" if row["name"] in HOST_STAGEABLE_HANDLERS else name) for row, name in classified]


def select_files(classified, read_source):
    """({file: functions}, {file: reason}) from [(row, class)]: the files to stage and the ones left out."""
    classes = collections.defaultdict(set)
    functions = collections.Counter()
    for row, name in classified:
        classes[row["file"]].add(name)
        functions[row["file"]] += 1
    staged, left_out = {}, {}
    for file, names in sorted(classes.items()):
        if not names <= STAGEABLE_CLASSES:
            left_out[file] = REASON_NOT_STAGEABLE
        elif LOCAL_ASSEMBLY.search(width_debt.without_comments(read_source(file))):
            left_out[file] = REASON_LOCAL_ASSEMBLY
        else:
            staged[file] = functions[file]
    return staged, left_out


TYPED_UNITS = {
    "memcard/McRead.cpp": (
        'extern "C" {\n#include "types.h"\n\ns32 sceMcRead(s32, s32, s32);\ns32 McSync(s32, s32, s32, s32);\n\n'
        's32 McRead(s8 *arg0, s32 arg1, s32 arg2, s32 arg3, s32 arg4) {\n'
        '    return McSync((sptr)(arg0 + 0xFD5C), sceMcRead(arg1, arg2, arg3), 5, arg4);\n}\n\n}\n',
        '/* Host: typed. Retail passes the buffer and the result pointer as s32 and the save object plus 0xFD5C (its memory card\n'
        '   manager, which McSync does not read); a 64-bit pointer does not survive an s32. */\n'
        'extern "C" {\n'
        'int sceMcRead(int fd, void *buffer, int size);\n'
        'int McSync(void *card, int start, int command, int *result);\n\n'
        'int McRead(void *save, int fd, void *buffer, int size, int *result) {\n'
        '    return McSync(save, sceMcRead(fd, buffer, size), 5, result);\n}\n\n}\n'),
    "memcard/McWrite.cpp": (
        'extern "C" {\nint McSync(int, int, int, int);\nint sceMcWrite(int, int, int);\n\n'
        'void McWrite(int arg0, int arg1, int arg2, int arg3, int arg4) {\n'
        '    McSync(arg0 + 0xFD5C, sceMcWrite(arg1, arg2, arg3), 6, arg4);\n}\n\n}\n',
        '/* Host: typed, and it returns what McSync returns: retail declares it void and WriteMemcardFile reads $v0, which McSync\n'
        '   left there. */\n'
        'extern "C" {\n'
        'int sceMcWrite(int fd, const void *buffer, int size);\n'
        'int McSync(void *card, int start, int command, int *result);\n\n'
        'int McWrite(void *save, int fd, const void *buffer, int size, int *result) {\n'
        '    return McSync(save, sceMcWrite(fd, buffer, size), 6, result);\n}\n\n}\n'),
    "sdk/snd_SoundIsStillPlaying_CB.cpp": (
        'extern "C" {\nint snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl(int, int, char *, int, int);\n'
        'void snd_SoundIsStillPlaying_CB(int arg0, int arg1, int arg2) {\n    int buf[4];\n    buf[0] = arg0;\n'
        '    snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl(0x19, 4, (char *)buf, arg1, arg2);\n}\n}\n',
        '/* Host: typed. Retail passes the callback and its argument as ints (its callers hand over a function and an object, which\n'
        '   a 64-bit pointer does not survive). */\n'
        '#include <stdint.h>\n'
        'extern "C" {\n'
        'int snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl(int, int, char *, void (*)(int, uint64_t), uint64_t);\n'
        'void snd_SoundIsStillPlaying_CB(int arg0, void (*callback)(int, uint64_t), uint64_t argument) {\n'
        '    int buf[4];\n    buf[0] = arg0;\n'
        '    snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl(0x19, 4, (char *)buf, callback, argument);\n}\n}\n'),
    "sdk/sceDmaGetChan.cpp": (
        '// SPDX-License-Identifier: GPL-3.0-or-later\nextern "C" {\nextern int D_002C6710[];\n'
        'int sceDmaGetChan(unsigned int index) {\n    if (index < 10U) {\n        return D_002C6710[index];\n    }\n    return 0;\n}\n}\n',
        '/* Host: typed. A DMA channel is a pointer to its register block, which the table holds as a pointer (retail: an int). */\n'
        'extern "C" {\nextern void *D_002C6710[];\n'
        'void *sceDmaGetChan(unsigned int index) {\n    if (index < 10U) {\n        return D_002C6710[index];\n    }\n    return 0;\n}\n}\n'),
    "sdk/fun_00241728.cpp": (
        '/* SPDX-License-Identifier: GPL-3.0-or-later */\n#include "types.h"\n#include "dmachannel.h"\nextern "C" {\n'
        'void func_00241368(DMACHANNEL *);\ns32 func_002413E0(s32);\nvoid func_00241728(DMACHANNEL *channel, s32 tagAddress) {\n'
        '    s32 translated;\n    translated = func_002413E0(tagAddress);\n    func_00241368(channel);\n'
        '    if (channel->tagAddress != 0xFFFFFFFF) {\n        channel->tagAddress = translated;\n    }\n'
        '    channel->quadwords = 0;\n    channel->control = (channel->control & ~0xC) | 0x105;\n}\n}\n',
        '/* Host: typed. Retail takes the first tag as an s32 and its callers hand over a pointer to it; the DMA sees it as the\n'
        '   synthetic address of port/sly2/host/dma_address.h. */\n'
        '#include "types.h"\n#include "dmachannel.h"\n#include "sly2_host_dma.h"\nextern "C" {\n'
        'void func_00241368(DMACHANNEL *);\ns32 func_002413E0(s32);\nvoid func_00241728(DMACHANNEL *channel, void *tag) {\n'
        '    s32 translated;\n    translated = func_002413E0((s32)SLY2_DMA_ADDRESS(tag));\n    func_00241368(channel);\n'
        '    if (channel->tagAddress != 0xFFFFFFFF) {\n        channel->tagAddress = translated;\n    }\n'
        '    channel->quadwords = 0;\n    channel->control = (channel->control & ~0xC) | 0x105;\n}\n}\n'),
    "sdk/fun_00232520.cpp": (
        'extern "C" {\nint snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl(int, int, char *, int, int);\n'
        'void snd_SendIOPCommand21(int a0, int a1, int a2, int a3, int a4, int a5, int a6, int a7) {\n    int buf[6];\n'
        '    buf[0] = a0;\n    buf[1] = a1;\n    buf[2] = a2;\n    buf[3] = a3;\n    buf[4] = a4;\n    buf[5] = a5;\n'
        '    snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl(0x21, 0x18, (char *)buf, a6, a7);\n}\n}\n',
        '/* Host: typed, as snd_SoundIsStillPlaying_CB: the callback and its argument were ints. Its one caller passes none. */\n'
        '#include <stdint.h>\n'
        'extern "C" {\n'
        'int snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl(int, int, char *, void (*)(int, uint64_t), uint64_t);\n'
        'void snd_SendIOPCommand21(int a0, int a1, int a2, int a3, int a4, int a5, void (*callback)(int, uint64_t), uint64_t argument) {\n'
        '    int buf[6];\n'
        '    buf[0] = a0;\n    buf[1] = a1;\n    buf[2] = a2;\n    buf[3] = a3;\n    buf[4] = a4;\n    buf[5] = a5;\n'
        '    snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl(0x21, 0x18, (char *)buf, callback, argument);\n}\n}\n'),
    "memcard/FindMemcardFile.cpp": (
        'extern "C" int ReadMemcardDirectory(int, int, int, int, int *);\nint FindMemcardFile(int first, int second, int third)\n{\n'
        '    int found;\n    int result = ReadMemcardDirectory(first, second, 1, third, &found);\n    if (result)\n'
        '        return result;\n    return found == 1 ? 0 : 0xE;\n}\n',
        '/* Host: typed (the save object, the path and the entry were ints), and with C linkage, as its callers declare it. */\n'
        'extern "C" int ReadMemcardDirectory(void *save, const char *pattern, int most, void *entries, int *found);\n'
        'extern "C" int FindMemcardFile(void *save, const char *path, void *entry)\n{\n'
        '    int found;\n    int result = ReadMemcardDirectory(save, path, 1, entry, &found);\n    if (result)\n'
        '        return result;\n    return found == 1 ? 0 : 0xE;\n}\n'),
}


# a cast of a constant in the console's register space (0x10000000 to 0x12001FFF), as `*(volatile u32 *)0x1000F590`
MMIO_ADDRESS = re.compile(r"(\(\s*(?:volatile\s+)?(?:unsigned\s+|signed\s+)?[A-Za-z_]\w*\s*(?:volatile\s*)?\*\s*\)\s*)(0[xX]1[0-2][0-9A-Fa-f]{6})\b")
MMIO_LIMIT = 0x12002000


def mmio_address(match):
    return "%sSLY2_MMIO(%s)" % (match.group(1), match.group(2)) if int(match.group(2), 16) < MMIO_LIMIT else match.group(0)


# the table of the DMA channels' register blocks: ten addresses and then six words (two zeros and four of an unrelated string)
# that retail's data file keeps in the same symbol, which become a symbol of their own at their address
DMA_CHANNEL_TABLE = re.compile(r"unsigned int (D_002C6710)\[16\] = \{((?:0x1000[0-9a-fA-F]{4}, ){9}0x1000[0-9a-fA-F]{4}), (0, 0, [^}]*)\};")
DMA_CHANNEL_HANDLE = re.compile(r"\bs32 sceDmaGetChan\(s32\);")
DMA_CHANNEL_VARIABLE = re.compile(r"\bextern s32 (B_002DE590|g_2de594|g_2de598|g_2de59c|g_2de5a0);")
# a pointer the game writes into the address field of a DMA tag (`(s64)(sptr)pqw << 32`)
DMA_TAG_POINTER = re.compile(r"\(s64\)\(sptr\)(\w+) << 32")
# the start of a detached buffer the game keeps in an unsigned (DMAS_DetachCopy): the number a tag will hold
DMA_BUFFER_START = re.compile(r"\(unsigned\)(dmas->pbBase)")
NEXT_ARGUMENT = re.compile(r"__builtin_next_arg\(\s*(\w+)\s*\)\s*-\s*(?:0[xX][0-9a-fA-F]+|\d+)")
FORMAT_CONSUMER = re.compile(r"func_00235B08|vprintf_|vsprintf_")
FORMAT_WINDOW = 400


def host_arguments(match, text):
    """The call that stands for retail's `__builtin_next_arg(last) - N`: the slots of the variable arguments."""
    kind = "FORMAT" if FORMAT_CONSUMER.search(text, max(0, match.start() - FORMAT_WINDOW), match.end() + FORMAT_WINDOW) else "POINTER"
    return "SLY2_%s_ARGUMENTS(%s)" % (kind, match.group(1))


# Edits of a file that types its addresses as ints, as regular expressions with the number of times each must match at least: all of them
# apply or none does (a file the team has changed is left as it is and counted). The allocator (src/memcard-memory): the cursors, the
# saved tops and what the allocators return are addresses, so they become sptr (pointer-wide on the host), the data names that retail
# spells with the address of the caller's file become the one name, and its start-up takes the range from the host heap.
ALLOCATOR_FILE = "memcard-memory/memcard_memory_1ae150.cpp"
ALLOCATOR_VARIABLES = r"(?:g_2f6380|g_2f6384|g_2f6388|g_2f639c|B_002F6390|B_002F63A0)"
TYPED_EDITS = {
    ALLOCATOR_FILE: [
        (r"\b(" + ALLOCATOR_VARIABLES + r")_1AE[0-9A-F]{3}\b", r"\1", 4),
        (r"\b(?:s32|int) (g_2f6380|g_2f6384|g_2f6388|B_002F638C);", r"sptr \1;", 5),
        (r"\b(?:s32|int) (B_002F63A0)\[\];", r"sptr \1[];", 2),
        (r"\bs32 func_001AE150\(void\)", "sptr func_001AE150(void)", 1),
        (r"int base = \(sptr\)&D_0047220F & ~0xF;", "sptr base = (sptr)sly2_host_heap_begin() & ~0xF;", 1),
        (r"= 0x02000000;", "= (sptr)sly2_host_heap_end();", 1),
        (r"extern \"C\" s32 PvAllocSwImpl__Fi\(s32 \*arg0\)", 'extern "C" sptr PvAllocSwImpl__Fi(s32 *arg0)', 1),
        (r"s32 top = g_2f6384 - 1; s32 aligned =", "sptr top = g_2f6384 - 1; sptr aligned =", 1),
        (r'extern "C" s32 (PvAllocSwImpl__Fi_1AE(?:238|2A0))\(', r'extern "C" sptr \1(', 2),
        (r'void CopyAb__FPvT0Ui_1AE238\(s32, s32, s32\);', "void CopyAb__FPvT0Ui_1AE238(sptr, void *, s32);", 1),
        (r'extern "C" s32 PvAllocSwCopyImpl__FiPv\(s32 \*arg0, s32 arg1\)', 'extern "C" sptr PvAllocSwCopyImpl__FiPv(s32 *arg0, void *arg1)', 1),
        (r"s32 result = PvAllocSwImpl__Fi_1AE238\(&copy\);", "sptr result = PvAllocSwImpl__Fi_1AE238(&copy);", 1),
        (r'extern "C" s32 memset\(s32, s32, s32\);', 'extern "C" void *memset(void *, int, unsigned long);', 1),
        (r'extern "C" s32 PvAllocSwClearImpl__Fi\(s32 \*arg0\)', 'extern "C" sptr PvAllocSwClearImpl__Fi(s32 *arg0)', 1),
        (r"s32 temp_v0 = PvAllocSwImpl__Fi_1AE2A0\(&saved\);", "sptr temp_v0 = PvAllocSwImpl__Fi_1AE2A0(&saved);", 1),
        (r"memset\(temp_v0, 0, \*arg0\);", "memset((void *)temp_v0, 0, *arg0);", 2),
        (r"s32 PvAllocStackImpl__Fi\(struct AllocStackRequest \*request\) \{\n    s32 size;\n    s32 result;",
         "sptr PvAllocStackImpl__Fi(struct AllocStackRequest *request) {\n    s32 size;\n    sptr result;", 1),
        (r'extern "C" s32 PvAllocStackImpl__Fi_1AE378\(s8 \*\);', 'extern "C" sptr PvAllocStackImpl__Fi_1AE378(s8 *);', 1),
        (r'extern "C" s32 PvAllocStackClearImpl__Fi\(s32 \*arg0\) \{\n    Bytes8_1AE378 sp;\n    s32 temp_v0;',
         'extern "C" sptr PvAllocStackClearImpl__Fi(s32 *arg0) {\n    Bytes8_1AE378 sp;\n    sptr temp_v0;', 1),
        (r"s32 CStackFrame_Construct\(s32 arg0\)", "sptr CStackFrame_Construct(sptr arg0)", 1),
        (r"void CStackFrame_Destructor\(s32 arg0, s32 arg1\)", "void CStackFrame_Destructor(sptr arg0, s32 arg1)", 1),
        (r"s32 __builtin_delete_1AE4A0\(s32\);", "s32 __builtin_delete_1AE4A0(sptr);", 1),
        # retail's own malloc and free are stubs (0 and nothing): on a host they would replace the C library's for the whole program
        (r'extern "C" \{\ns32 malloc\(void\) \{\n    return 0;\n\}\n\}\n', "", 1),
        (r'extern "C" \{\nvoid free\(void\) \{\n\n\}\n\}\n', "", 1),
        (r"\A", 'extern "C" void *sly2_host_heap_begin(void);\nextern "C" void *sly2_host_heap_end(void);\n', 1),
    ],
}


def apply_typed_edits(text, relative):
    """(text, edits applied): the file with its TYPED_EDITS, or unchanged and 0 when one of them does not match as often as it must."""
    edits = TYPED_EDITS.get(relative)
    if edits is None:
        return text, 0
    edited = text
    for pattern, replacement, minimum in edits:
        edited, count = re.subn(pattern, replacement, edited)
        if count < minimum:
            return text, 0
    return edited, len(edits)


def adapt_unit(text, relative):
    """(text, {rewrite: count}) of a staged source file with the mechanical fixes applied."""
    counts = {}
    text, count = GCC_MIN_MAX.subn(lambda match: "((%s %s %s) ? %s : %s)" % (
        match.group(1), "<" if match.group(2) == "<?" else ">", match.group(3), match.group(1), match.group(3)), text)
    if count:
        counts["gcc min and max"] = count
    text, count = OPERATOR_NEW_SIZE.subn(r"operator new(__SIZE_TYPE__ \1", text)
    if count:
        counts["operator new size"] = count
    text, count = GAME_MAIN.subn(r"int sly2_game_main(int \1, int \2)", text)
    if count:
        counts["game main renamed"] = count
    text, count = MMIO_ADDRESS.subn(mmio_address, text)
    if count:
        counts["register addresses"] = count
        text = '#include "sly2_host_mmio.h"\n' + text
    text, count = DMA_CHANNEL_TABLE.subn(lambda match: "void *D_002C6710[10] = {%s};\nunsigned int D_002C6738[6] = {%s};" % (
        ", ".join("SLY2_MMIO(%s)" % value for value in match.group(2).split(", ")), match.group(3)), text)
    if count:
        counts["DMA channel table"] = count
        if '#include "sly2_host_mmio.h"' not in text:
            text = '#include "sly2_host_mmio.h"\n' + text
    text, count = DMA_CHANNEL_HANDLE.subn("void *sceDmaGetChan(s32);", text)
    text, variables = DMA_CHANNEL_VARIABLE.subn(r"extern void *\1;", text)
    if count or variables:
        counts["DMA channel handles"] = count + variables
    text, count = DMA_TAG_POINTER.subn(r"(s64)SLY2_DMA_ADDRESS(\1) << 32", text)
    text, buffers = DMA_BUFFER_START.subn(r"(unsigned)SLY2_DMA_ADDRESS(\1)", text) if "DMAS_DetachCopy" in text else (text, 0)
    count += buffers
    if count:
        counts["DMA tag addresses"] = count
        text = '#include "sly2_host_dma.h"\n' + text
    text, count = NEXT_ARGUMENT.subn(lambda match: host_arguments(match, text), text)
    if count:
        counts["variable arguments"] = count
        text = '#include "sly2_host_varargs.h"\n' + text
    declarations = []
    cplusplus = relative.endswith(".cpp")
    for name, prototype in LIBC_DECLARATIONS.items():
        called = re.search(r"\b%s\s*\(" % name, text)
        declared = re.search(DECLARATION % name, text, re.MULTILINE)
        if called and not declared:
            declarations.append(('extern "C" ' if cplusplus else "") + prototype)
    if declarations:
        counts["libc declarations"] = len(declarations)
        text = "\n".join(declarations) + "\n" + text
    return text, counts


def data_files(source, function_files):
    """The source files of src/ that hold no matched function (the data and literals), sorted."""
    found = []
    for path in sorted((source / "src").rglob("*")):
        if path.suffix in (".c", ".cpp"):
            relative = path.relative_to(source / "src").as_posix()
            if relative not in function_files:
                found.append(relative)
    return found


def widen_address_integers(text):
    if NARROW_ADDRESS_INTEGERS not in text:
        raise RuntimeError("expected sptr and uptr as s32 and u32 in " + TYPES_HEADER)
    widened = text.replace(NARROW_ADDRESS_INTEGERS, HOST_ADDRESS_INTEGERS, 1)
    if "#endif" not in widened:
        raise RuntimeError("expected an include guard in " + TYPES_HEADER)
    head, guard_end = widened.rsplit("#endif", 1)
    return head + HOST_ASSERTION_MACROS + "#endif" + guard_end


def drop_layout_assertions(text):
    """(text, number dropped): the `typedef char check_X[...]` assertions, replaced by a comment."""
    return LAYOUT_ASSERTION_TYPEDEF.subn("/* host: layout assertion dropped */", text)


def drop_sizeof_padding(text):
    """(text, number of members dropped): the sizeof-based padding members, replaced by a comment."""
    return SIZEOF_PADDING.subn(lambda match: "/* host: padding %s to %s dropped (sizeof-based) */"
                               % (match.group("name"), match.group("offset")), text)


HELPER_DEFINITION = re.compile(r"^static inline[^\n(]*?\b(\w+)\(", re.MULTILINE)


def helper_names(text):
    return set(HELPER_DEFINITION.findall(text))


def helpers_without_host_version(source):
    """The helpers the decompilation's helper headers define that the port's host headers do not."""
    missing = set()
    for relative in sly2.HELPER_HEADERS + ("include/vu0class.h",):
        decomp_header = source / relative
        if not decomp_header.is_file():
            continue
        host_names = helper_names((HOST_HELPERS / Path(relative).name).read_text())
        missing |= helper_names(decomp_header.read_text(errors="replace")) - host_names
    return sorted(missing)


def stage(source, out, classified):
    """Write <out>/staged and return the report: what was staged, left out and rewritten."""
    staged_root = out / "staged"
    if staged_root.exists():
        shutil.rmtree(staged_root)
    (staged_root / "include").mkdir(parents=True)

    def read_source(file):
        return (source / "src" / file).read_text(errors="replace")

    classified = with_stageable_handlers(classified)
    staged_files, left_out = select_files(classified, read_source)
    staged_data = []
    for file in data_files(source, {row["file"] for row, _ in classified}):
        if LOCAL_ASSEMBLY.search(width_debt.without_comments(read_source(file))):
            left_out[file] = REASON_LOCAL_ASSEMBLY
        else:
            staged_data.append(file)

    for file in HOST_SOUND_UNITS:
        if file in staged_files:
            del staged_files[file]
            left_out[file] = REASON_HOST_SOUND
        elif file in staged_data:
            staged_data.remove(file)
            left_out[file] = REASON_HOST_SOUND

    padding_dropped = collections.Counter()
    assertions_dropped = collections.Counter()
    for header in sorted((source / "include").glob("*.h")):
        relative = "include/" + header.name
        text = header.read_text(errors="replace")
        if relative == TYPES_HEADER:
            text = widen_address_integers(text)
        elif relative in REPLACED_HEADERS:
            text = (HOST_HELPERS / header.name).read_text()
        else:
            text, dropped = drop_sizeof_padding(text)
            if dropped:
                padding_dropped[relative] = dropped
            text, dropped = drop_layout_assertions(text)
            if dropped:
                assertions_dropped[relative] = dropped
        (staged_root / relative).write_text(text)

    for name in ("sly2_host_float.h", "sly2_host_varargs.h", "sly2_host_mmio.h", "sly2_host_dma.h"):
        shutil.copyfile(HOST_HELPERS / name, staged_root / "include" / name)
    unit_rewrites = collections.Counter()
    for file in list(staged_files) + staged_data:
        destination = staged_root / "src" / file
        destination.parent.mkdir(parents=True, exist_ok=True)
        original = read_source(file)
        typed = TYPED_UNITS.get(file)
        replaced = typed is not None and original == typed[0]
        edited, edits = apply_typed_edits(original, file)
        text, counts = adapt_unit(typed[1] if replaced else edited, file)
        if replaced:
            counts["typed unit"] = 1
        if edits:
            counts["typed edits"] = 1
        elif file in TYPED_EDITS:
            counts["typed edits skipped"] = 1
        destination.write_text(text)
        unit_rewrites.update(counts)

    reasons = collections.Counter(left_out.values())
    return {
        "staged_files": len(staged_files),
        "staged_functions": sum(staged_files.values()),
        "staged_data_files": len(staged_data),
        "left_out_files": len(left_out),
        "left_out_reasons": dict(reasons),
        "left_out": sorted(left_out),
        "helpers_without_host_version": helpers_without_host_version(source),
        "unit_rewrites": dict(unit_rewrites),
        "padding_members_dropped": sum(padding_dropped.values()),
        "padding_headers": dict(padding_dropped),
        "layout_assertions_dropped": sum(assertions_dropped.values()),
        "assertion_headers": len(assertions_dropped),
        "staged_root": str(staged_root),
    }


def host_flags(staged_root):
    return ["--target=x86_64-linux-gnu", "-fsyntax-only", "-ferror-limit=0", "-fno-color-diagnostics",
            "-Wno-everything", "-I", str(staged_root / "include"), "-I", str(staged_root / "src")]


def check_unit(clang, staged_root, unit):
    language = ["-x", "c", "-std=gnu89"] if unit.suffix == ".c" else ["-x", "c++", "-std=gnu++98"]
    result = subprocess.run([clang] + host_flags(staged_root) + language + [str(unit)],
                            capture_output=True, text=True, cwd=staged_root)
    return str(unit.relative_to(staged_root / "src")), re.findall(r"^[^\n]*: error: (.*)$", result.stderr, re.MULTILINE)


def normalise_message(message):
    return re.sub(r"'[^']*'", "'X'", re.sub(r"\d+", "N", message))


def check(staged_root):
    """{units, clean, failed: {file: first error}, messages: Counter of the first error per failed unit}."""
    clang = width_debt.clang_executable()
    units = sorted(path for path in (staged_root / "src").rglob("*") if path.suffix in (".c", ".cpp"))
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        results = list(pool.map(lambda unit: check_unit(clang, staged_root, unit), units))
    failed = {file: errors[0] for file, errors in results if errors}
    return {
        "units": len(units),
        "clean": len(units) - len(failed),
        "failed": failed,
        "messages": collections.Counter(normalise_message(message) for message in failed.values()).most_common(12),
    }


def print_report(report, check_result):
    print("staged %d files (%d matched functions) and %d data files into %s"
          % (report["staged_files"], report["staged_functions"], report["staged_data_files"], report["staged_root"]))
    for reason, count in report["left_out_reasons"].items():
        print("  left out %5d files: %s" % (count, reason))
    if report["helpers_without_host_version"]:
        print("  WARNING: the decompilation has helpers with no host version in port/sly2/host: %s"
              % ", ".join(report["helpers_without_host_version"]))
    print("  %d sizeof-based padding members dropped in %d headers"
          % (report["padding_members_dropped"], len(report["padding_headers"])))
    if report["unit_rewrites"]:
        print("  source rewrites: %s" % ", ".join("%s %d" % item for item in sorted(report["unit_rewrites"].items())))
    print("  %d layout assertions dropped in %d headers"
          % (report["layout_assertions_dropped"], report["assertion_headers"]))
    if check_result:
        print("x86-64 host syntax check (no __mips__): %d of %d units clean"
              % (check_result["clean"], check_result["units"]))
        for message, count in check_result["messages"]:
            print("  %4d %s" % (count, message[:110]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", help="sly2-decomp checkout (or %s)" % sly2.SOURCE_ENVIRONMENT)
    parser.add_argument("--out", required=True, type=Path, help="output directory (staged/ is written in it)")
    parser.add_argument("--check", action="store_true", help="compile every staged unit syntax-only for x86-64")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    args = parser.parse_args(argv)

    source = Path(args.source or os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser().resolve()
    classified = sly2.classify_functions(sly2.read_tsv(source / sly2.MANIFEST),
                                         sly2.read_tsv(source / sly2.INLINE_FUNCTIONS),
                                         sly2.read_tsv(source / sly2.BLOCKERS))
    args.out.mkdir(parents=True, exist_ok=True)
    report = stage(source, args.out.expanduser().resolve(), classified)
    check_result = check(Path(report["staged_root"])) if args.check else None
    if args.json:
        print(json.dumps({"report": report, "check": check_result}, indent=2))
    else:
        print_report(report, check_result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
