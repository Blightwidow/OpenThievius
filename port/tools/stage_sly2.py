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
    macros         the decompilation names where the console's addresses enter its code (include/ee.h: EE_REGISTER, DMA_ADDRESS, EE_PHYSICAL,
                   EE_UNCACHED; include/alloc.h: EE_MEMORY_END), each defined as the plain cast under #ifndef. The staged types.h
                   includes include/sly2_host_ee.h, which defines them for the host: a register is the same place in a block of
                   host memory (SLY2_MMIO, sly2_host_mmio.h, that port/sly2/host/mmio.cpp gives its behaviour), a DMA address is
                   the synthetic 31-bit address of port/sly2/host/dma_address.h, the uncached alias is the pointer itself and the
                   end of memory is the end of the host heap
    registers      what the macros do not cover: a cast of a constant in the register space (`(DMACHANNEL *)0x10008000` in the
                   table of the DMA channels, older sources' `*(volatile u32 *)0x1000F590`) becomes the same place in the host block
                   (`SLY2_MMIO(0x10008000)`), and the DMA channel handles older sources keep in ints become pointers
    handlers       the interrupt handlers VBlankS_Interrupt and ResetGs, which the decompilation lists as blockers (retail ends them
                   with `sync; ei`, which the shared helpers MemoryBarrier and EnableInterrupts stand for), are counted as plain:
                   the host kernel calls a handler as a function, and their file (the game's GS and frame code) is staged
    allocator      the game's heap allocator (src/memcard-memory) is typed by the team; staging only unifies the names retail spells
                   with the address of the caller's file (g_2f6384_1AE168), takes the start of its range from
                   port/sly2/host/heap.cpp (one registered block) and drops its stubs malloc and free (they return 0 and nothing, and on
                   a host would replace the C library's); all the edits apply or none does (TYPED_EDITS)
    sound library  989snd's client (the transport that batches commands to the IOP and reads their results, and the data it keeps
                   them in) is left out: port/sly2/host/sound_services.cpp answers the commands, and the game's own
                   wrappers that only pack a command (snd_PlaySoundVolPanPMPB, snd_SetMasterVolume, ...) stay
    varargs        a variadic function's `__builtin_next_arg(last) - N` (a char * to the first 8-byte slot of the EE's register
                   save area, which the printf core, the save path builder and the splice list read) becomes the slots built
                   from the host's own va_list (port/sly2/host/varargs.cpp): by parsing the format string where a format
                   follows, otherwise as pointer-sized slots
    helper headers include/ps2inline.h, vu0inline.h and vu0class.h are the checkout's own: they carry host forms (ordinary
                   host floats) beside the console's. Only include/include_asm.h is replaced by the port's
    refused code   a function that a host compiler refuses (a pointer cut to 32 bits, a VU0 microprogram) becomes a declaration,
                   so the rest of its whole-file unit builds; the build lists how many of each unit it left out

Drafts. A retail function that is still assembly and has a near-miss C draft in nonmatching/ (HOST_DRAFT_UNITS:
sceGsSetDefClear and sceGsSetDefDispEnv, which StartupGs reaches through sceGsSetDefDBuff) is staged from the draft
in the function's place, until the decompilation matches it. The draft is not verified against retail.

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
import unit_views  # noqa: E402
import width_debt  # noqa: E402
import address_tables  # noqa: E402
import c_views  # noqa: E402
import forwarded_arguments  # noqa: E402
import jt_parts  # noqa: E402
import pointer_words  # noqa: E402
import object_arguments  # noqa: E402
import result_conventions  # noqa: E402
import split_globals  # noqa: E402
import sly2_edit_blocks  # noqa: E402

TYPES_HEADER = "include/types.h"
NARROW_ADDRESS_INTEGERS = "typedef s32 sptr;\ntypedef u32 uptr;\n"
HOST_ADDRESS_INTEGERS = "typedef __INTPTR_TYPE__ sptr;\ntypedef __UINTPTR_TYPE__ uptr;\n"
HOST_ASSERTION_MACROS = (
    "#ifndef SLY2_OFFSET_CHECK\n"
    "#define SLY2_OFFSET_CHECK(type, field, offset)\n"
    "#define SLY2_SIZE_CHECK(type, size)\n"
    "#endif\n"
    "#include \"sly2_host_ee.h\"\n"
)
LAYOUT_ASSERTION_TYPEDEF = re.compile(r"^[ \t]*typedef[ \t]+char[ \t]+check_\w+\[.*\];[ \t]*$", re.MULTILINE)
HOST_HELPERS = Path(__file__).resolve().parents[1] / "sly2" / "host" / "include"
HOST_HELPER_FILES = ("ps2inline.h", "vu0inline.h", "sly2_host_float.h", "sly2_host_varargs.h", "sly2_host_mmio.h", "sly2_host_dma.h", "sly2_host_ee.h",
                     "sly2_host_diranim.h")
INCLUDE_ASM_HEADER = "include/include_asm.h"
# headers the port replaces whole: the decompilation's inline assembly, its INCLUDE_ASM marker and its VU0 microprogram helpers
REPLACED_HEADERS = (INCLUDE_ASM_HEADER, "include/microprograms.h")
LIBC_DECLARATIONS = {"fabsf": "float fabsf(float);", "strcpy": "char *strcpy(char *, const char *);"}
# a line shaped like a declaration of NAME (type words, stars, the name, an opening parenthesis), not a call or a return
DECLARATION = (r"^[ \t]*(?:extern\s+(?:\"C\"\s+)?)?(?:static\s+)?(?!return\b|else\b|if\b|while\b|do\b|case\b|goto\b)"
               r"[A-Za-z_]\w*(?:\s+\w+)*[\s*]*\b%s\s*\(")
# A loop with no body that waits on a global another thread or an interrupt sets (FlushFrames waits for the render thread's flag). The EE preempts it;
# the host kernel switches threads and delivers interrupts only inside a kernel call, so the loop calls the host's poll to let them happen.
EMPTY_POLL = re.compile(r"^([ \t]*while \([^()\n]*\)) \{[ \t]*\n[ \t]*\}[ \t]*$", re.MULTILINE)
GCC_MIN_MAX = re.compile(r"<\?|>\?")
# GNU C++'s named return value: `T f(...) return name;` before the body declares `name`, and the function returns it
NAMED_RETURN = re.compile(
    r"^(?P<head>(?:(?:static|inline|__inline__)\s+|extern\s+\"C\"\s+)*)(?P<type>[A-Za-z_]\w*(?:\s*\*)?)"
    r"(?P<signature>\s+\**\w+\s*\((?:[^()]|\([^()]*\))*\))\s*return\s+(?P<name>\w+)\s*;?\s*\{", re.MULTILINE)
OPERAND_CHARACTER = re.compile(r"[\w.]")


def operand_start(text, end):
    """where the unary expression that ends at `end` begins: a name or number with its member accesses, calls and subscripts."""
    position = end
    while position > 0:
        if text[position - 1] in ")]":
            depth = 0
            while position > 0:
                position -= 1
                depth += {")": 1, "]": 1, "(": -1, "[": -1}.get(text[position], 0)
                if depth == 0:
                    break
        elif OPERAND_CHARACTER.match(text[position - 1]):
            position -= 1
        elif text[position - 2:position] == "->":
            position -= 2
        else:
            break
    return position


def operand_end(text, start):
    """where the unary expression that begins at `start` ends."""
    position = start + 1 if text[start:start + 1] == "-" else start
    while position < len(text):
        if text[position] in "([":
            depth = 0
            while position < len(text):
                depth += {"(": 1, "[": 1, ")": -1, "]": -1}.get(text[position], 0)
                position += 1
                if depth == 0:
                    break
        elif OPERAND_CHARACTER.match(text[position]):
            position += 1
        elif text.startswith("->", position):
            position += 2
        else:
            break
    return position


def standard_min_max(text):
    """(text, count) with GNU C++'s `a <? b` (minimum) and `a >? b` (maximum) written as conditionals."""
    count = 0
    searched = 0
    while (match := GCC_MIN_MAX.search(text, searched)) is not None:
        left_end = len(text[:match.start()].rstrip())
        right_start = match.end() + len(text[match.end():]) - len(text[match.end():].lstrip())
        left_start = operand_start(text, left_end)
        right_end = operand_end(text, right_start)
        left, right = text[left_start:left_end], text[right_start:right_end]
        if not left or not right or any(re.search(r"[\w\]]\s*\(", operand) for operand in (left, right)):  # a comment, or a call that would run twice: left alone
            searched = match.end()
            continue
        conditional = "((%s %s %s) ? %s : %s)" % (left, match.group()[0], right, left, right)
        text = text[:left_start] + conditional + text[right_end:]
        searched = left_start
        count += 1
    return text, count


def one_linkage(text):
    """(text, count): a variable a unit declares `extern "C"` somewhere is declared so everywhere (whole-file units repeat the declarations of
    their parts, which a host compiler refuses to see disagree)."""
    count = 0
    for name in set(re.findall(r'^extern "C" (?:[A-Za-z_]\w*[\s*]+)+(\w+)(?:\[\w*\])?;', text, re.MULTILINE)):
        text, changed = re.subn(r"^extern ((?:[A-Za-z_]\w*[\s*]+)+%s(?:\[\w*\])?;)" % name, r'extern "C" \1', text, flags=re.MULTILINE)
        count += changed
    return text, count


def standard_named_returns(text):
    """(text, count) with GNU C++'s named return values written as a local that each return names."""
    count = searched = 0
    while (match := NAMED_RETURN.search(text, searched)) is not None:
        if text[:match.start()].rstrip().endswith("#ifdef __mips__"):  # the console's form beside a host form of its own
            searched = match.end()
            continue
        depth, position = 1, match.end()
        while depth and position < len(text):
            depth += {"{": 1, "}": -1}.get(text[position], 0)
            position += 1
        name = match.group("name")
        body = re.sub(r"\breturn\s*;", "return %s;" % name, text[match.end():position - 1])
        function = "%s%s%s\n{\n    %s %s;%s    return %s;\n}" % (
            match.group("head"), match.group("type"), match.group("signature"), match.group("type"), name, body, name)
        text = text[:match.start()] + function + text[position:]
        count += 1
    return text, count

OPERATOR_NEW_SIZE = re.compile(r"\boperator new\(unsigned int (\w+)")
GAME_MAIN = re.compile(r"^int main\(int (\w+), (?:int |char \*\*)(\w+)\)", re.MULTILINE)
STAGEABLE_CLASSES = frozenset({sly2.CLASS_PLAIN, "helper-vu", "helper-mmi", "helper-system"})
SIZEOF_PADDING = re.compile(
    r"^[ \t]*u8[ \t]+(?P<name>\w+)\[[ \t]*(?P<offset>0x[0-9A-Fa-f]+|\d+)[ \t]*-[ \t]*"
    r"sizeof\([ \t]*(?:struct[ \t]+)?\w+[ \t]*\)[ \t]*\];[ \t]*$",
    re.MULTILINE,
)
LOCAL_ASSEMBLY = re.compile(r"\b__asm__\b|\basm\b")
# An asm label on a declaration (`extern char forward_D_002B0000[] asm("D_002B0000");`: data/brx.cpp names a symbol of its own) is not assembly.
ASM_LABEL = re.compile(r'(\bextern\b[^;{]*?)\basm\s*\(\s*"[\w.$]+"\s*\)')
# so is the label of a function declaration that names the symbol it already has (`void LoadGroupMembers(EXPLG *, void *) __asm__("LoadGroupMembers");`)
# (also a member's: `void Init(CPair *) asm("PairHandle_Init");` in a class; a statement such as `if (x) asm("sync");` is not one)
FUNCTION_ASM_LABEL = re.compile(r'^([ \t]*)(?![ \t]*(?:if|while|for|else|return|do|switch)\b)((?:extern[ \t]+"C"[ \t]+)?[\w:<>,*&~=+\-\[\] \t]+\([^;{}]*\))[ \t]*(?:__asm__|asm)[ \t]*\([ \t]*"[\w.$]+"[ \t]*\)([ \t]*;)', re.MULTILINE)


# what is not code but may hold a brace or the word `asm`: comments and string and character literals
NOT_CODE = re.compile(r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", re.DOTALL)
FUNCTION_HEADER_END = re.compile(r"\)\s*(?:const\s*)?(?:return\s+\w+\s*;?\s*)?\Z")


def without_functions_at(text, offsets):
    """(text, count): each function whose body holds one of the offsets becomes a declaration, so the rest of a whole-file unit stays; the link
    reports the function missing (a trap when it is called) unless the host defines it."""
    masked = NOT_CODE.sub(lambda match: re.sub(r"[^\n]", " ", match.group(0)), text)
    open_braces, bodies, header_start = [], [], 0
    for match in re.finditer(r"[{};]", masked):
        position = match.start()
        if match.group() == "{":
            open_braces.append((position, bool(FUNCTION_HEADER_END.search(masked[header_start:position]))))
        elif match.group() == "}" and open_braces:
            start, is_function = open_braces.pop()
            # a control statement's brace also follows `)`, but sits inside a function: only the outermost such block is a body
            if is_function and any(start < offset < position for offset in offsets) and not any(function for _, function in open_braces):
                bodies.append((start, position + 1))
        header_start = position + 1
    for start, end in reversed(bodies):
        text = text[:start].rstrip() + ";" + text[end:]
    return text, len(bodies)


def without_assembly_functions(text):
    """(text, count): the functions with assembly of their own (a VU0 microprogram's registers, held in `register ... asm("vf1")` locals) left out."""
    masked = NOT_CODE.sub(lambda match: re.sub(r"[^\n]", " ", match.group(0)), text)
    # the labels (`register QW x asm("vf1")`) are inside string literals' quotes, so the word itself is what the mask keeps
    return without_functions_at(text, [match.start() for match in LOCAL_ASSEMBLY.finditer(masked)])


def without_asm_labels(text):
    return FUNCTION_ASM_LABEL.sub(r"\1\2\3", ASM_LABEL.sub(r"\1", text))

ASM_LABEL_TEXT = re.compile(r'(?:__asm__|\basm)\s*\(\s*"([\w.$]+)"\s*\)')


def prefix_asm_labels(text):
    """text with the asm labels of declarations written through SLY2_ASM_LABEL (asmlabel.h), which adds the platform's user-label prefix: a compiler takes
    a label verbatim, while the definition of a C function gets the prefix (`_` on Mach-O)."""
    def relabel(match):
        return ASM_LABEL_TEXT.sub(lambda label: 'SLY2_ASM_LABEL("%s")' % label.group(1), match.group(0))
    relabelled = FUNCTION_ASM_LABEL.sub(relabel, ASM_LABEL.sub(relabel, text))
    return '#include "asmlabel.h"\n' + relabelled if relabelled != text else text


REASON_NOT_STAGEABLE = "holds a function that is also a blocker"
REASON_LOCAL_ASSEMBLY = "carries inline assembly of its own"
REASON_HOST_SOUND = "the sound library's transport, replaced by the host (port/sly2/host/sound_services.cpp)"
# 989snd's client sends its commands in batches over a SIF RPC and reads the results from buffers the IOP writes; its data is
# typed as 32-bit words (callback tables, buffer pointers). The host answers the commands itself, so the transport and its data
# are left out and the game's own wrappers (snd_PlaySoundVolPanPMPB, snd_SetMasterVolume, ...) call the host's.
HOST_SOUND_UNITS = (
    "sdk/snd_StartSoundSystem.cpp", "sdk/snd_FlushSoundCommands.cpp", "sdk/snd_GotReturns__Fv.cpp",
    "sdk/snd_PostMessage__Fv.cpp", "sdk/snd_BankLoadByLoc.cpp", "sdk/snd_StreamSafeCdSync.cpp",
    "sdk/snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl.cpp", "sdk/snd_SendIOPCommandAndWait.cpp", "sdk/snd_InitCommandBuffer.cpp", "data/sdk.cpp",
)


# Interrupt handlers the decompilation lists as blockers (retail ends them with `sync; ei`, which the shared helpers
# MemoryBarrier and EnableInterrupts stand for, and the host kernel calls a handler as a plain function): their C is stageable.
# Retail functions that are still assembly in sly2-decomp but have a near-miss C draft (nonmatching/): the draft is staged in the
# matched function's place so a host build can run what calls them (StartupGs through sceGsSetDefDBuff). A draft is not verified
# against retail; it is used only while the matched file does not exist, and the report says so.
# Three score 0 against retail in nonmatching/MANIFEST.tsv (their whole files do not compile yet, so they are not landed), and
# OnDifficultyEvent, a typed draft that scores 65 (walled: retail keeps four saved registers, the draft five) but is behaviourally the function.
# UpdateCmMat4 (score 93, a VU0 function: the draft follows the camera's matrices step by step with the shared vector helpers) builds the
# camera's matrices, which InitCm needs before the first frame of a level.
HOST_DRAFT_UNITS = ("sdk/sceGsSetDefClear.c", "sdk/sceGsSetDefDispEnv.cpp", "new_118d08/bevy_physics_point_118d08.cpp",
                    "new_1942f0/DtSolveJumpLaunch.cpp", "splice-pair-jump/ResetSaveKeepingOptions.cpp",
                    "new_154a80/OnDifficultyEvent.cpp", "new_161458/UpdatePlayTime.cpp", "new_147f40/UpdateSwActiveRoots.cpp",
                    "light-button/SetSndbankVolumeFactor.cpp", "cm_14d478/UpdateCmMat4.cpp")


# Every other near-miss draft that scores this low (nonmatching/MANIFEST.tsv: the instructions that still differ from retail's) is staged too, so
# a host run goes on through a function that is still assembly instead of stopping at it. The report lists them all as drafts.
HOST_DRAFT_MAX_SCORE = 30


def near_miss_drafts(source):
    """The files of nonmatching/ whose score is at most HOST_DRAFT_MAX_SCORE and that the decompilation has no matched file for."""
    manifest = source / "nonmatching" / "MANIFEST.tsv"
    if not manifest.is_file():
        return []
    host_names = sly2.host_service_names()  # what the host replaces (the sound transport, the pad, the card) has no draft staged
    files = []
    for row in sly2.read_tsv(manifest):
        try:
            score = int(row["score"])
        except (KeyError, ValueError):
            continue
        if score <= HOST_DRAFT_MAX_SCORE and row["file"] not in HOST_DRAFT_UNITS and row["file"] not in HOST_SOUND_UNITS \
                and not row["file"].startswith("sdk/snd_") and row["name"] not in host_names:
            files.append(row["file"])
    return sorted(files)


HOST_STAGEABLE_HANDLERS = frozenset({"VBlankS_Interrupt__Fi", "ResetGs__Fv"})


def with_stageable_handlers(classified):
    """classified, with the interrupt handlers of HOST_STAGEABLE_HANDLERS counted as plain."""
    return [(row, "plain" if row["name"] in HOST_STAGEABLE_HANDLERS else name) for row, name in classified]


def holds_assembly(text):
    """whether a unit is left out for its assembly: some is outside its functions, or no function is left once those with assembly are."""
    remaining, count = without_assembly_functions(without_asm_labels(width_debt.without_comments(text)))
    return bool(LOCAL_ASSEMBLY.search(remaining)) or (count > 0 and re.search(r"\)\s*(?:const\s*)?\{", remaining) is None)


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
        elif holds_assembly(read_source(file)):
            left_out[file] = REASON_LOCAL_ASSEMBLY
        else:
            staged[file] = functions[file]
    return staged, left_out


# a cast of a constant in the console's register space (0x10000000 to 0x12001FFF), as `*(volatile u32 *)0x1000F590`
MMIO_ADDRESS = re.compile(r"(\(\s*(?:volatile\s+)?(?:unsigned\s+|signed\s+)?[A-Za-z_]\w*\s*(?:volatile\s*)?\*\s*\)\s*)(0[xX]1[0-2][0-9A-Fa-f]{6})\b")
MMIO_LIMIT = 0x12002000


def mmio_address(match):
    return "%sSLY2_MMIO(%s)" % (match.group(1), match.group(2)) if int(match.group(2), 16) < MMIO_LIMIT else match.group(0)


# the DMA channel handles older sources still keep in ints (the typed ones use DMACHANNEL *)
DMA_CHANNEL_HANDLE = re.compile(r"\bs32 sceDmaGetChan\(s32\);")
DMA_CHANNEL_VARIABLE = re.compile(r"\bextern s32 (g_pdmachanVif0|g_2de594|g_2de598|g_2de59c|g_2de5a0);")
NEXT_ARGUMENT = re.compile(r"__builtin_next_arg\(\s*(\w+)\s*\)\s*-\s*(?:0[xX][0-9a-fA-F]+|\d+)")
FORMAT_CONSUMER = re.compile(r"_vformat|vprintf_|vsprintf_")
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
ALLOCATOR_VARIABLES = r"(?:g_2f6380|g_2f6384|g_2f6388|g_2f639c|g_critsectBackMemory|g_apbBackMemoryMark)"
TYPED_EDITS = {
    ALLOCATOR_FILE: [
        (r"\b(" + ALLOCATOR_VARIABLES + r")_1AE[0-9A-F]{3}\b", r"\1", 15),
        (r"\(sptr\)&D_0047220F & ~0xF", "(sptr)sly2_host_heap_begin() & ~0xF", 1),
        # retail's own malloc and free are stubs (0 and nothing): on a host they would replace the C library's for the whole program
        (r'extern "C" \{\n(?:/\*[^\n]*\*/\n)?s32 malloc\(unsigned int(?: cb)?\) \{\n    return 0;\n\}\n\}\n', "", 1),
        (r'extern "C" \{\nvoid free\(void\) \{\n\n?\}\n\}\n', "", 1),
        (r"\A", 'extern "C" void *sly2_host_heap_begin(void);\n', 1),
    ],
    # PrimeSlotheap takes the slot heap as an `s32` and calls PvAllocSlotheapImpl without it (retail's a0 is still the heap): a pointer truncated to
    # 32 bits on a host, and a call with no argument.
    "util-alo/CreateSlotheapSwAlign_file.cpp": [
        (r"void FreeSlotheapPv\(s32, s32\);[^\n]*", "void FreeSlotheapPv(SLOTHEAP *, void **);", 1),
        (r"s32 PvAllocSlotheapImpl\(\);[^\n]*", "char *PvAllocSlotheapImpl(SLOTHEAP *);", 1),
        (r"void PrimeSlotheap\(s32 arg0\) \{\n    FreeSlotheapPv\(arg0, PvAllocSlotheapImpl\(\)\);",
         "void PrimeSlotheap(SLOTHEAP *arg0) {\n    FreeSlotheapPv(arg0, (void **)PvAllocSlotheapImpl(arg0));", 1),
    ],
    # InitXfm_file.cpp declares g_2a2dd0 twice, once with C++ linkage and once extern "C": a host compiler refuses (config/us/host_syntax.tsv).
    "alo-lo/InitXfm_file.cpp": [
        (r"(?m)^extern QW g_2a2dd0;", 'extern "C" QW g_2a2dd0;', 1),
        (r"void CLo_Clone\(\);", "void CLo_Clone(void *, void *);", 1),
        (r"    CLo_Clone\(\);\n    pxfmSrc->Slot50", "    CLo_Clone(pxfmNew, pxfmSrc);\n    pxfmSrc->Slot50", 1),
    ],
    # cmhost.h binds each retail function to an alias with an asm label: macOS puts an underscore in front of every C symbol, a label does not.
    "include/cmhost.h": [
        (r'#define CPHOST_ALIAS\(retail\) extern "C" void host_##retail\(void \*, void \*, void \*\) __asm__\(#retail\)',
         '#ifdef __APPLE__\n#define CPHOST_LABEL(retail) "_" #retail\n#else\n#define CPHOST_LABEL(retail) #retail\n#endif\n'
         '#define CPHOST_ALIAS(retail) extern "C" void host_##retail(void *, void *, void *) __asm__(CPHOST_LABEL(retail))', 1),
    ],
    # PvAllocCopyImpl takes the bytes to copy as an `int`, and DMAS_DetachCopy hands it a buffer: a pointer truncated to 32 bits on a host.
    "slotheap/PvAllocSlotheapClearImpl_file.cpp": [
        (r'extern "C" void CopyAb__FPvT0Ui\(void \*, int, int\);', 'extern "C" void CopyAb__FPvT0Ui(void *, const void *, unsigned);', 1),
        (r"void \*PvAllocCopyImpl\(ALLOCATOR \*arg0, int arg1, int arg2, int arg3\)", "void *PvAllocCopyImpl(ALLOCATOR *arg0, int arg1, const void *arg2, int arg3)", 1),
        # StaticInitMemory stores retail's vtable table in the global allocator g_2dd590, whose PvAlloc the game's C++ then calls as a virtual
        # (PvAllocCopyImpl): a host reads its own vtable format there (vtable_services.h).
        (r"g_2dd590\.field_0x0 = &g_vtableSwArena;", "sly2_host_set_vptr(&g_2dd590, (void *const *)&g_vtableSwArena);", 1),
        (r"\A", 'extern "C" void sly2_host_set_vptr(void *, void *const *);\n', 1),
        # InitArena stores retail's vtable table in the arena's first word, which a host reads as its own vtable pointer (PvAlloc is a virtual)
        (r"a->vt = g_vtableGlobalArena;", "sly2_host_set_vptr(a, (void *const *)g_vtableGlobalArena);", 1),
    ],
    # The matrix inversions take their two matrices as `s32`: a pointer truncated to 32 bits on a host. FInvertMatrix is the host's (backfills.h).
    "jsg/FInvertMatrix3_file.cpp": [
        (r"s32 FInvertMatrix__FiPfT1\(s32, s32, s32, s32\);", 'extern "C" int FInvertMatrix__FiPfT1(int, int, float *, float *);', 1),
        (r"(\w+) FInvertMatrix3__FP7MATRIX3T0\(s32 arg0, s32 arg1\)", r"\1 FInvertMatrix3__FP7MATRIX3T0(void *arg0, void *arg1)", 1),
        (r"void FInvertMatrix4__FP7MATRIX4T0\(s32 arg0, s32 arg1\)", "void FInvertMatrix4__FP7MATRIX4T0(void *arg0, void *arg1)", 1),
    ],
    # The stream's decompression window (EnableBufferedStreamUnpacking's second argument, the word at 0x24) is the console's scratchpad address, 0x70000000, which a host
    # cannot map (macOS arm64 has no memory below 4 GB): the word is pointer-wide and the callers pass the host's scratchpad block.
    "include/bislayout.h": [
        # the file stream's two virtuals (retail's table g_vtableBufferedFileStream slots 1 and 2, BufferedFileStream_Pump and _Close) are overridden by the port
        # (stream_services.cpp): the base's bodies trap, and Decompress calls RawPump when it needs more of the file
        (r"(class BufferedFileStream : public BufferedStream \{\npublic:\n)",
         r"\1#ifndef __mips__\n    virtual void Refill();\n    virtual void Close();\n#endif\n", 1),
    ],
    # The member block of the attachment classes (host/member_services.cpp): a second base with its own vtable. In C++ the classes derive from their real
    # base (retail's offsets are retail's), the matched C that writes against retail's layout calls the host's constructors, and the member initialiser is the
    # host's (it reads no vtable: the factory's vptr call attached the member's).
    "include/pzo_hide.h": [
        (r"(struct ATTACHCRV \{(?s:.*?)\n\};\n)",
         "#ifdef __cplusplus\n#include \"crv.h\"\nstruct ATTACHCRV : CRV {\n    MEMBER member;\n    union { struct BYTES8 kept; struct DLE dle; };\n    s32 field_0x1BC;\n};\n#else\n\\1#endif\n", 1),
        (r"(struct ATTACHCYL \{(?s:.*?)\n\};\n)",
         "#ifdef __cplusplus\n#include \"xfm.h\"\nstruct ATTACHCYL : XFM {\n    MEMBER member;\n    union { struct BYTES8 kept; struct DLE dle; };\n    f32 heightOffset;\n};\n#else\n\\1#endif\n", 1),
        (r"(struct ATTACHFLAT \{(?s:.*?)\n\};\n)",
         "#ifdef __cplusplus\nstruct ATTACHFLAT : XFM {\n    MEMBER member;\n    union { struct BYTES8 kept; struct DLE dle; };\n    s32 fNoReach;\n};\n#else\n\\1#endif\n", 1),
        (r"(struct ATTACHPT \{(?s:.*?)\n\};\n)",
         "#ifdef __cplusplus\nstruct ATTACHPT : XFM {\n    MEMBER member;\n    union { u8 unknown_0x104[0xC]; struct DLE dle; };\n    void *ploGrab;\n    f32 field_0x110;\n    sptr jsg;\n    s32 crsmg;\n    struct RSMG arsmg[4];\n    s32 ctaskreq;\n    u8 ataskreq[0x20];\n};\n#else\n\\1#endif\n", 1),
        (r"(struct ATTACHZONE \{(?s:.*?)\n\};\n)",
         "#ifdef __cplusplus\nstruct ATTACHZONE : XFM {\n    u8 unknown_0xE0[0x30];\n    QW field_0x110;\n    u8 unknown_0x120[0x10];\n    MEMBER member;\n    union { u8 unknown_0x154[0x8]; struct DLE dle; };\n    void *field_0x15C;\n};\n#else\n\\1#endif\n", 1),
    ],
    "pzo-hide/bevy_player_p6_182c70.c": [
        (r"void SetAloFreezeMode\(void \*, s32\);\n\nvoid bevy_player_p6_182c70\(struct MEMBER \*member\) \{(?s:.*?)\n\}\n",
         "void sly2_host_member_start(struct MEMBER *);\n\nvoid bevy_player_p6_182c70(struct MEMBER *member) {\n    sly2_host_member_start(member);\n}\n", 1),
    ],
    "pzo-hide/AttachFlat_Init.c": [
        (r"void AttachFlat_Init\(struct ATTACHFLAT \*attach\) \{(?s:.*?)\n\}\n",
         "void sly2_host_attach_flat_init(struct ATTACHFLAT *);\n\nvoid AttachFlat_Init(struct ATTACHFLAT *attach) {\n    sly2_host_attach_flat_init(attach);\n}\n", 1),
    ],
    "pzo-hide/AttachCyl_Init.c": [
        (r"void AttachCyl_Init\(struct ATTACHCYL \*attach\) \{(?s:.*?)\n\}\n",
         "void sly2_host_attach_cyl_init(struct ATTACHCYL *);\n\nvoid AttachCyl_Init(struct ATTACHCYL *attach) {\n    sly2_host_attach_cyl_init(attach);\n}\n", 1),
    ],
    "hide-splice-gc/AttachZone_Init.c": [
        (r"void AttachZone_Init\(struct ATTACHZONE \*zone\) \{(?s:.*?)\n\}\n",
         "void sly2_host_attach_zone_init(struct ATTACHZONE *);\n\nvoid AttachZone_Init(struct ATTACHZONE *zone) {\n    sly2_host_attach_zone_init(zone);\n}\n", 1),
    ],
    "hide-splice-gc/AttachPt_Init.c": [
        (r"void AttachPt_Init\(struct ATTACHPT \*attach\) \{(?s:.*?)\n\}\n",
         "void sly2_host_attach_point_init(struct ATTACHPT *);\n\nvoid AttachPt_Init(struct ATTACHPT *attach) {\n    sly2_host_attach_point_init(attach);\n}\n", 1),
    ],
    "hide/InitHbsk__FP4HBSK.c": [
        (r"void InitHbsk__FP4HBSK\(struct HBSK \*phbsk\) \{(?s:.*?)\n\}\n",
         "void sly2_host_hbsk_init(struct HBSK *);\n\nvoid InitHbsk__FP4HBSK(struct HBSK *phbsk) {\n    sly2_host_hbsk_init(phbsk);\n}\n", 1),
    ],
    "geom/buffered_stream.cpp": [
        (r"new \(stream\) BufferedMemoryStream;", "new (stream) BufferedMemoryStream();", 1),
        # The reader wrappers hand their arguments on in registers (a thunk with no parameters, a matrix reader with `s32` pointers): a host
        # passes nothing on and truncates the pointers, so they name their parameters.
        (r"s32 ReadBufferedStreamData_117968\(\); +/\* extern \*/", "s32 ReadBufferedStreamData_117968(void *, int, void *); /* extern */", 1),
        (r"void ReadBufferedStreamBytes\(void\) \{\n    ReadBufferedStreamData_117968\(\);",
         "s32 ReadBufferedStreamBytes(void *stream, int count, void *dest) {\n    return ReadBufferedStreamData_117968(stream, count, dest);", 1),
        (r"s32 ReadBufferedStreamBytes_118420\(void \*, s32, s32\); /\* extern \*/", "s32 ReadBufferedStreamBytes_118420(void *, int, void *); /* extern */", 1),
        (r"s32 ReadBufferedU16_118420\(\); +/\* extern \*/", "s32 ReadBufferedU16_118420(void *); /* extern */", 1),
        (r"ReadBufferedU16_118420\(\), 0\);", "ReadBufferedU16_118420(stream), 0);", 1),
        (r"s32 ReadBufferedVector3_117ED0\(s32, s32\);", "s32 ReadBufferedVector3_117ED0(void *, void *);", 1),
        (r"void ReadBufferedRotation3\(s32 stream, s32 rows\) \{", "void ReadBufferedRotation3(void *stream, char *rows) {", 1),
        (r'extern "C" void ReadBufferedRotation3_117F18\(\); /\* extern \*/', 'extern "C" void ReadBufferedRotation3_117F18(void *, void *); /* extern */', 1),
        (r"    ReadBufferedRotation3_117F18\(\);\n", "    ReadBufferedRotation3_117F18(stream, matrix);\n", 1),
        # the mesh's faces hold pointers: the array is allocated by the host's record size
        (r"mesh->faceCount << 5;", "mesh->faceCount * sizeof(MeshFace);", 1),
    ],
    # GEOM's three blocks (the BSP tree and the two meshes) hold pointers: wider on a host.
    "include/geom.h": [
        (r"field_0x68\[0x10\]", "field_0x68[0x18]", 2),
        (r"field_0x78\[0x18\]", "field_0x78[0x30]", 2),
        (r"field_0x90\[0x18\]", "field_0x90[0x30]", 2),
    ],
    # CSo_LoadFromBrx writes retail's record (0xB0 bytes, a local view of GEOM); a host's GEOM is wider, so it writes the shared type.
    "sm-so/CSo_LoadFromBrx.cpp": [
        (r"struct GEOMDATA \{ int word\[6\]; \};", "#include \"geom.h\"\nstruct GEOMDATA { int word[6]; };\nstatic inline void SetGeomBit(GEOM *geom, int bit, int value) { geom->grf = (geom->grf & ~(1ULL << bit)) | ((u64)(value & 1) << bit); }", 1),
        (r"\(count \+ extra\) \* 0xB0;", "(count + extra) * (int)sizeof(GEOM);", 1),
        (r"            rec = &\(\(SOREC \*\)pso->ageom\)\[index\];[\s\S]*?rec->flagC = ReadBufferedS8\(pbis\);\n",
         """            GEOM *geomRecord = &pso->ageom[index];
            geomRecord->pso = pso;
            int shapeId = ReadBufferedS16(pbis);
            geomRecord->pxf = (XF *)pso->PxfFromRef(shapeId);
            geomRecord->alo = ReadBufferedS32(pbis);
            SetGeomBit(geomRecord, 48, ReadBufferedS8(pbis));
            SetGeomBit(geomRecord, 49, ReadBufferedS8(pbis));
            geomRecord->radius = ReadBufferedFloat(pbis);
            ReadMeshFromStream(pbis, (GEOMDATA *)geomRecord->field_0x78);
            if (geomRecord->pxf == 0) {
                geomRecord->pxf = (XF *)g_xfIdentity;
                __builtin_memcpy(geomRecord->field_0x90, geomRecord->field_0x78, sizeof geomRecord->field_0x90);
            } else {
                CloneGeom((GEOMDATA *)geomRecord->field_0x78, 0, (GEOMDATA *)geomRecord->field_0x90);
            }
            ReadFaceTree(pbis, (GEOMDATA *)geomRecord->field_0x90, geomRecord->field_0x68);
            index++;
            geomRecord->grftak = ReadBufferedU32(pbis);
            geomRecord->ashGrf[2] = ReadBufferedS16(pbis);
            geomRecord->cfixed = ReadBufferedS16(pbis);
            SetGeomBit(geomRecord, 50, ReadBufferedS8(pbis));
""", 1),
        (r"req.cb = 0xE0;", "req.cb = (int)sizeof(PHYS);", 1),
        (r"        int offset = index \* 0xB0;[\s\S]*?\} while \(index < pso->cgeom \+ extra\);\n",
         """        do {
            pso->ageom[index].ashGrf[2] = -10;
            index++;
        } while (index < pso->cgeom + extra);
""", 1),
    ],

    "po-screen/PrepareBlotMovie.cpp": [
        (r"void EnableBufferedStreamUnpacking\(STREAM \*, int, int\);", "void EnableBufferedStreamUnpacking(STREAM *, int, sptr);", 1),
        (r"EnableBufferedStreamUnpacking\(&stream, 0x4000, 0x70000000\);", "EnableBufferedStreamUnpacking(&stream, 0x4000, (sptr)sly2_host_scratchpad());", 1),
        (r"\A", 'extern "C" void *sly2_host_scratchpad(void);\n', 1),
    ],
    "new_20e040/ExecuteSwLoadRequest.cpp": [
        (r"void EnableBufferedStreamUnpacking\(STREAM \*, int, int\);", "void EnableBufferedStreamUnpacking(STREAM *, int, sptr);", 1),
        (r"EnableBufferedStreamUnpacking\(&stream, 0x4000, 0x70000000\);", "EnableBufferedStreamUnpacking(&stream, 0x4000, (sptr)sly2_host_scratchpad());", 1),
        (r"\A", 'extern "C" void *sly2_host_scratchpad(void);\n', 1),
    ],
    # A stream built by placement new with no parentheses is default-initialised: its cursors (flags, pb, cb, pbRaw, cbRaw) stay whatever the stack held, where
    # retail's constructor zeroes them, and the first read pumps from a wild pointer. Parentheses value-initialise (zero) a class with no constructor of its own.
    "hide-splice-gc/BufferedStream_ConstructFromBuffer_file.cpp": [
        (r"new \(pstream\) BufferedFileStream;", "new (pstream) BufferedFileStream();", 1),
    ],
    # The emitters store their vtable at retail's offset 0xC (`((AMBVPTR *)pamb)->vptr = g_vtableAmb;`): on a host that lands in the middle of the object's
    # own fields, and the vptr, first in the host object, stays whatever the allocator held. The host vtable is built from retail's table (vtable_services.h).
    "new_1fbf20/InitStreamAmb.cpp": [
        (r"\(\(AMBVPTR \*\)(\w+)\)->vptr = (\w+);", r"sly2_host_set_vptr_sized(\1, (void *const *)\2, 36);", 1),
        (r"\A", 'extern "C" void sly2_host_set_vptr_sized(void *, void *const *, int);\n', 1),
    ],
    "sound/InitAmbBase.cpp": [
        (r"\(\(AMBVPTR \*\)(\w+)\)->vptr = (\w+);", r"sly2_host_set_vptr(\1, (void *const *)\2);", 1),
        (r"\A", 'extern "C" void sly2_host_set_vptr(void *, void *const *);\n', 1),
    ],
    "sound/InitAmb.cpp": [
        (r"\(\(AMBVPTR \*\)(\w+)\)->vptr = (\w+);", r"sly2_host_set_vptr(\1, (void *const *)\2);", 1),
        (r"\A", 'extern "C" void sly2_host_set_vptr(void *, void *const *);\n', 1),
    ],
    # ResolveStringTable's local arena is the four 4-byte words of retail's Arena; a host's (slotheap/PvAllocSlotheapClearImpl_file.cpp) holds two pointers, and
    # InitArena writes all of it: over the stack beside the arena, here the table pointer.
    "po-screen/ResolveStringTable.cpp": [
        (r"struct ARENA \{ int a, b, c, d; \};", "struct ARENA { void *a; int b; void *c; int d; };", 1),
    ],
    # LoadOptionsFromBrx indexes the option records as 0x28-byte words; a host's are EOPIDs (include/eopid.h: 16-byte PMFs), laid one after another in
    # data/brx.cpp, so the table steps by sizeof(EOPID). LoadOptionFromBrx is the port's (option_services.cpp).
    "brx/LoadOptionsFromBrx__FPvP14BufferedStream.cpp": [
        (r"struct Option_13F810 \{ int pad0; unsigned int flags; u8 unknown_0x8\[0x20\]; \};", '#include "eopid.h"\ntypedef EOPID Option_13F810;\nextern EOPID *g_host_option_table[];', 1),
        (r"option->flags", "option->grfeopid", 1),
        (r"Option_13F810 \*option = &D_002AC880\[index\];", "Option_13F810 *option = g_host_option_table[index];", 1),
    ],
    # LoadRefFromBrx writes a CRef as two 4-byte words (retail) and takes the stream as an `int`: a host's CRef is a tag and an 8-byte payload, and a stream
    # is a pointer.
    "new_13d8b8/LoadRefFromBrx.cpp": [
        (r"struct Ref_13E690 \{ int type; int value; \};", "struct Ref_13E690 { int type; int pad; int value; int pad2; };", 1),
        (r"(\w+ ReadBuffered\w+)\(int\);", r"\1(void *);", 5),
        (r"unsigned int kind, int stream\)", "unsigned int kind, void *stream)", 1),
    ],
    # CFramePtr_Assign takes the address of the counted pointer; InitSwRootFrame passes the world itself, whose first word is BASIC's pframe on the PS2 but the
    # vtable pointer on a host.
    # The world reserves the save variables' symbol table as 0xDC bytes: 53 four-byte bucket pointers, a count and a pointer. A host's SYMTAB (SymidFindSymtab's
    # own view, src/new_1d7780) holds eight-byte pointers: 0x1B8 bytes, which written over the world's next fields (the tasks' list).
    # memset is declared with retail's 32-bit size, which the units repeat (kept for them); the host modules (C++20) take the host's own
    "include/sly2.h": [
        (r'#ifdef __cplusplus\nextern "C" void \*memset\(void \*, int, unsigned int\);',
         '#if __cplusplus >= 202002L\n#include <string.h>\n#elif defined(__cplusplus)\nextern "C" void *memset(void *, int, unsigned int);', 1),
    ],
    "include/sw.h": [
        # TGT::Clear's memset is declared with retail's 32-bit size, which conflicts with a host's
        (r'(extern "C" void \*memset\(void \*, int, unsigned int\);)([^\n]*)', r"\n#if __cplusplus >= 202002L\n#include <string.h>\n#else\n\1\n#endif", 1),
        (r"u8 symtab\[0xDC\];", "#ifdef __mips__\n    u8 symtab[0xDC];\n#else\n    u8 symtab[0x1C0]; /* a host's SYMTAB: 53 pointers, a count and a pointer */\n#endif", 1),
    ],
    # InitSymtab sizes the entry array as 16 bytes an entry (retail's SYMENTRY: a hash and three 4-byte words); a host's holds two pointers.
    "new_1d7780/SnapshotSaveData_file.cpp": [
        (r"request\.cb = centry << 4;", "request.cb = centry * (int)sizeof(SYMENTRY);", 1),
    ],
    # UploadSwClut takes the texture pool (a ZPR, LoadSwFromBrx's local) as an `int` and hands it to AllocZpr: a pointer truncated to 32 bits on a host.
    "new_1e7a28/UploadSwClut.cpp": [
        (r"s64 AllocZpr\(int, int\);", "s64 AllocZpr(sptr, int);", 1),
        (r"void UploadSwClut\(SW \*self, int arg1\)", "void UploadSwClut(SW *self, sptr arg1)", 1),
        # Detach writes the chain's address through its last argument (a QW **): an `int` local overruns the stack and truncates the address.
        (r"void DetachPacketBuffer\(GIFS \*, int, int \*\);", "void DetachPacketBuffer(GIFS *, int, QW **);", 1),
        (r"void SendGsPacketAndWait\(DMACHANNEL \*, int\);", "void SendGsPacketAndWait(DMACHANNEL *, QW *);", 1),
        (r"        int handle;\n", "        QW *handle;\n", 1),
        # the chain's buffer must start on a quadword (EndPrim pads a cursor that is not on one with 8 bytes, which shifts every later tag)
        (r"char buffer\[0x800\];", "char buffer[0x800] __attribute__((aligned(16)));", 1),
        (r"int \*dmaDone = &handle;", "QW **dmaDone = &handle;", 1),
    ],
    # ReadSharedBitmapsHeader reads two ints from the load stream, which it takes as an `int`: a pointer truncated to 32 bits on a host.
    "sw-button/ReadSharedBitmapsHeader.cpp": [
        (r"int ReadBufferedS32\(int\);", "int ReadBufferedS32(void *);", 1),
        (r"void ReadSharedBitmapsHeader\(int flag, int stream\)", "void ReadSharedBitmapsHeader(int flag, void *stream)", 1),
    ],
    # LoadSwPzgraphFromBrx names the load stream an `int`: a pointer truncated to 32 bits on a host.
    "new_1c0920/LoadSwPzgraphFromBrx_file.cpp": [
        (r"extern \"C\" void LoadPzgraphFromBrx_1C0EC0\(void \*, int, int\);", 'extern "C" void LoadPzgraphFromBrx_1C0EC0(void *, int, void *);', 1),
        (r"extern \"C\" int ReadBufferedU32_1C0EC0\(int\);", 'extern "C" int ReadBufferedU32_1C0EC0(void *);', 1),
        (r"void LoadSwPzgraphFromBrx\(SW \*psw, int stream\)", "void LoadSwPzgraphFromBrx(SW *psw, void *stream)", 1),
        # InsertPathzoneEndpoints adds the endpoint array's address as a u32 (the operand order of retail's addu)
        (r"\(u32\)aep\)", "(sptr)aep)", 4),
    ],
    # StaticInit_Cnvo's unit declares g_2a2dd0 with C++ linkage at the top and as extern "C" further down: a host compiler refuses the pair
    "new_1942f0/StartJmpDirectionAseg_file.cpp": [
        (r"\nextern QW g_2a2dd0;\n", '\nextern "C" QW g_2a2dd0;\n', 1),
        # views of the jump: every field says its retail offset, by which jt_parts.py lays them out
        (r"    char pad0\[8\];\n    int iaseg;\n    char pad_c\[0x120 - 0xC\];\n    void \*apasegLand\[5\];\n    void \*apasegFall\[5\];",
         "    /* 0x8 */ int iaseg;\n    /* 0x120 */ void *apasegLand[5];\n    /* 0x134 */ void *apasegFall[5];", 1),
        (r"    u8 unknown_0x0\[0x108\];\n    float xLow;      /\* 0x108 \*/\n    float zLow;      /\* 0x10C \*/\n    float zMid;      /\* 0x110 \*/\n"
         r"    float xHigh;     /\* 0x114 \*/\n    float zHigh;     /\* 0x118 \*/\n    float zTop;      /\* 0x11C \*/",
         "    /* 0x108 */ float xLow;\n    /* 0x10C */ float zLow;\n    /* 0x110 */ float zMid;\n    /* 0x114 */ float xHigh;\n    /* 0x118 */ float zHigh;\n    /* 0x11C */ float zTop;", 1),
    ],
    # The bitmap (BMP) and palette (CLUT, PALETTE) records hold a pointer after their first 0x14 and 0xC bytes (the stream fills the part before it): a host
    # widens that slot to 8 bytes, so what follows moves up (the BMP's quadword count to 0x20 and TEX0 to 0x28, the palette's count to 0x18 and TEX2 to 0x20; BMP
    # is 0x30 bytes, CLUT and PALETTE 0x28) and every view and every stride of the tables agrees with it.
    "include/shd.h": [
        (r"struct BMP \{\n    unsigned char unknown_0x0\[0x28\];\n\};", "struct BMP {\n    unsigned char unknown_0x0[0x30];\n};", 1),
        (r"struct CLUT \{\n    unsigned char unknown_0x0\[0x20\];\n\};", "struct CLUT {\n    unsigned char unknown_0x0[0x28];\n};", 1),
    ],
    "gs/BuildBmpGifs__FP3BMPiP4GIFS.cpp": [
        (r"u8 unknown_0xE\[0xA\];", "u8 unknown_0xE[0x12];", 1),
    ],
    "gs/BuildBmpTex0__FP3BMPi.cpp": [
        (r"u8 unknown_0xE\[0x12\];", "u8 unknown_0xE[0x1A];", 1),
    ],
    "gs/BuildClutTex2__FP4CLUTi.cpp": [
        (r"u8 unknown_0xA\[0xE\];", "u8 unknown_0xA[0x16];", 1),
    ],
    "gs/BuildClutGifs__FP4CLUTiP4GIFS.cpp": [
        (r"u8 unknown_0xA\[6\];\n    /\* 0x10 \*/ s32 quadwordCount;", "u8 unknown_0xA[0xE];\n    /* 0x18 */ s32 quadwordCount;", 1),
    ],
    "font-shd/LoadBitmapsFromBrx.cpp": [
        (r"g_cbmp \* 0x28;", "g_cbmp * 0x30;", 1),
        (r"ibmp \* 0x28;", "ibmp * 0x30;", 1),
    ],
    # SHD is wider on a host (pointers in it): its table is allocated by size, not by retail's 0x2C.
    "shd/LoadShadersFromBrx.cpp": [
        (r"g_cshd \* 0x2C;", "g_cshd * (int)sizeof(SHD);", 1),
    ],
    # RefSetArgsFromSplice returns its CRef by value to every binding (refsplice.h); a host passes that result's address in x8, not as a first argument,
    # so the definition returns it by value too.
    # A pair's CRef is 8 bytes in retail and 16 on a host (a pointer payload at 8): the local views of the pair step over it by that size.
    "new_256f48/CProc_DeletingDestructor.cpp": [
        (r"char ref\[8\];", "char ref[2 * sizeof(void *)];", 1),
    ],
    "new_256d40/CPairPtr_Destructor.cpp": [
        (r"char ref\[8\];", "char ref[2 * sizeof(void *)];", 1),
    ],
    "sdk/PairHandle_Assign.cpp": [
        (r"char ref\[8\];", "char ref[2 * sizeof(void *)];", 1),
    ],
    # The blot (class 126) is built on a host through its class's own layout: the factory allocates twice retail's size zeroed and returns the object,
    # and the constructor sets the vptr from retail's table (as the plain factories do) and writes the members by name.
    "new_100008/NewBlot.c": [
        (r"void \*NewBlot\(void\)\n\{\n    return Blot_Construct\(__builtin_new\(0x110\)\);\n\}",
         "void *sly2_host_object(void *, unsigned);\n\nvoid *NewBlot(void)\n{\n    void *object = __builtin_new(0x110 * 2);\n"
         "    sly2_host_object(object, 0x110 * 2);\n    Blot_Construct(object);\n    return object;\n}", 1),
    ],
    "po-screen/Blot_Construct.cpp": [
        (r"extern char g_vtableBlot;", "extern void *g_vtableBlot[];\nvoid sly2_host_set_vptr_sized(void *, void *const *, int);", 1),
        (r"BLOTVIEW \*Blot_Construct\(BLOTVIEW \*blot\) \{(?s:.*?)    return blot;\n\}",
         "BLOT *Blot_Construct(BLOT *blot) {\n    sly2_host_set_vptr_sized(blot, (void *const *)g_vtableBlot, 104);\n    blot->cur = -1;\n"
         "    for (unsigned index = 0; index < 10U; index++)\n        blot->alabel[index] = -1;\n    InitSl(&blot->sl, 0x68);\n    return blot;\n}", 1),
    ],
    "screen-font/LoadMovieDictionary.cpp": [
        (r"struct BLOT \{ u8 unknown_0x0\[0xC4\]; SLOTHEAP \*heap; \};", '#include "blot.h"', 1),
        (r"\(blot->heap, ", "((SLOTHEAP *)blot->palloc, ", 1),
    ],
    # The dynamic text allocator is an object with its vptr first on a host (as the memory globals' allocator beside it): retail stores its table at 0.
    "font-break/InitDynamicTextStatics.cpp": [
        (r"struct VTOBJ \{ void \*pvtbl; int index; \};", 'struct VTOBJ { void *pvtbl; int index; };\nextern "C" void sly2_host_set_vptr(void *, void *const *);', 1),
        (r"g_arenaBlotMovie\.pvtbl = g_vtableSwArena;", "sly2_host_set_vptr(&g_arenaBlotMovie, (void *const *)g_vtableSwArena);", 1),
    ],
    # The packet builders' cursors sit at the host classes' own offsets (dmas.h), not at retail's words of the flat views the character loader declares.
    "screen-font/LoadMovieCharacter.cpp": [
        (r'#include "bis.h"\n', '#include "bis.h"\n#include "dmas.h"\n', 1),
        (r"char \*pstart = gifs\.ab;", "char *pstart = (char *)((DMAS *)(void *)&gifs)->pbBase;", 1),
        (r"char \*pcur = gifs\.pb;", "char *pcur = (char *)((DMAS *)(void *)&gifs)->pbCur;", 1),
    ],
    # The toggle's state list is a CRef pointer in its second argument (the binding passes `&states`).
    # A script's command list follows the LO it derives from: 152 bytes on a host (retail's 0x50), the size of lo.h's LO there.
    "include/script.h": [
        (r"struct SCRIPT \{\n    u8 unknown_0x0\[0x50\];", "struct SCRIPT {\n#ifdef __mips__\n    u8 unknown_0x0[0x50];\n#else\n    u8 unknown_0x0[152];\n#endif", 1),
    ],
    # An act's vtable is retail's table written as pointer-wide words: an entry (delta and index, the function) is 16 bytes, so the first entry
    # that the view skips is two words.
    "include/act.h": [
        (r"struct ACTVT \{\n    u8 unknown_0x0\[0x8\];", "struct ACTVT {\n    u8 unknown_0x0[2 * sizeof(void *)];", 1),
    ],
    "spliceobj/RefGetOption_file.cpp": [
        (r"char ref\[8\];", "char ref[2 * sizeof(void *)];", 1),
        # The argument collector takes the list's CRef and returns a CRef by value as its callers declare (retail passes the result and the
        # list in registers, and reads the list as a tag and a pair pointer): the draft's node and list views were retail's 32-bit layout.
        (r"struct NODE \{ u8 unknown_0x0\[8\];(?s:.*?)    return result;\n\}\n",
         """extern "C" CRef RefSetArgsFromSplice__FiP4CRefP4OTYPe_2013D8(int, CRef *, int *, ...);

extern "C" CRef RefSetArgArrayFromList(CRef *list, int otyp, int unused, int *pcArg, int *apvArg)
{
    CRef result;
    result.m_tagk = TAGK_Nil;
    *pcArg = 0;
    if (list->m_tagk != 0) {
        for (CPAIR *node = (CPAIR *)list->m_tag.m_ppair; node != 0; node = node->next) {
            CRef refItem;
            refItem.m_tagk = TAGK_Nil;
            void *slot = &apvArg[*pcArg];
            if ((otyp & 0x2000) && !(otyp & 0x9000))
                slot = &((void **)apvArg)[*pcArg]; /* an object's address takes a pointer's room (SetGuardRefLists) */
            refItem = RefSetArgsFromSplice__FiP4CRefP4OTYPe_2013D8(1, (CRef *)node->ref, &otyp, slot);
            *pcArg = *pcArg + 1;
        }
    }
    result.SetTag(TAGK_Void);
    return result;
}
""", 1),
        # An object's address is stored whole, into the pointer-wide variable object_arguments.py gives the binding.
        (r"(\} else if \(type & 0x2000\) \{\n\s*)goto store;", r"\1*(void **)dst = q.m_tag.m_pbasic;", 1),

        (r'extern "C" void \*RefSetArgsFromSplice__FiP4CRefP4OTYPe\(void \*pret, int carg, void \*a2, void \*a3, \.\.\.\)',
         'extern "C" CRef RefSetArgsFromSplice__FiP4CRefP4OTYPe(int carg, void *a2, void *a3, ...)', 1),
        (r"    RefSetPvsFromSplice__FiP4CRefP4OTYPPPv_201360\(pret, carg, a2, a3, apv\);\n    return pret;",
         "    CRef result;\n    RefSetPvsFromSplice__FiP4CRefP4OTYPPPv_201360(&result, carg, a2, a3, apv);\n    return result;", 1),
    ],
    # The stage switch's actions pass the switch as `s32` and call its range test with no argument (retail leaves the register alone): pointers, and the
    # argument named.
    "mpeg-memcard/mpeg_memcard_1bba60.cpp": [
        (r"(FStgSwitchInStageRange_[0-9A-F]+)\(\);", r"\1(void *);", 6),
        (r"(PactAddStgAction_1BB[BC][0-9A-F]+)\(s32, s32\);", r"\1(void *, s32);", 4),
        (r"(void func_001F(?:6978|6AC8|69F8|6B48))\(s32, s32\);", r"\1(void *, s32);", 4),
        (r"void (AddStgAction\w+)\(s32 stage, s32 argument\) \{", r"void \1(void *stage, s32 argument) {", 4),
        (r"if \((FStgSwitchInStageRange_1BB[BC][0-9A-F]+)\(\) == 0\)", r"if (\1(stage) == 0)", 4),
        (r"PstageStgSwitchCur_1BBDB0\(s32, s32 \*\)", "PstageStgSwitchCur_1BBDB0(void *, s32 *)", 1),
        (r"PactAddStgAction\(s32 stage, s32 kind\)", "PactAddStgAction(void *stage, s32 kind)", 1),
        (r"s32 FStgSwitchDone\(void\) \{\n    return FStgSwitchInStageRange_1BBE48\(\) == 0;", "s32 FStgSwitchDone(void *stage) {\n    return FStgSwitchInStageRange_1BBE48(stage) == 0;", 1),
        (r"if \(FStgSwitchInStageRange_1BBE68\(\) == 0\)", "if (FStgSwitchInStageRange_1BBE68(stage) == 0)", 1),
        (r"s32 SO_OnPoolClaim\(\);", "s32 SO_OnPoolClaim(SO *);", 1),
        (r"    SO_OnPoolClaim\(\);\n", "    SO_OnPoolClaim(object);\n", 1),
    ],
    # The stage switch's nodes (0x10 bytes) and actions (8) hold a pointer in a union and so are wider on a host: its tables are sized by the types.
    # The glob table is indexed as GLOBENTRY everywhere (HideAloGlob and its kin, the clone copy): its allocation is sized by that type, not by the
    # loader's own view of an entry (GLOBINFO, narrower on a host).
    "new_167320/LoadGlobsetFromBrx.cpp": [
        (r"pglobset->cglob \* sizeof\(GLOBINFO\)", "pglobset->cglob * sizeof(GLOBENTRY)", 1),
        (r"    void \*pxf;\n    u8 unknown_0x8\[4\];\n", "    void *pxf;\n    void *pmat;\n", 1),
    ],
    # The current camera step of a zone, through views of the zone at retail's offsets: TN::pstepCurrent is where the class puts it. The options of a
    # step (D_002AE450 and those after it) reach it through PtnfnFromTn.
    "unsorted/GetTnStepCid.c": [
        (r"struct FOCUSOWNER \{[^}]*\};", '#include "tn.h"', 1),
        (r"struct FOCUSOWNER \*owner", "struct TN *owner", 1),
        (r"\*owner->pfocus", "*(s32 *)owner->pstepCurrent", 1),
    ],
    "unsorted/PtnfnFromTn.c": [
        (r"struct FOCUSOWNER \{[^}]*\};", '#include "tn.h"', 1),
        (r"struct FOCUSOWNER \*owner", "struct TN *owner", 1),
        (r"owner->pfocus", "(struct FOCUS *)owner->pstepCurrent", 1),
    ],
    "unsorted/SetTnOffsetScale.cpp": [
        (r"struct TN \{[^}]*\};", '#include "tn.h"', 1),
        (r"ptn->pstepCur->", "((TNFN *)ptn->pstepCurrent)->", 3),
    ],
    "unsorted/GetTnOffsetScale.c": [
        (r"struct FOCUSOWNER \{[^}]*\};", '#include "tn.h"', 1),
        (r"struct FOCUSOWNER \*owner", "struct TN *owner", 1),
        (r"owner->pfocus->ratio", "((struct FOCUS *)owner->pstepCurrent)->ratio", 1),
    ],
    # The loaders' view of a glob's entry (GLOBINFO) is GLOBENTRY under other names: on a host it needs the same pointers, or the flags and the chain
    # land on other members and BindGlobset steps through the table by the wrong size.
    "include/glob.h": [
        (r"(void \*pxf;\n)    u8 unknown_0x8\[4\];\n", r"\1    void *pmat;\n", 1),
        (r"/\* 0x10 \*/ u32 dma;\n    /\* 0x14 \*/ s32 field_0x14;", "/* 0x10 */ void *dma;\n    /* 0x14 */ s32 field_0x14;", 1),
        (r"(GLOBWEIGHT \*aweight;\n)    u8 unknown_0x1C\[0xC\];", r"\1    void *pviews;\n    u8 unknown_0x20[4];\n    void *pgeom;", 1),
    ],
    # A curve is a transform (XFM: its local matrix at 0x60, its world matrix at 0xA0 and the transform pointer ahead of them), whose fields follow
    # XFM's: the view of its bytes as an LO and unnamed words put the world matrix on top of the curve's own fields on a host.
    "include/crv.h": [
        (r'#include "lo.h"\nstruct CRV : LO \{\n    u8 unknown_0x50\[0x10\];\n    /\* 0x60 \*/ f32 mat\[16\];[^\n]*\n    u8 unknown_0xA0\[0x40\];\n',
         '#include "xfm.h"\nstruct CRV : XFM {\n', 1),
    ],
    "new_1e7a28/PcrvNew.cpp": [
        (r"float \*pmat = pcrv->mat;", "float *pmat = (float *)&pcrv->matLocal;", 1),
        (r"pcrv->mat\[0\] = 1\.0f;", "pmat[0] = 1.0f;", 1),
    ],
    # The obstacle's hierarchy hooks take the object as `s32` and call the base's with no argument (retail leaves the register alone): pointers, and the
    # argument passed.
    "mpeg-memcard/Obstacle_Init_file.cpp": [
        # the group list's item offset is where the member's entry is in the host object (retail's 0x1D0 lands inside the curve)
        (r"InitDl\(&self->members, 0x1D0\);", "InitDl(&self->members, (int)__builtin_offsetof(OBSTACLE, dleLink));", 1),
        (r"    u8 unknown_0x1C4\[0x14\];\n", "    u8 unknown_0x1C4[0xC];\n    DLE dleGroup;  /* the entry in SW::dlObstacleGroup (retail's 0x1D0) */\n    u8 unknown_0x1D4[0x4];\n", 1),
        (r"(extern \"C\" OBSTACLEGROUP \*PloNew\(int, int, int, int\);)", r'\1\nextern "C" const int sly2_host_obstaclegroup_link = (int)__builtin_offsetof(OBSTACLEGROUP, dleGroup);', 1),
        (r"s32 AddLoHierarchy\(\);", "s32 AddLoHierarchy(void *);", 1),
        (r"void AppendDlEntry\(s32 \*, s32\);", "void AppendDlEntry(s32 *, void *);", 1),
        (r"void Obstacle_AddLoHierarchy\(s32 arg0\) \{\n    AddLoHierarchy\(\);", "void Obstacle_AddLoHierarchy(void *arg0) {\n    AddLoHierarchy(arg0);", 1),
        (r'extern "C" void RemoveLoHierarchy\(\);', 'extern "C" void RemoveLoHierarchy(void *);', 1),
        (r"    RemoveLoHierarchy\(\);\n    group = obstacle->group;", "    RemoveLoHierarchy(obstacle);\n    group = obstacle->group;", 1),
    ],
    # A class's clone function is called with the copy and what it copies (virtual slot 40, CloneLoVirtual); the draft's callers of the base class's clone
    # pass what they were given in registers the source does not name, and a host passes arguments only when they are written.
    # A CRef copy moves the whole payload union: a pointer payload is 8 bytes on a host and the retail copy of one word truncates it.
    "emitter/CopyEffectSpawner.c": [
        (r"void CloneXfm\(\);", "void CloneXfm(void *, void *);", 1),
        (r"CopyEffectSpawner\(struct EMITTER \*emitter\) \{", "CopyEffectSpawner(struct EMITTER *emitter, struct EMITTER *base) {", 1),
        (r"    CloneXfm\(\);", "    CloneXfm(emitter, base);", 1),
    ],
    "alarm-button/CloneButton.c": [
        (r"void CSo_Clone\(\);", "void CSo_Clone(struct BUTTON *, struct BUTTON *);", 1),
        (r"void CloneButton\(struct BUTTON \*pbutton\) \{\n    CSo_Clone\(\);", "void CloneButton(struct BUTTON *pbutton, struct BUTTON *pbuttonBase) {\n    CSo_Clone(pbutton, pbuttonBase);", 1),
    ],
    "game-stepguard/CSeq_Clone.cpp": [
        (r'extern "C" void CLo_Clone\(JSG \*\);', 'extern "C" void CLo_Clone(JSG *, JSG *);', 1),
        (r"void CSeq_Clone\(JSG \*seq\)", "void CSeq_Clone(JSG *seq, JSG *base)", 1),
        (r"    CLo_Clone\(seq\);", "    CLo_Clone(seq, base);", 1),
    ],
    "game-stepguard/CloneLaser.cpp": [
        (r'extern "C" void CSo_Clone\(LASER \*\);', 'extern "C" void CSo_Clone(LASER *, LASER *);', 1),
        (r"void CloneLaser\(LASER \*laser\)", "void CloneLaser(LASER *laser, LASER *base)", 1),
        (r"    CSo_Clone\(laser\);", "    CSo_Clone(laser, base);", 1),
    ],
    "pzo-hide/AttachFlat_Clone.cpp": [
        (r'extern "C" void CloneXfm\(void \*\);', 'extern "C" void CloneXfm(void *, void *);', 1),
        (r"void AttachFlat_Clone\(ATTACHFLAT \*attach\)", "void AttachFlat_Clone(ATTACHFLAT *attach, ATTACHFLAT *base)", 1),
        (r"    CloneXfm\(attach\);", "    CloneXfm(attach, base);", 1),
    ],
    "pzo-hide/AttachCyl_Clone.cpp": [
        (r'extern "C" void CloneXfm\(void \*\);', 'extern "C" void CloneXfm(void *, void *);', 1),
        (r"void AttachCyl_Clone\(ATTACHCYL \*attach\)", "void AttachCyl_Clone(ATTACHCYL *attach, ATTACHCYL *base)", 1),
        (r"    CloneXfm\(attach\);", "    CloneXfm(attach, base);", 1),
    ],
    # The heading reaches the rotation in the float argument register it arrived in; the call names the axis only.
    "ac-rog/SetSlotSoSmp_file.cpp": [
        (r"ROWS3 LoadRotateMatrixRad\(QW\);", "ROWS3 LoadRotateMatrixRad(QW, float);", 1),
        (r"LoadRotateMatrixRad\(g_2a2dc0\);", "LoadRotateMatrixRad(g_2a2dc0, radHeading);", 1),
    ],
    "new_1569b8/SpawnSwHitFx_file.cpp": [
        (r"void CloneXfm\(HITFXSENSOR \*\);", "void CloneXfm(HITFXSENSOR *, HITFXSENSOR *);", 1),
        (r"void CloneHitFxSensor\(HITFXSENSOR \*self\) \{", "void CloneHitFxSensor(HITFXSENSOR *self, HITFXSENSOR *base) {", 1),
        (r"    CloneXfm\(self\);", "    CloneXfm(self, base);", 1),
    ],
    # The C view of an emitter (a C source reads two of its fields) starts them after an XFM's size on a host (0x130), not retail's 0xE0.
    "include/emitter.h": [
        (r"\};\n#else\nstruct EMITTER \{\n    u8 unknown_0x0\[0xE0\];\n    /\* 0xE0 \*/ s32 ensured;",
         '};\ntypedef char check_EMITTER_C_view[(__builtin_offsetof(EMITTER, ensured) == 0x130) ? 1 : -1]; /* the C view of EMITTER starts its words there */\n#else\nstruct EMITTER {\n    u8 unknown_0x0[0x130];\n    /* 0x130 */ s32 ensured;', 1),
        # The emitter's block (EMITB) keeps retail's offsets on a host: its defaults are copied over it as one block (InitSpawnRecord), units read it
        # through views of their own (PostShrapnelEmit), and the option records name places in it counted from its members. The two pointers that do
        # not fit where retail has a word go behind the block, as members of EMITB; `pinfo` takes the unused word after it.
        (r"(    /\* 0x08 \*/ struct EMITBINFO \*pinfo;[^\n]*\n)    u8 unknown_0xC\[0x4\];\n", r"\1", 1),
        (r"    /\* 0x1C \*/ struct XFR \*pxfr;[^\n]*\n(?:[ \t]+(?:/\*)?[^;\n]*\*/\n)?", "    u8 unknown_0x1C[0x4];            /* retail's word of pxfr, below */\n", 1),
        (r"        /\* 0x1C \*/ s32 \*table;[^\n]*\n", "        s32 tableWord;           /* retail's word of EMITB::table */\n", 1),
        (r"(        struct EMITRIP emitrip;[^\n]*\n    \};\n)\};",
         r"\1    /* 0x1C */ struct XFR *pxfr;        /* FireExplsExplso (EXPLSO::pxfr goes here; the position is rotated by it) */\n"
         r"    s32 *table;                      /* retail's word at 0xDC, the blip kind: the colours (a count word, then the colours) */\n};\n"
         r"typedef char check_EMITB_host[(__builtin_offsetof(struct EMITB, emitok) == 0x10 && __builtin_offsetof(struct EMITB, oidReference) == 0x20\n"
         r"    && __builtin_offsetof(struct EMITB, vec) == 0x40 && __builtin_offsetof(struct EMITB, params) == 0xC0\n"
         r"    && __builtin_offsetof(struct EMITB, pxfr) == 0x100) ? 1 : -1];", 1),
    ],
    "missile-proxy/missile_proxy_12eb48.cpp": [
        (r"void SetAloFreezeMode\(s32, s32\);", "void SetAloFreezeMode(void *, s32);", 1),
        (r"void InitProxy\(s32 arg0\) \{", "void InitProxy(void *arg0) {", 1),
    ],
    # The object starts its first field (retail's 0xE0, where XFM ends) with the object as the argument: its place in a host's XFMOBJECT, not a sum.
    "button/InitXfmObject_file.cpp": [
        (r"void InitXfm\(\);", "void InitXfm(void *);", 1),
        (r"void bevy_player_p6_182c70\(s32\);", "void bevy_player_p6_182c70(void *);", 1),
        (r"void InitXfmObject\(s32 arg0\) \{\n    InitXfm\(\);\n    bevy_player_p6_182c70\(arg0 \+ 0xE0\);\n\}\n", "", 1),
        (r'extern "C" void PostLoLoad\(\);\n',
         'extern "C" void InitXfmObject(void *arg0) {\n    InitXfm(arg0);\n    bevy_player_p6_182c70((char *)arg0 + __builtin_offsetof(XFMOBJECT, unknown_0xE0));\n}\n\nextern "C" void PostLoLoad();\n', 1),
    ],
    # The bounding tree's loader is the host's (glob_services.cpp): the draft's copy is kept under another name.
    "new_167320/LoadGlobsetBndTreeFromBrx_file.cpp": [
        (r'extern "C" void LoadGlobsetBndTreeFromBrx\(GLOBSET_167870 \*pglobset, BIS_167870 \*pbis\)',
         'static void LoadGlobsetBndTreeFromBrxRetailLayout(GLOBSET_167870 *pglobset, BIS_167870 *pbis)', 1),
    ],
    # PjsgeAllocJsg reads the sequence through a view of its own at retail's offsets (0x50 and 0x58): the class's own fields are where a host puts them.
    "stepguard-jsg/PjsgeAllocJsg.cpp": [
        (r"struct JSG \{ u8 unknown_0x0\[0x50\]; int cjsge; JSGE \*ajsge; int cjsgeMax; \};", '#include "jsg.h"', 1),
        (r"JSGE \*pjsge = &pjsg->ajsge\[cjsge\];", "JSGE *pjsge = &((JSGE *)pjsg->ajsge)[cjsge];", 1),
    ],
    "mpeg-memcard/LoadStgSwitchFromBrx.cpp": [
        (r"req\.cb = 0x200;\n    pstgsw->anode = \(STGNODE \*\)\(\(char \*\)AllocateZeroedBackMemory\(Aligned\(&req\)\) \+ 0x10\);",
         "req.cb = (int)sizeof(STGNODE) * 0x21;\n    pstgsw->anode = (STGNODE *)((char *)AllocateZeroedBackMemory(Aligned(&req)) + sizeof(STGNODE));", 1),
        (r"req\.cb = pstgsw->cstage \* 0x10 \+ 0x10;", "req.cb = (pstgsw->cstage + 1) * (int)sizeof(STGNODE);", 1),
        (r"\(char \*\)pstgsw->anode - 0x10\) \+ 0x10\);", "(char *)pstgsw->anode - sizeof(STGNODE)) + sizeof(STGNODE));", 1),
        (r"req\.cb = pgroup->count \* 8;", "req.cb = pgroup->count * (int)sizeof(STGENT);", 1),
    ],
    "mpeg-memcard/InitStgSwitchPreStage.cpp": [
        (r"req\.cb = 0x200;", "req.cb = (int)sizeof(STGENT) * 0x40;", 1),
    ],
    "mpeg-memcard/AddStgSwitchStage.cpp": [
        (r"sp\.size = 0x200;", "sp.size = (int)sizeof(STGENT) * 0x40;", 1),
    ],
    # STGSWITCH is a solid object (CSo_LoadFromBrx loads it): its fields follow SO, whose size differs on a host, not a padded LO.
    "include/stgswitch.h": [
        (r'#include "lo.h"', '#include "so.h"', 1),
        (r"struct STGSWITCH : LO \{\n    u8 unknown_0x50\[0x100\];\n", "struct STGSWITCH : SO {\n", 1),
    ],
    # A clone-path scope (SCOPE, or CNODE in the clone-id file) holds pointers and a list header (SL, 0x18 bytes on a host): its size is the type's.
    "include/lo.h": [
        (r"u8 sl\[0xC\];", "u8 sl[0x18];", 1),
    ],
    "new_20e040/AllocSwBuffers.cpp": [
        (r"req\.cb = 0x28;\n    req\.cbAlign = 0x10;\n    SCOPE \*pscope", "req.cb = (int)sizeof(SCOPE);\n    req.cbAlign = 0x10;\n    SCOPE *pscope", 1),
    ],
    "new_1c90d0/MakeCloneId_file.cpp": [
        (r"    int field0C;\n    CNODE \*field10;", "    CNODE *field0C;\n    CNODE *field10;", 1),
    ],
    "new_1e7a28/LoadPalettesFromBrx.cpp": [
        (r"g_cpalette << 5;", "g_cpalette * (int)sizeof(PALETTE);", 1),
    ],
    # The rebase of the bitmap and palette data after the shader block is read: the offsets the stream holds sit in the pad before each record's pointer slot.
    "new_1e7a28/RelocatePalettes.cpp": [
        (r"void RelocatePalettes\(int dpv\)", "void RelocatePalettes(sptr dpv)", 1),
        (r"extern \"C\" MATERIAL \*g_abmp;", 'extern "C" char *g_abmp;', 1),
        (r"MATERIAL \*pmaterial = g_abmp;", "char *pmaterial = g_abmp;", 1),
        (r"if \(pmaterial->kind == 1\)\n                pmaterial->pdata = dpv \+ pmaterial->pdata;\n            pmaterial\+\+;",
         "if (((MATERIAL *)pmaterial)->kind == 1)\n                *(sptr *)(pmaterial + 0x18) = dpv + ((MATERIAL *)pmaterial)->pdata;\n            pmaterial += 0x30;", 1),
    ],
    "new_1e7a28/LoadPaletteFromBrx.cpp": [
        (r"(ReadBufferedStreamBytes\(pbis, 0x10, ppalette\);\n)", r"\1    ppalette->pdata = (unsigned *)(sptr) * (unsigned *)((char *)ppalette + 0xC);\n", 1),
    ],
    # The drafts of the two id table adders store an entry's address in an `int` slot; the host's tables (InitIdHashTables) hold pointers.
    # the unit's host form declares the second id table as entry pointers, and AddToIdTableB still stores an int in it
    "new_1ed1a8/new_1ed1a8_1ed3a8.c": [
        (r"g_apidTableB\[index\] = \(int\)entry;", "g_apidTableB[index] = entry;", 2),
    ],
    # Retail reads the reference count of a null block (address 0 is readable on the console, and holds a word below 2): the emitter has no block yet.
    "suv-end/PemitbEnsureSuv.cpp": [
        (r"(        emitter->ensured = ensk;\n)", r"\1        if (emitter->pemitb == 0) return 0;\n", 1),
    ],
    # GetOrCreateSoundParams keeps a retail-layout view of the explosion (a word at 0xF0) and returns the sound description as an `int`: on a host that is
    # EXPLS::pambdesc, and the pointer is wider than the word.
    "dzg-emitter/InitEmitb_file.cpp": [
        (r"typedef struct PSFX \{\n    u8 unknown_0x0\[0xF0\];\n    s32 soundParams;\n\} PSFX;\n\ns32 NewSfx__FPP3SFX\(\);(?s:.*?)return spawner->soundParams;\n\}",
         "void *NewSfx__FPP3SFX(); /* extern */\n\nvoid *GetOrCreateSoundParams(EXPLS *psfx) {\n    if (psfx->pambdesc == 0) {\n        psfx->pambdesc = (AMBDESC *)NewSfx__FPP3SFX();\n    }\n    return psfx->pambdesc;\n}", 1),
    ],
    # An animation's keyed events carry two data pointers (0x10 bytes on the console); a host's are wider. The retract list of an ASEG (a count and an
    # array pointer at 0xA8) had no fields.
    "include/asega.h": [
        (r"(/\* 0x4 \*/ s32 eatyp;[^\n]*\n)    u8 unknown_0x8\[0x8\];", r"\1    void *pv;                /* the event's data, by type (LoadAsegEventsFromBrx) */\n    void *pv2;", 1),
        (r"    u8 unknown_0xA8\[0x8\];\n", "    s32 cevtRetract;        /* CAseg_LoadFromBrx: the third event list (its count) */\n    void *aevtRetract;      /* and its array */\n", 1),
    ],
    "aseg/LoadAsegEventsFromBrx.cpp": [
        (r"PvAllocSwClear\(cevt \* 0x10\)", "PvAllocSwClear(cevt * sizeof(EVT_12F590))", 1),
    ],
    # The clone's parent is an `int` here, which cuts a host pointer to 32 bits.
    "new_13d8b8/PloCloneLo.cpp": [
        (r'extern "C" LO \*PloNew\(int, int, int, int\);', 'extern "C" LO *PloNew(int, void *, int, int);', 1),
        (r"LO \*PloCloneLo\(LO \*plo, int arg1\)", "LO *PloCloneLo(LO *plo, void *arg1)", 1),
    ],
    # The stack of transforms a clone's nested objects are loaded under keeps each as an `int` (PxfFromRef reads it back as an XF *).
    "vec-alo/PushXfStack.cpp": [
        (r"extern int g_apxfStack\[\];", "extern void *g_apxfStack[];", 1),
        (r"void PushXfStack\(int pxf\)", "void PushXfStack(void *pxf)", 1),
    ],
    # CFrame_AddParent hands its second argument (the parent frame) on to the slot's assignment in a register retail leaves untouched; a host must pass it.
    "splice-eval-splice-frame/bevy_splice_frame_set_parent_file.cpp": [
        (r'extern "C" void CFramePtr_Assign_127B40\(CFrame \*\*\);', 'extern "C" void CFramePtr_Assign_127B40(CFrame **, CFrame *);', 1),
        (r'extern "C" void CFrame_AddParent\(CFrame \*pframe\)', 'extern "C" void CFrame_AddParent(CFrame *pframe, CFrame *pparent)', 1),
        (r"(\(sptr\)&\(\(CFrame \*\)0\)->apframeParent\)\));", r"(sptr)&((CFrame *)0)->apframeParent), pparent);", 1),
    ],
    # The setter takes the emitter as an `int`, which cuts a host pointer to 32 bits.
    "suv-end/SetSuvSuvgk.cpp": [
        (r"struct EMITPARAMS \*PemitblipEnsureSuv\(int, int\);", "struct EMITPARAMS *PemitblipEnsureSuv(void *, int);", 1),
        (r"struct EMITPARAMS \*PemitripEnsureSuv\(int, int\);", "struct EMITPARAMS *PemitripEnsureSuv(void *, int);", 1),
        (r"void SetSuvSuvgk\(int arg0, int arg1\)", "void SetSuvSuvgk(void *arg0, int arg1)", 1),
    ],
    # The loader keeps its own views of the emitter and its block (`u8 unknown_0x0[0xE4]; EMITB *pemitb;`): the block pointer sits at 0xE4 only on the console.
    "new_258658/LoadExploFromBrx.cpp": [
        (r"struct EMITB \{ u8 unknown_0x0\[0x10\]; int emitok; u8 unknown_0x14\[0x1C\]; EMITMESH \*pemitmesh; \};\nstruct EMITTER \{ u8 unknown_0x0\[0xE4\]; EMITB \*pemitb; \};\n",
         '#include "emitter.h"\n', 1),
    ],
    # The script-heap varb and sidebag nodes: each file kept a view of its own (`int count; ... char ref[8]; ... next`), which is retail's layout only.
    # They use the shared types of sidebag.h (a host's CRef and pointers are wider).
    "new_256f48/VarbPtr_Destructor.cpp": [
        (r"struct Varb;\nstruct VarbPtr \{ Varb \*p; \};\nstruct Varb \{[^\n]*\};\n", '#include "sidebag.h"\ntypedef struct VARB Varb;\nstruct VarbPtr { Varb *p; };\n', 1),
        (r"--varb->count", "--varb->node.cref", 1),
        (r"VarbPtr_Destructor\(&varb->next, 2\)", "VarbPtr_Destructor((VarbPtr *)&varb->pvarbNext, 2)", 1),
        (r"CRef_Destruct\(varb->ref\)", "CRef_Destruct(&varb->ref)", 1),
    ],
    "bis-memcard/VarbPtr_Assign.cpp": [
        (r"struct Varb;\nstruct CVarbPtr \{ Varb \*p; \};\nstruct Varb \{[^\n]*\};\n", '#include "sidebag.h"\ntypedef struct VARB Varb;\nstruct CVarbPtr { Varb *p; };\n', 1),
        (r"pair->count\+\+", "pair->node.cref++", 1),
        (r"--old->count", "--old->node.cref", 1),
        (r"VarbPtr_Destructor\(&old->next, 2\)", "VarbPtr_Destructor((CVarbPtr *)&old->pvarbNext, 2)", 1),
        (r"CRef_Destruct\(old->ref\)", "CRef_Destruct(&old->ref)", 1),
    ],
    "memcard-suv/BASIC_Destruct.cpp": [
        (r"struct Varb \{[^\n]*\};\n", '#include "sidebag.h"\ntypedef struct VARB Varb;\ntypedef struct SIDEBAG Sidebag;\n', 1),
        (r"struct Sidebag \{[^\n]*\};\n", "", 1),
        (r"--sidebag->count", "--sidebag->node.cref", 1),
        (r"sidebag->varb;", "sidebag->pvarb;", 1),
        (r"--varb->count", "--varb->node.cref", 1),
        (r"VarbPtr_Destructor\(&varb->next, 2\)", "VarbPtr_Destructor(&varb->pvarbNext, 2)", 1),
        (r"CRef_Destruct\(varb->ref\)", "CRef_Destruct(&varb->ref)", 1),
    ],
    "new_12ae28/new_12ae28_12b0e8.cpp": [
        (r"struct Varb \{[^\n]*\};\n", '#include "sidebag.h"\ntypedef struct VARB Varb;\n', 1),
        (r"char \*dst = h\.p->ref;", "void *dst = &h.p->ref;", 1),
        (r"CRef_RefClone\(refClone, src->ref, frame, arg\)", "CRef_RefClone(refClone, &src->ref, frame, arg)", 1),
        (r"src->next", "src->pvarbNext", 2),
        (r"VarbPtr_Assign\(&cur->next, next\.p\)", "VarbPtr_Assign(&cur->pvarbNext, next.p)", 1),
        (r"--t->cref", "--t->node.cref", 2),
        (r"VarbPtr_Destructor\(&t->next, 2\)", "VarbPtr_Destructor(&t->pvarbNext, 2)", 2),
        (r"CRef_Destruct\(t->ref\)", "CRef_Destruct(&t->ref)", 2),
    ],
    # CLo_Clone reads the object's two script handles through a view of its first words (retail's BASIC starts with them; a host's starts with the vptr) and calls
    # the two cloners as functions returning a handle by value (arm64 passes that address in x8; the cloners take it as their first argument, as retail's ABI does).
    "light-stepguard/light_stepguard_1a53e0.cpp": [
        (r"SIDEBAGPTR_1A6730 PsidebagClone\(SIDEBAG \*psidebag, LO \*plo\);", "void *PsidebagClone(void *result, SIDEBAG *psidebag, u64 plo);", 1),
        (r"FRAMEPTR_1A6730 PframeClone\(FRAME_1A6730 \*pframe, LO \*plo\);", "void *PframeClone(void *result, FRAME_1A6730 *pframe, u64 plo);", 1),
        (r"LOHANDLES_1A6730 \*phandles = \(LOHANDLES_1A6730 \*\)plo;", "LOHANDLES_1A6730 *phandles = (LOHANDLES_1A6730 *)&plo->pframe;", 1),
        (r"LOHANDLES_1A6730 \*phandlesBase = \(LOHANDLES_1A6730 \*\)ploBase;", "LOHANDLES_1A6730 *phandlesBase = (LOHANDLES_1A6730 *)&ploBase->pframe;", 1),
        (r"            SIDEBAGPTR_1A6730 sidebagptr = PsidebagClone\(phandlesBase->psidebag, plo\);\n            SidebagPtr_Assign\(&phandles->psidebag, sidebagptr\.psidebag\);\n",
         "            char sidebagStorage[16] __attribute__((aligned(16)));\n            SIDEBAGPTR_1A6730 &sidebagptr = *(SIDEBAGPTR_1A6730 *)sidebagStorage;\n"
         "            PsidebagClone(&sidebagptr, phandlesBase->psidebag, (u64)(sptr)plo);\n            SidebagPtr_Assign(&phandles->psidebag, sidebagptr.psidebag);\n            sidebagptr.~SIDEBAGPTR_1A6730();\n", 1),
        (r"        CFramePtr_Assign\(&phandles->pframe, PframeClone\(phandlesBase->pframe, plo\)\.pframe\);\n",
         "        char frameStorage[16] __attribute__((aligned(16)));\n        FRAMEPTR_1A6730 &frameptr = *(FRAMEPTR_1A6730 *)frameStorage;\n"
         "        PframeClone(&frameptr, phandlesBase->pframe, (u64)(sptr)plo);\n        CFramePtr_Assign(&phandles->pframe, frameptr.pframe);\n        frameptr.~FRAMEPTR_1A6730();\n", 1),
        # The class record keeps retail's size; a host's objects are allocated twice as large (host_factory). A derived class's first fields sit in the tail padding
        # of LO (a class with virtuals does not pad its derived members out), so the copy starts where LO's last member ends, not at sizeof(LO).
        (r"CopyAb__FPvT0Ui\(\(char \*\)plo \+ sizeof\(LO\), \(char \*\)ploBase \+ sizeof\(LO\), pcls->cb - sizeof\(LO\)\);",
         "enum { kLoEnd = __builtin_offsetof(LO, unknown_0x44) + 0xC };\n    CopyAb__FPvT0Ui((char *)plo + kLoEnd, (char *)ploBase + kLoEnd, pcls->cb * 2 - kLoEnd);", 1),
    ],
    # CloneSuv names the shared count through a padded view whose pointer sits at 0xE4: the emitter's block count, found by the host (emitter_members.cpp).
    "suv/CloneSuv.c": [
        (r"void CloneXfm\(struct SUV \*suv, struct SUV \*suvSource\); /\* extern \*/", "void CloneXfm(struct SUV *suv, struct SUV *suvSource); /* extern */\ns32 *sly2_host_suv_share_count(void *suv);", 1),
        (r"pcshare = suv->pcshare;", "pcshare = sly2_host_suv_share_count(suv);", 1),
    ],
    # PpairSerializeIn returns a handle by value and its callers outside the file (ReadSpliceBlock) pass the result's address first, as retail's ABI does; arm64 passes
    # a by-value result in x8. The file's own recursion keeps the by-value form, and the symbol takes the address.
    "splice-ref-splice-sidebag/StaticInitializeSidebagSlotheaps_file.cpp": [
        (r'extern "C" PairHandle PpairSerializeIn\(BufferedStream \*pbis\)\n\{', 'static PairHandle PpairSerializeInValue(BufferedStream *pbis)\n{', 1),
        (r"PpairSerializeIn\(pbis\)", "PpairSerializeInValue(pbis)", 2),
        (r"(s32 CreateSlotheapSwAlign\(s32 \*, s32, s32, s32\); /\* extern \*/)",
         'extern "C" void PpairSerializeIn(PairHandle *result, BufferedStream *pbis)\n{\n    PairHandle handle = PpairSerializeInValue(pbis);\n'
         '    if (handle.p) handle.p->cref++;\n    result->p = handle.p;\n}\n\n\\1', 1),
    ],
    # ReadSpliceBlock: its views of the pair (count, ref and next at retail's offsets), of the block and of its entries (8 bytes each) are retail's; a host uses the shared pair,
    # sizes the allocations by the types, and takes the entry's CRef result the way arm64 returns it (the definition returns it by value).
    "button-spliceobj/InitSwRootFrame_file.cpp": [
        (r"CFramePtr_Assign\(world, PframeNew\(\)\);", "CFramePtr_Assign(&world->pframe, PframeNew());", 1),
        (r"struct PAIR_1FF858 \{[^\n]*\};\n", "typedef struct CPair PAIR_1FF858;\n", 1),
        (r"(ppair->)count", r"\1cref", 2),
        (r"work\.req\.cb = cEntry \* 8;", "work.req.cb = cEntry * (int)sizeof(ENTRY);", 1),
        (r"ref\.req\.cb = 0x10;", "ref.req.cb = (int)sizeof(BLOCK);", 1),
        (r"void RunSpliceBlockEntry\(WORK16 \*, SW \*, BLOCK \*, int\);", "CRef RunSpliceBlockEntry(SW *, BLOCK *, int);", 1),
        (r"            RunSpliceBlockEntry\(&work, psw, pblock, index\);\n            CRef_Destruct_1FF858\(&work\);\n", "            RunSpliceBlockEntry(psw, pblock, index);\n", 1),
    ],
    # The language table (D_002BFBD0) holds a count and a pointer per entry, now typed as pointers (8 bytes on a host); its reader takes the
    # entries as pairs of 32-bit words and writes the pointer through an `s32 *`.
    "ub-light/GetLanguageSet.cpp": [
        (r"struct INTPAIR \{ s32 first; s32 second; \};", "struct INTPAIR { sptr first; sptr second; };", 1),
        (r"\*pfirst = pentry->first;", "*pfirst = (s32)pentry->first;", 1),
        (r"\*psecond = pentry->second;", "*(sptr *)psecond = pentry->second;", 1),
    ],
}


def add_typed_edits(edits_by_unit):
    for unit, edits in edits_by_unit.items():
        TYPED_EDITS[unit] = TYPED_EDITS.get(unit, []) + edits


# The lists of the world that link the attachment and curve classes through a member (SW::dlCrv ... dlAttachZone, Sw_Construct) hold retail's item offset,
# and a retail entry is 8 bytes: a host entry is 16, so the member the entry lives in is a union with a DLE and the offset is the host's.
TYPED_EDITS["stream-chkpnt/Sw_Construct.cpp"] = [
    (r"InitDl__FP2DLi\(&this_->dlCrv, 0x1B4\);", "InitDl__FP2DLi(&this_->dlCrv, (int)__builtin_offsetof(CRV13, dle));", 1),
    (r"InitDl__FP2DLi\(&this_->dlPipe, 0x1B4\);", "InitDl__FP2DLi(&this_->dlPipe, (int)__builtin_offsetof(PIPE, dle));", 1),
    (r"InitDl__FP2DLi\(&this_->dlAttachCrv, 0x1B4\);", "InitDl__FP2DLi(&this_->dlAttachCrv, (int)__builtin_offsetof(ATTACHCRV, dle));", 1),
    (r"InitDl__FP2DLi\(&this_->dlAttachCyl, 0x104\);", "InitDl__FP2DLi(&this_->dlAttachCyl, (int)__builtin_offsetof(ATTACHCYL, dle));", 1),
    (r"InitDl__FP2DLi\(&this_->dlAttachFlat, 0x104\);", "InitDl__FP2DLi(&this_->dlAttachFlat, (int)__builtin_offsetof(ATTACHFLAT, dle));", 1),
    (r"InitDl__FP2DLi\(&this_->dlAttachPt, 0x104\);", "InitDl__FP2DLi(&this_->dlAttachPt, (int)__builtin_offsetof(ATTACHPT, dle));", 1),
    (r"InitDl__FP2DLi\(&this_->dlAttachZone, 0x154\);", "InitDl__FP2DLi(&this_->dlAttachZone, (int)__builtin_offsetof(ATTACHZONE, dle));", 1),
    (r"InitDl__FP2DLi\(&this_->dlObstacleGroup, 0x1D0\);", "InitDl__FP2DLi(&this_->dlObstacleGroup, sly2_host_obstaclegroup_link);", 1),
    (r"InitDl__FP2DLi\(&this_->dlObstacle, 0x1E0\);", "InitDl__FP2DLi(&this_->dlObstacle, (int)__builtin_offsetof(OBSTACLE, dleState));", 1),
    # the blots' stream list links its entries through BLOTSTREAM::pnext (retail's 0x4C)
    (r"InitSl\(&this_->slStream, 0x4C\);", "InitSl(&this_->slStream, (int)__builtin_offsetof(BLOTSTREAM, pnext));", 1),
    (r"\A", '#include "pipe.h"\n#include "pathzone.h"\n#include "blot.h"\nextern "C" const int sly2_host_obstaclegroup_link;\n', 1),
]

# LoadBlotFromBrx allocates a streamed blot's record at retail's 0x50 bytes: a host's is larger (its movie record and pointers are wider)
TYPED_EDITS["po-screen/LoadBlotFromBrx.cpp"] = [
    (r"request\.cb = 0x50;", "request.cb = sizeof(BLOTSTREAM);", 1),
]

# An obstacle sits in two lists through 8-byte members (retail's DLE); a host entry is 16 bytes and would overlap the next field.
TYPED_EDITS["include/pathzone.h"] = [
    (r"struct QB \{ char b\[8\]; \};", "struct QB { char b[16]; };", 1),  # Obstacle_Clone keeps the links with it: all of a host's
    (r"/\* 0x1D0 \*/ QB link;", "/* 0x1D0 */ union { QB link; DLE dleLink; };", 1),
    (r"/\* 0x1E0 \*/ QB state;", "/* 0x1E0 */ union { QB state; DLE dleState; };", 1),
]

TYPED_EDITS["screen-font/LoadMovieDictionary.cpp"].append(
    (r"#define MOVIE_CHARACTER_BYTES 0x40", "#define MOVIE_CHARACTER_BYTES 0x80", 1))
# A character is 0x80 bytes on the host, in the loader's record (MOVIECHARACTER) and the readers' (MOVIECHAR, fbsprite.h) alike: its header holds the
# owner pointer and its payload pointers (a font's dictionary, a window, a detached packet), which are retail's `int` words.
TYPED_EDITS["screen-font/LoadMovieCharacter.cpp"] = [
    (r"(/\* 0x08 \*/ void \*owner;\n)    u8 unknown_0xC\[4\];\n", r"\1", 1),
    (r"int packet;\n", "void *packet;\n", 3),
    (r"int characters;\n", "void *characters;\n", 1),
    (r"int window;\n", "void *window;\n", 1),
    (r"#define MOVIE_CHARACTER_BYTES 0x40", '#define MOVIE_CHARACTER_BYTES 0x80\ntypedef char CHARACTER_FITS[sizeof(MOVIECHARACTER) <= MOVIE_CHARACTER_BYTES ? 1 : -1];', 1),
    # the GIFS view: a host's GIFS has its vptr first, then pbMax, pbBase, pbCnt, pbCur
    (r"(struct GIFSBUFFER \{\n)    u8 unknown_0x0\[4\];\n    char \*start;\n    u8 unknown_0x8\[4\];\n    char \*cursor;\n    u8 unknown_0x10\[0x20\];",
     r"\1    void *vptr; char *pbMax; char *start; char *pbCnt; char *cursor;\n    u8 unknown_0x28[0x18];", 1),
]
TYPED_EDITS["include/fbsprite.h"] = [
    (r"u8 unknown_0x18\[0x28\];\n\};", "#ifdef __mips__\n    u8 unknown_0x18[0x28];\n#else\n    u8 unknown_0x18[0x60];\n#endif\n};", 1),
    (r"    u8 unknown_0xC\[4\];\n    /\* 0x10 \*/ s32 id;", "#ifdef __mips__\n    u8 unknown_0xC[4];\n#endif\n    /* 0x10 */ s32 id;", 1),
]

# The root list is SW + 0x2C and the root slots SW + 0x398C at retail: the host's are other places (SW's members, not base +- retail offsets).
TYPED_EDITS["light-stepguard/light_stepguard_1a53e0.cpp"].extend([
    (r"RemoveSwRoot\(base - 0x2C, lo->proot\);", "RemoveSwRoot((void *)&g_sw, lo->proot);", 1),
    (r"FreeSlotheapPv\(base \+ 0x3960, lo->proot\);", "FreeSlotheapPv((void *)&((SW *)&g_sw)->slotheapRoot, lo->proot);", 1),
])

TYPED_EDITS["new_1ed1a8/new_1ed1a8_1ed7a8.cpp"] = [
    (r"CopyAb__FPvT0Ui_1ED850\(temp_v0, pobj, pclassinfo->cb\);", "CopyAb__FPvT0Ui_1ED850(temp_v0, pobj, pclassinfo->cb * 2);", 1),
]
# The streamed glob loader and the shader list it reads, by the host's layouts: SHD::cpart is at 32 and SHD::apart at 40 (pointers are 8 bytes),
# the glob entry keeps the detached copy's pointer and the entry array in two 8-byte slots (the entry's spare bytes: 24 and 32), the loader's VIFS is
# the host's 0x38 bytes.
TYPED_EDITS["include/vifunpacktable.h"] = [
    (r"u8 unknown_0x0\[0x20\];\n    /\* 0x20 \*/ VIFUNPACKENTRY \*aentry;", "u8 unknown_0x0[0x28];\n    /* 0x28 on the host (SHD::apart) */ VIFUNPACKENTRY *aentry;", 1),
]
TYPED_EDITS["new_167320/LoadGlobsetBndTreeFromBrx_file.cpp"].extend([
    (r"struct REC2 \{ u8 unknown_0x0\[0x10\]; int detached; /\* reader: DMAS_DetachCopyPermanent destination \*/ u8 unknown_0x14\[4\]; ENTRY \*arr; \};",
     "struct REC2 { GLOBENTRY entry; };", 1),
    (r"u8 unknown_0xC\[0x50 - 0xC\]; \};", "u8 unknown_0xC[sizeof(GLOBWEIGHT) - 0xC]; };", 1),
    (r"rec2->arr = \(ENTRY \*\)PvAllocSwClear", "rec2->entry.aweight = (GLOBWEIGHT *)PvAllocSwClear", 1),
    (r"&rec2->arr\[count\]", "(ENTRY *)&rec2->entry.aweight[count]", 1),
    (r"&rec2->detached\)", "&rec2->entry.pvDma)", 1),
    # the finished chain's address comes back through a pointer to a pointer
    (r"(?m)^    int dmaOut;", "    void *dmaOut;", 3),
    # the instances of a glob are the host's (glob_services.cpp): the draft is kept under another name, so the loaders of this unit call the host's,
    # and the bound, the counts of the strips and the strips themselves are pointers
    (r'extern "C" void LoadGlobDuplicatesFromBrx\(void \*arg0,', "static void func_001699E8RetailLayout(void *arg0,", 1),
    (r'extern "C" void LoadGlobDuplicatesFromBrx\(void \*, GLOBREC \*, GLOBINFO \*, A18 \*, int, int, int, int, BufferedStream \*\);',
     'extern "C" void LoadGlobDuplicatesFromBrx(void *, GLOBREC *, GLOBINFO *, A18 *, int, int, int *, void *, BufferedStream *);', 2),
    (r'void func_001699E8_16CAA0\(void \*, REC \*, REC2 \*, int, int, int, int, int, BufferedStream \*\);',
     "void func_001699E8_16CAA0(void *, REC *, REC2 *, void *, int, int, int *, void *, BufferedStream *);", 1),
    (r"REC \*rec, REC2 \*rec2, int unused, int arg4, int arg5,", "REC *rec, REC2 *rec2, void *unused, void *arg4, int arg5,", 1),
    (r"char vifs\[0x30\];", "char vifs[0x40] __attribute__((aligned(8)));", 1),
    # the flags word is SO::field_0xD0, the member that follows the globset (retail's 0x50 after its start)
    (r"struct GLOB_16CAA0 \{ u8 unknown_0x0\[0x50\]; u64 flags; \};", "struct GLOB_16CAA0 { u8 unknown_0x0[sizeof(GLOBSET)]; u64 flags; };", 1),
])

# the unpack helper writes a pointer (the destination in the stream's buffer) through its last argument: an 8-byte slot on the host
TYPED_EDITS["new_167320/LoadGlobsetFromBrx.cpp"] = TYPED_EDITS.get("new_167320/LoadGlobsetFromBrx.cpp", []) + [
    (r"PvAllocSwClear\(pglobset->cpsaa \* 4\)", "PvAllocSwClear(pglobset->cpsaa * (int)sizeof(SAA *))", 1),
]
# The world's object search reads objects and scope nodes through views at retail's offsets; the host's are LO::psoParent 32, oid 48, ploNextOid 56,
# grfo 88 (its depth byte at 92), pscope 120; a scope node keeps its oid at 0 and its next at 8.
TYPED_EDITS["emitter-font/PdlFromSwOid_file.cpp"] = TYPED_EDITS.get("emitter-font/PdlFromSwOid_file.cpp", []) + [
    (r"struct LO_15E3E8 \{\n    int oid;\n    LO_15E3E8 \*pnext;\n    u8 unknown_0x8\[8\];\n    LO_15E3E8 \*paloParent;\n    u8 unknown_0x14\[0x14\];\n",
     "struct LO_15E3E8 {\n    int oid;\n    int pad4;\n    LO_15E3E8 *pnext;\n    u8 unknown_0x10[0x10];\n    LO_15E3E8 *paloParent;\n    u8 unknown_0x28[0x30];\n", 1),
    (r"struct LO_15E678 \{\n    u8 unknown_0x0\[0x10\];\n    LO_15E678 \*paloParent;\n    int pad14;\n    int oid;\n    LO_15E678 \*ploNextOid;\n    u8 unknown_0x20\[0xC\];\n    signed char depth;\n    u8 unknown_0x2D\[0xF\];\n    LO_15E3E8 \*ploMatch;\n\};",
     "struct LO_15E678 {\n    u8 unknown_0x0[0x20];\n    LO_15E678 *paloParent;\n    u8 unknown_0x28[8];\n    int oid;\n    int pad34;\n    LO_15E678 *ploNextOid;\n    u8 unknown_0x40[0x1C];\n    signed char depth;\n    u8 unknown_0x5D[0x1B];\n    LO_15E3E8 *ploMatch;\n};", 1),
]
# func_001F7B98 finds or creates the world's prize object (oid 0x187, class 0x12) and returns it (LoadDprizeFromBrx uses it); the object and its owner are
# pointers, not ints.
TYPED_EDITS["so-sm/so_sm_1f77c0.cpp"] = TYPED_EDITS.get("so-sm/so_sm_1f77c0.cpp", []) + [
    (r"s32 PloFindSwObject_thunk\(s32 \*, s32, s32, s32\); /\* extern \*/", "void *PloFindSwObject_thunk(void *, s32, s32, void *); /* extern */", 1),
    (r"s32 PloNew\(s32, s32, s32, s32\);     /\* extern \*/", "void *PloNew(s32, void *, s32, s32);     /* extern */", 1),
    (r"s32 func_001F7B98\(s32 arg0\) \{\n    s32 plo = PloFindSwObject_thunk\(&g_sw, 2, 0x187, arg0\);\n    if \(plo == 0\) \{\n        plo = PloNew\(0x12, arg0, 0x187, -1\);\n    \}\n    return plo;\n\}",
     "void *func_001F7B98(void *arg0) {\n    void *plo = PloFindSwObject_thunk(&g_sw, 2, 0x187, arg0);\n    if (plo == 0) {\n        plo = PloNew(0x12, arg0, 0x187, -1);\n    }\n    return plo;\n}", 1),
]
# An act's clone: the act's own vtable table keeps retail's words as pointers (slot k: delta at 16k, function at 16k + 8: the clone's slot 6 is at 0x60),
# the act base is 56 bytes (the vptr at 48) and the kind's own fields follow it, the object and the transform are pointers.
TYPED_EDITS["alo-missile/PactNew_file.cpp"] = TYPED_EDITS.get("alo-missile/PactNew_file.cpp", []) + [
    (r"    u8 unknown_0x0\[0x30\];\n    s16 dpActThis;\n    s16 unknown_0x32;\n    void \(\*pfnClone\)\(void \*, ACT \*, s32, s32\);",
     "    u8 unknown_0x0[0x60];\n    s16 dpActThis;\n    s16 unknown_0x62;\n    u8 unknown_0x64[4];\n    void (*pfnClone)(void *, ACT *, void *, void *);", 1),
    (r"ACT \*PactClone\(ACT \*pactSource, s32 arg1, s32 arg2\) \{", "ACT *PactClone(ACT *pactSource, void *arg1, void *arg2) {", 1),
]
TYPED_EDITS["emitter-lookat/CloneAct.cpp"] = TYPED_EDITS.get("emitter-lookat/CloneAct.cpp", []) + [
    (r"CopyAb__FPvT0Ui\(plookatDest->unknown_0x18 \+ 4, plookatSource->unknown_0x18 \+ 4, g_sw\.slotheapAct\.cb - 0x1C\);",
     "CopyAb__FPvT0Ui((char *)plookatDest + 56, (char *)plookatSource + 56, g_sw.slotheapAct.cb - 56);", 1),
]
# The acts of a limb (kind 7) and of a segment (kind 3) keep a pointer after the act, which their clone takes from the new transform: the clone's other
# arguments reach CloneAct in retail's registers, and the segment's pointer went through a 32-bit word.
add_typed_edits({
    "binoc-joy/binoc_joy_186610.cpp": [
        (r'extern "C" void CloneAct\(void \*\);', 'extern "C" void CloneAct(void *, void *, void *, void *);', 1),
        (r"void CloneAct1\(ACT1 \*pact\)\n\{\n    CloneAct\(pact\);",
         "void CloneAct1(ACT1 *pact, void *pactSource, void *palo, void *pxf)\n{\n    CloneAct(pact, pactSource, palo, pxf);", 1),
    ],
    "break-text/break_text_21c820.cpp": [
        (r"\*\(s32 \*\)&dst->tGoal = \*\(s32 \*\)&src->tArrive;", "*(struct XFMIRROR **)(&dst->act + 1) = src->pxfmirror;", 1),
        (r"\*\(s32 \*\)&act->act\.pxf->tArrive = \*\(s32 \*\)&act->tGoal;", "act->act.pxf->pxfmirror = *(struct XFMIRROR **)(&act->act + 1);", 1),
    ],
})
# The transform array of an ALO: its records are the host's XF (0x120 bytes; the two scale halfwords are at 200 and 202).
TYPED_EDITS["alo-lo/LoadAloFromBrx.cpp"] = TYPED_EDITS.get("alo-lo/LoadAloFromBrx.cpp", []) + [
    (r"req\.cb = count << 8;", "req.cb = count * (int)sizeof(XF);", 1),
    (r"u8 unknown_0x0\[0xAC\];\n    /\* 0xAC \*/ s16 limitLo;", "u8 unknown_0x0[200];\n    /* 200 on the host (retail's 0xAC) */ s16 limitLo;", 1),
]
# The emitter option target: the host EMITTER and its record's flag word (the shared header's, not a retail-offset view).
TYPED_EDITS["new_258658/PemitcurveEnsureEmitter.cpp"] = TYPED_EDITS.get("new_258658/PemitcurveEnsureEmitter.cpp", []) + [
    (r'#include "types.h"\nstruct EMITTER \{ u8 unknown_0x0\[0xE4\]; char \*pemitb; \};', '#include "emitter.h"', 1),
    (r"return \(int \*\)\(pemitter->pemitb \+ 0x10\);", "return (int *)&pemitter->pemitb->emitok;", 1),
]
TYPED_EDITS["new_258658/PemitpointEnsureEmitter.cpp"] = TYPED_EDITS.get("new_258658/PemitpointEnsureEmitter.cpp", []) + TYPED_EDITS["new_258658/PemitcurveEnsureEmitter.cpp"]
# The missile family's loader passes the object and the stream on (retail's registers carried them), the property list by address.
TYPED_EDITS["ac-rog/InitMissile_file.cpp"] = TYPED_EDITS.get("ac-rog/InitMissile_file.cpp", []) + [
    (r"s32 CSo_LoadFromBrx\(\);( *)/\* extern \*/", "extern \"C\" s32 CSo_LoadFromBrx(void *, void *);\\1/* extern */", 1),
    (r"void SetSoProperties\(s32, s32, s32 \*\);( *)/\* extern \*/", "extern \"C\" void SetSoProperties(void *, s32, void *);\\1/* extern */", 1),
    (r"void LoadMissileFromBrx\(s32 arg0\) \{\n    CSo_LoadFromBrx\(\);\n    SetSoProperties\(arg0, 1, &D_002C0258\);",
     "void LoadMissileFromBrx(void *pso, void *pbis) {\n    CSo_LoadFromBrx(pso, pbis);\n    SetSoProperties(pso, 1, (void *)&D_002C0258);", 1),
]
# A geom array holds one record more than retail's count says: a class adds a hull or a rider record after the load (CloneStepHullGeom, Swarm_PostLoad)
# and the retail extra-count slot says 0 for the classes whose tables the host dispatches to the default.
TYPED_EDITS["sm-so/CSo_LoadFromBrx.cpp"] = TYPED_EDITS.get("sm-so/CSo_LoadFromBrx.cpp", []) + [
    (r"req\.cb = \(count \+ extra\) \* \(int\)sizeof\(GEOM\);", "req.cb = (count + extra + 1) * (int)sizeof(GEOM);", 1),
]
# The splice option reads and writes name members by retail's offsets: the host moves them per class (host/option_services.cpp).
TYPED_EDITS["spliceobj/RefGetPeopid.cpp"] = TYPED_EDITS.get("spliceobj/RefGetPeopid.cpp", []) + [
    (r"char \*pv = \(char \*\)pbasic \+ peopid->get\.ibGet;", 'char *pv = (char *)pbasic + sly2_host_option_offset_target(peopid, grf, pbasic, peopid->get.ibGet);', 1),
    (r'#include "sly2.h"', '#include "sly2.h"\nextern "C" long sly2_host_option_offset_target(const void *peopid, unsigned grfopt, void *object, int retail);', 1),
]
# LoadGadgetObjFromBrx reads SO::pphys through a view at retail's 0xE8, which on a host is SO::globset: its two float stores landed in the object itself
# (SO::ploChildEnd's upper half). SOVIEW, which staging lays out as SO (c_views.py), says where it is.
TYPED_EDITS["tn-screen/LoadGadgetObjFromBrx.c"] = TYPED_EDITS.get("tn-screen/LoadGadgetObjFromBrx.c", []) + [
    (r"    u8 unknown_0x0\[0xE8\];\n    struct GADGETPHYS \*pphys;", "    u8 unknown_0x0[__builtin_offsetof(struct SOVIEW, pphys)];\n    struct GADGETPHYS *pphys;", 1),
    (r'#include "types\.h"\n', '#include "types.h"\n#include "soview.h"\n', 1),
]
# The cloth's vertex set copy is a mesh block, 0x30 bytes on the host (CloneGeom reads its edge words).
TYPED_EDITS["so-sm/CloneCloth.cpp"] = TYPED_EDITS.get("so-sm/CloneCloth.cpp", []) + [
    (r"struct VECSET \{ s32 count; QW \*avec; u8 unknown_0x8\[0x10\]; \};", "struct VECSET { s32 count; QW *avec; u8 unknown_0x10[0x20]; };", 1),
]
TYPED_EDITS["spliceobj/RefSetPeopid.cpp"] = TYPED_EDITS.get("spliceobj/RefSetPeopid.cpp", []) + [
    (r"void \*pv = \(char \*\)pbasic \+ peopid->set\.ibSet;", 'void *pv = (char *)pbasic + sly2_host_option_offset_target(peopid, grf, pbasic, peopid->set.ibSet);', 1),
    (r'#include "sly2.h"', '#include "sly2.h"\nextern "C" long sly2_host_option_offset_target(const void *peopid, unsigned grfopt, void *object, int retail);', 1),
]
# LoadAloIkLimbs allocates retail's 0xE0 bytes for a record whose four pointers are 8 bytes wide on a host.
TYPED_EDITS["binoc-joy/binoc_joy_186610.cpp"] = TYPED_EDITS.get("binoc-joy/binoc_joy_186610.cpp", []) + [
    (r"int cbRec = 0xE0;", "int cbRec = (int)sizeof(IKLIMB);", 1),
]
# soview.h is the C view of SO at retail's offsets (4-byte pointers, the vtable word at 0xC): on a host the members are where so.h puts them (the vptr first,
# 8-byte pointers). Staging then lays the view out as so.h's class (c_views.py), so a field upstream adds to SO moves these too.
TYPED_EDITS["include/soview.h"] = TYPED_EDITS.get("include/soview.h", []) + [
    (r"struct SOVIEW \{(?s:.*?)\n\};\n",
     "#ifdef __mips__\n\\g<0>#else\n"
     "struct SOVIEW {\n    const struct SOVT *vt;\n    u8 unknown_0x8[0x40];\n    struct SO *field_0x48;\n    u8 unknown_0x50[0x50];\n"
     "    struct XF *pxfLinear;\n    struct XF *pxfAngular;\n    struct XF *pxfRoot;\n    u8 unknown_0xB8[0xC8];\n"
     "    struct PHYSVIEW *pphys;\n    struct OXA *poxa;\n};\n#endif\n", 1),
]
# The emitter mesh is a host record of its own (host/emitmesh_services.cpp), 0x40 bytes where retail's is 0x30.
TYPED_EDITS["suv-end/SetSuvSuvs.cpp"] = TYPED_EDITS.get("suv-end/SetSuvSuvs.cpp", []) + [
    (r"emitb->pemitmesh = \(EMITMESH \*\)Alloc\(0x30\);", "emitb->pemitmesh = (EMITMESH *)Alloc(0x40);", 1),
]
# A camera policy's C initialiser stores retail's vtable; the host's policies are C++ objects whose constructor has set their own.
for _unit in ("cm-tn/InitCplcy.c", "tn-rip/InitCpman.c", "tn-rip/fun_00151208.c", "tn-rip/InitCplook.c", "tn-rip/fun_00151610.c", "tn-rip/fun_001518c8.c",
              "tn-rip/InitK30Cam.c", "tn/InitCptn.c"):
    TYPED_EDITS[_unit] = TYPED_EDITS.get(_unit, []) + [(r"    \w+->vtable = D_\w+;\n", "", 1)]
# The emitter's block is larger on a host than retail's 0x100 bytes: its allocations and its copy-on-write copies take its size.
for _unit, _request in (("new_2584a8/LoadEmitterFromBrx.cpp", "allocreq"), ("new_258658/LoadExploFromBrx.cpp", "allocreq"),
                        ("suv-end/PemitbEnsureSuv.cpp", "request"), ("new_258658/PemitbEnsureEmitter.cpp", "request")):
    TYPED_EDITS[_unit] = TYPED_EDITS.get(_unit, []) + [(r"%s\.cb = 0x100;" % _request, "%s.cb = (int)sizeof(EMITB);" % _request, 1)]
# The colours of a blip emitter: a pointer behind the block on a host (see include/emitter.h above).
for _unit in ("new_2584a8/LoadEmitblipColorsFromBrx.cpp", "new_258658/LoadEmitblipColors.cpp"):
    TYPED_EDITS[_unit] = TYPED_EDITS.get(_unit, []) + [(r"blip->table = table;", "emitter->pemitb->table = table;", 1)]
TYPED_EDITS["blip/ApplySpawnRecordLook.cpp"] = TYPED_EDITS.get("blip/ApplySpawnRecordLook.cpp", []) + [
    (r"record->params\.table;", "record->table;", 1),
]
# An option target that returns the address the emitter's block holds as an `int`, which cuts a host pointer to 32 bits.
TYPED_EDITS["suv-end/PemitboxEnsureSuv.cpp"] = TYPED_EDITS.get("suv-end/PemitboxEnsureSuv.cpp", []) + [
    (r"int PemitboxEnsureSuv\(", "sptr PemitboxEnsureSuv(", 1),
]
# Units with entries of the constructor list: every one has to compile, or the program stops before the game's main. Each edit below is a pointer
# retail holds in 32 bits, or a signature a whole-file unit declares two ways.
for _file, _edits in {
        "new_14d1d0/new_14d1d0_14d470.cpp": [(r"\(unsigned int\)pcm\b", "(sptr)pcm", 2)],
        "light-stepguard/RemoveLightFromSw_file.cpp": [(r"\(\(int\)pdmas->pwCur & 0xF\)", "((sptr)pdmas->pwCur & 0xF)", 1)],
        "new_1d54b8/InitRenderNodeStack_file.cpp": [
        (r"pso->grfSw = \(u32\)pgrfentry \| 0x80;", "pso->pgrfentry = (GRFENTRY *)((sptr)pgrfentry | 0x80);", 1),
    ],
        "stepguard-jsg/AddJsgContext_file.cpp": [(r"\(u32\)pseqnode\)", "(sptr)pseqnode)", 2)],
        "include/dzg.h": [(r"s32 axp;", "sptr axp;", 1), (r"s32 apso;", "sptr apso;", 1)],
        "dmas-dzg/InitDzg_file.cpp": [(r"int cxp, int axp, int cso, int apso\)", "int cxp, sptr axp, int cso, sptr apso)", 1)],
        "new_1f88d8/SolveSw_file.cpp": [
        (r"int cxp, int axp, int cso, int apso\);", "int cxp, sptr axp, int cso, sptr apso);", 1),
        (r"InitDzg\(&dzg, cxp, \(int\)axp, cso, \(int\)apso\);", "InitDzg(&dzg, cxp, (sptr)axp, cso, (sptr)apso);", 1),
    ],
        "sw/FreeSwMqList_file.cpp": [(r"(void PxpAdd\(SW \*, GEOM \*, GEOM \*, QW, QW, float, int, )int, int, XP \*\*\);", r"\1sptr, sptr, XP **);", 1)],
        "cnvo-steppipe/bevy_player_p15_binoc_default_file.cpp": [
        (r'extern "C" void FindBinocHudTask\(\);', 'struct BINOCHUD_19D948;\nextern "C" void FindBinocHudTask(BINOCHUD_19D948 *);', 1),
        (r"FindBinocHudTask\(\);\n    int previous", "FindBinocHudTask((BINOCHUD_19D948 *)phud);\n    int previous", 1),
    ],
    # the filter is a function, passed where the declaration says `void *`
        "new_1942f0/StartJmpDirectionAseg_file.cpp": [(r"(FFindJtObstruction_19B110\(pjmp, dt, )(FFilterOxa|func_0019B0A8_19B110),", r"\1(void *)\2,", 9)],
    # VU0 microprogram 0x60 (include/microprograms.h): the 4x4 product. The port's general product is vu0_services' (the matrix first, then the parent).
        "jsg/FInvertMatrix3_file.cpp": [
        (r"(FInvertMatrix__FiPfT1\(4, [34], )arg0, arg1\)", r"\1(float *)arg0, (float *)arg1)", 2),
        (r"    LoadProductFirst\(first\.row\[0\].*\n    LoadProductSecond\(.*\n    StartProduct\(\);\n    FinishProduct\(.*\n",
         "    c169AC8__ml__FRC7MATRIX4T0(&__ret, &first, &second);\n", 1),
        (r'(extern "C" MATRIX4 c11C168__ml__FRC7MATRIX4T0\()', r'extern "C" void c169AC8__ml__FRC7MATRIX4T0(MATRIX4 *, const MATRIX4 *, const MATRIX4 *);\n\1', 1),
    ],
        "alo-lo/bevy_physics_driven_22de88.cpp": [
        (r"        LoadProductFirst\(parent\.row\[0\].*\n        LoadProductSecond\(.*\n        StartProduct\(\);\n",
         "        c169AC8__ml__FRC7MATRIX4T0(&world, &pxf->mat, &parent);\n", 1),
        (r"        FinishProduct\(&world\.row\[0\].*\n", "", 1),
        (r"(/\* product of two transforms)", r'extern "C" void c169AC8__ml__FRC7MATRIX4T0(MATRIX4 *, const MATRIX4 *, const MATRIX4 *);\n\1', 1),
    ],
        "button-cd/GoalPatrol_InodeChooseTarget.cpp": [(r"(?m)^struct LM \{ float gMin; float gMax; \};\n", '#include "lm.h"\n', 1)],
        "new_167320/LoadGlobsetBndTreeFromBrx_file.cpp": [(r"(?m)^extern s32 g_2deb50;", 'extern "C" s32 g_2deb50;', 2)],
}.items():
    TYPED_EDITS[_file] = TYPED_EDITS.get(_file, []) + _edits

# A volume (an XFM with a BSP tree at 0xE0 and the mesh of its faces at 0xF0, LoadVolumeFromBrx) holds what ReadFaceTree and ReadMeshFromStream write:
# 0x18 and 0x30 bytes on a host, where retail has 0x10 and 0x18. Every class that has one takes these sizes: the volume itself, the volume button, the
# warp (which the header derives from LO with retail's bytes between), the camera's region and the tunnel.
TYPED_EDITS["new_2271f8/new_2271f8_227bb8.cpp"] = [
    (r"struct VOLUME \{[^\n]*\};\n", "", 1),
    (r"extern \"C\" QW ConvertAloPos\(void \*, VOLUME \*, QW\);\n", "", 1),
    (r"extern \"C\" int PcgtPointInCbspQuick__FP4CBSPP6VECTOR\(void \*, int, QW\);",
     'extern "C" int PcgtPointInCbspQuick__FP4CBSPP6VECTOR(void *, sptr, QW);', 1),
    (r"    void \*averts;\n\};", "    void *averts;\n    s32 cface;\n    void *afaces;\n    s32 cedge;\n    void *aedges;\n};", 1),
    (r"struct VOLUME_227BB8 : XFM \{\n    u8 bspc\[0x10\];\n    VOLUMEGEOM geom;\n    u8 unknown_0xF8\[0x18\];\n    QW center;\n    u32 radiusSquared;\n\};",
     "struct VOLUME : XFM {\n"
     "    union {\n        struct { s32 cbsp; s32 cnode; s32 cbspBound; BSP *pbsp; };\n        void *bspc[3];\n    };\n"
     "    VOLUMEGEOM geom;\n    QW center;\n    union { u32 radiusSquared; float radius; };\n};\n"
     "typedef VOLUME VOLUME_227BB8;\n"
     "typedef char check_VOLUME[(sizeof(VOLUMEGEOM) == 0x30 && __builtin_offsetof(VOLUME, geom) == sizeof(XFM) + 0x18 && sizeof(VOLUME) == sizeof(XFM) + 0x70) ? 1 : -1];\n"
     'extern "C" const int sly2_host_volume_link = (int)sizeof(VOLUME); /* the blocker, a volume and its entry in SW::dlBsp */\n\n'
     'extern "C" QW ConvertAloPos(void *, VOLUME *, QW);', 1),
    (r"preq->cb = clamped \* 12;", "preq->cb = clamped * (int)(3 * sizeof(BSP *));", 1),
    # the blocker's list: the object and the list are pointers, and the base's hooks take the object
    (r"void (AppendDlEntry|RemoveDlEntry)\(s32 \*, s32\);", r"void \1(void *, void *);", 2),
    (r"void (AddLoGrfEntry|RemoveAloHierarchy)\(\);", r"void \1(void *);", 2),
    (r"void func_00227E20\(s32 arg0\) \{\n    AddLoGrfEntry\(\);", "void func_00227E20(void *arg0) {\n    AddLoGrfEntry(arg0);", 1),
    (r"void func_00227E58\(s32 arg0\) \{\n    RemoveAloHierarchy\(\);", "void func_00227E58(void *arg0) {\n    RemoveAloHierarchy(arg0);", 1),
]
TYPED_EDITS["new_154180/NNextSensorState.cpp"] = TYPED_EDITS.get("new_154180/NNextSensorState.cpp", []) + [
    (r"struct BSP \{ u8 unknown_0x0\[0xEC\]; void \*pclip; u8 unknown_0xF0\[0x130 - 0xF0\]; BSP \*pnext; \};",
     '#include "xfm.h"\nstruct BSP { u8 unknown_0x0[sizeof(XFM) + 0x10]; void *pclip; u8 unknown_0xF0[0x58]; BSP *pnext; };', 1),
]
TYPED_EDITS["stream-chkpnt/Sw_Construct.cpp"] += [
    (r"InitDl__FP2DLi\(&this_->dlBsp, 0x130\);", "InitDl__FP2DLi(&this_->dlBsp, sly2_host_volume_link);", 1),
    (r"\A", 'extern "C" const int sly2_host_volume_link;\n', 1),
]
TYPED_EDITS["include/bspzone.h"] = [(r"u8 geom\[0x18\];", "u8 geom[0x30];", 1)]
TYPED_EDITS["include/tn.h"] = [(r"u8 geom\[0x18\];", "u8 geom[0x30];", 1)]
TYPED_EDITS["include/warp.h"] = [
    (r'#include "lo\.h"', '#include "xfm.h"', 1),
    (r"struct WARP : LO \{\n    u8 unknown_0x50\[0xEC - 0x50\];", "struct WARP : XFM {\n    u8 unknown_0xE0[0x10];", 1),
    (r"u8 unknown_0xF0\[0x130 - 0xF0\];", "u8 unknown_0xF0[0x58];", 1),
]
TYPED_EDITS["new_2271f8/PloFindSpawn_file.cpp"] = [
    (r"allocreq\.cb = cdesc << 2;", "allocreq.cb = cdesc * (int)sizeof(sptr);", 1),
]
# The volume button: its BTN follows the volume, its lists hold 8-byte pointers, and its clone passes both objects on.
TYPED_EDITS["alarm-button/FAbsorbButtonWkr_file.cpp"] = [
    (r"u8 unknown_0xE0\[0x50\];\n    /\* 0x130 \*/ BTN btn;", "u8 unknown_0xE0[0x70];\n    /* 0x130 */ BTN btn;", 1),
    (r"req\.cb = 0x100;", "req.cb = 0x40 * (int)sizeof(LO *);", 1),
    (r"void CloneXfm\(\); /\* extern \*/", "void CloneXfm(void *, void *); /* extern */", 1),
    (r"void CloneVolbtn__FP6VOLBTNT0\(VOLBTN \*button\) \{\n    CloneXfm\(\);", "void CloneVolbtn__FP6VOLBTNT0(VOLBTN *button, VOLBTN *base) {\n    CloneXfm(button, base);", 1),
    # the order of two objects by address: retail subtracts the pointers as words
    (r"s32 func_00149420\(s32 \*arg0, s32 \*arg1\) \{\n    return [^\n]*\n",
     "s32 func_00149420(s32 *arg0, s32 *arg1) {\n    sptr first = *(sptr *)arg0, second = *(sptr *)arg1;\n    return (first > second) - (first < second);\n", 1),
    (r"\(int\)pvolbtn->cploPush \* 4\);", "(int)pvolbtn->cploPush * sizeof(LO *));", 1),
    (r"g_sw\.clo \* 4\);", "g_sw.clo * sizeof(LO *));", 1),
    (r"qsort\(aplo, clo, 4, func_00149420\);", "qsort(aplo, clo, sizeof(LO *), func_00149420);", 1),
    (r"aploIn, cploIn \* 4\);", "aploIn, cploIn * sizeof(LO *));", 1),
]
# The camera sorts pointers to its regions.
TYPED_EDITS["new_14d1d0/new_14d1d0_14d470.cpp"] += [
    (r"qsort\(apregion, cpregion, 4, ", "qsort(apregion, cpregion, sizeof(BSPZONE *), ", 1),
]
# A BSP walk takes the end of the node array, or 0x7FFFFFFF for none: above every address of the console, below every one of a host, where each child then
# counted as past the end and the walk stopped at its first node. Callers pass it as an `int` or as a pointer, so its low word decides (a node is aligned:
# its address never ends in it).
BSP_NO_END = "    if ((u32)(sptr)%(end)s == 0x7FFFFFFFu)\n        %(end)s = (%(node)s *)~(uptr)0; /* host: no end */\n"
TYPED_EDITS["bsp/CloneBspc_file.cpp"] = TYPED_EDITS.get("bsp/CloneBspc_file.cpp", []) + [
    (r"(PruneBsp__FP3BSPP6VECTORfPP3BSP\(BSP \*pbsp, BSP \*pbspMax, [^\n;]*\)\n\{\n)", r"\1" + BSP_NO_END % {"end": "pbspMax", "node": "BSP"}, 1),
    (r"(bevy_physics_point_118d08\(BSP \*pbsp, BSP \*pbspMax, [^\n;]*\)\n\{\n)", r"\1" + BSP_NO_END % {"end": "pbspMax", "node": "BSP"}, 1),
]
TYPED_EDITS["bsp/PcgtPointInCbspQuick_file.cpp"] = TYPED_EDITS.get("bsp/PcgtPointInCbspQuick_file.cpp", []) + [
    (r"(PcgtPointInCbsp(?:Quick__FP4CBSPP6VECTOR)?\(CBSP \*pcbsp, CBSP \*pcbspMax, QW pos\)\n\{\n)",
     r"\1" + BSP_NO_END % {"end": "pcbspMax", "node": "CBSP"}, 2),
    # CloneBspc copies the nodes (three pointers) and moves their planes to the clone's mesh, whose faces are its second pointer
    (r"req\.cb = src->cbsp \* 12;", "req.cb = src->cbsp * (int)sizeof(BSPN);", 1),
    (r"absn \+ i \* 12\)", "absn + i * sizeof(BSPN))", 2),
    (r"void CloneBspc\(GEOM \*src, BSPC \*srcBspc, GEOM \*dst, BSPC \*dstBspc\)",
     "struct BSPCMESH { int cvert; void *avert; int cface; char *aface; int cedge; void *aedge; };\n\n"
     "void CloneBspc(GEOM *src, BSPC *srcBspc, GEOM *dst, BSPC *dstBspc)", 1),
    (r"\(char \*\)(src|dst)Bspc->pcbsp", r"((BSPCMESH *)\1Bspc)->aface", 2),
]
TYPED_EDITS["sw/FreeSwMqList_file.cpp"] += [
    (r"req\.cb = cbspMax \* 0xC;", "req.cb = cbspMax * (int)sizeof(BSP);", 1),
]


# LSG, the record of a clipped edge: retail's 0x60 bytes hold two faces (as words, or as pointers: the BSP clipper stores the planes, the obstacle's itself),
# an edge and a link. On a host they are pointers and the record 0x80 bytes, the same for every unit that has a view of its own.
TYPED_EDITS["include/lsg.h"] = [
    (r"s32 aiface\[2\];", "sptr aiface[2];", 1),
    (r"(    VEC EndNormal\(int iend\) const [^\n]*\n\};\n)",
     r"\1typedef char check_LSG[(sizeof(LSG) == 0x80 && __builtin_offsetof(LSG, aiface) == 0x50 && __builtin_offsetof(LSG, pedge) == 0x60) ? 1 : -1];\n", 1),
]
TYPED_EDITS["bsp/CloneBspc_file.cpp"] += [(r"\(s32\)(p?span(?:\.|->)ppln)", r"(sptr)\1", 3)]
TYPED_EDITS["mpeg-memcard/Obstacle_Init_file.cpp"] += [
    (r"= \(int\)pobstacle;", "= (sptr)pobstacle;", 2),
    (r"struct LSG_1BD560 \{ VECTOR pos; u8 unknown_0x10\[0x50\]; \};", "struct LSG_1BD560 { VECTOR pos; u8 unknown_0x10[0x70]; };", 1),
]
TYPED_EDITS["rog-path/ClsgClipEdgeToCg.cpp"] = [(r"= \(s32\)span\.pcgf;", "= (sptr)span.pcgf;", 1)]
TYPED_EDITS["rog-path/FClipEdgeToCg.cpp"] = [
    (r"u8 unknown_0x48\[0x78\];", "u8 unknown_0x48[0xB8];", 1),  # two records
    (r"s32 ClsgClipEdgeToCg\(s32, s32, s32, s32, ClipResult \*, s32\);", "s32 ClsgClipEdgeToCg(void *, QW, QW, s32, ClipResult *, s32);", 1),
    (r"s32 FClipEdgeToCg\(s32 arg0, s32 arg1, s32 arg2, s32 arg3\)", "s32 FClipEdgeToCg(void *arg0, QW arg1, QW arg2, s32 arg3)", 1),
]
TYPED_EDITS["clip/ClsgMergeAlsg.cpp"] = [(r"int aiface\[2\];", "sptr aiface[2];", 1), (r"u8 unknown_0x58\[0x8\];", "u8 unknown_0x58[0x18];", 1)]
TYPED_EDITS["jp/ScoreSafePoint.cpp"] = TYPED_EDITS.get("jp/ScoreSafePoint.cpp", []) + [
    (r"int aiface\[2\];", "sptr aiface[2];", 1), (r"u8 unknown_0x58\[0x60 - 0x58\];", "u8 unknown_0x58[0x18];", 1)]
TYPED_EDITS["clip/PsoHitTestLineObjects__FiP6VECTORT1iPP2SOP3LSG.cpp"] = [
    (r"struct Lsg \{ QW head\[4\]; float key; QW tail; \};", "struct Lsg { QW head[4]; float key; QW tail[3]; };", 1)]
TYPED_EDITS["splice-bif-splice-eval/RefOpHitTestObjectsImpl.cpp"] = [
    (r"struct CLIP \{ QW pos; QW normal; QW rest\[4\]; \};", "struct CLIP { QW pos; QW normal; QW rest[6]; };", 1)]
TYPED_EDITS["rip/FBounceLeaf_file.cpp"] = TYPED_EDITS.get("rip/FBounceLeaf_file.cpp", []) + [
    (r"struct LSGHIT \{ QW pos; u8 unknown_0x10\[0x50\]; \};", "struct LSGHIT { QW pos; u8 unknown_0x10[0x70]; };", 1)]
TYPED_EDITS["new_1715f0/PsenseFindNotice.cpp"] = TYPED_EDITS.get("new_1715f0/PsenseFindNotice.cpp", []) + [
    (r"struct LSG \{ QW pos; char rest\[0x50\]; \};", "struct LSG { QW pos; char rest[0x70]; };", 1)]
TYPED_EDITS["new_1c0920/ClsgClipEdgeToPathzoneObstacles.cpp"] = [(r"struct LSG \{ u8 unknown_0x0\[0x60\]; \};", "struct LSG { QW unknown_0x0[8]; };", 1)]
TYPED_EDITS["new_1c0920/FSnapPosToPathzone.cpp"] = TYPED_EDITS.get("new_1c0920/FSnapPosToPathzone.cpp", []) + [
    (r"struct LSG \{ QW pos1; QW pos2; u8 unknown_0x20\[0x40\]; \};", "struct LSG { QW pos1; QW pos2; u8 unknown_0x20[0x60]; };", 1)]
TYPED_EDITS["stephide/MatchJtXmgRail__FP2JTP3XMGP6ACTADJ.cpp"] = TYPED_EDITS.get("stephide/MatchJtXmgRail__FP2JTP3XMGP6ACTADJ.cpp", []) + [
    (r"(QW posClip;\n    u8 unknown_0x20)\[0x40\];", r"\1[0x60];", 1)]
TYPED_EDITS["new_154180/NNextSensorState.cpp"] += [(r"struct CLIPEDGE \{ char data\[0x180\]; \};", "struct CLIPEDGE { QW data[4 * 8]; };", 1)]
TYPED_EDITS["new_14cdb0/ClsgClipEdgeToObjects.cpp"] = [(r"clsg \* 0x60;", "clsg * 0x80;", 1)]
# The camera's interval search strides over the records, and over a shape's tree, by retail's sizes; its view of a shape is GEOM (geom.h).
TYPED_EDITS["new_14d1d0/new_14d1d0_14d470.cpp"] += [
    (r"#include \"geom\.h\"\n", '#include "geom.h"\n#include "lsg.h"\n', 1),
    (r"struct SOBSP \{ char pad\[0x70\]; int count; char \*first; \};", "struct SOBSP { char pad[__builtin_offsetof(GEOM, bsp) + 8]; int count; char *first; };", 1),
    (r"char lsg\[0x1800\];", "char lsg[0x40 * sizeof(LSG)] __attribute__((aligned(16)));", 1),
    (r"pso->count \* 12,", "pso->count * (int)(3 * sizeof(void *)),", 1),
    (r"lsg \+ clsg \* 0x60", "lsg + clsg * sizeof(LSG)", 2),
    (r"\(ilsg - 1\) \* 0x60 \+ 0x44\)", "(ilsg - 1) * sizeof(LSG) + 0x44)", 1),
    (r"ilsg \* 0x60 \+ 0x40\)", "ilsg * sizeof(LSG) + 0x40)", 1),
]
TYPED_EDITS["sw/FreeSwMqList_file.cpp"] += [
    (r"/\* 0x4C \*/ s32 aiface\[2\];", "/* 0x4C */ sptr aiface[2];", 1),
    (r"int iface = alsg\[0\]\.aiface\[0\];", "sptr iface = alsg[0].aiface[0];", 1),
    (r"int cookie = 0;", "sptr cookie = 0;", 1),
    # a face as the search sees it (geom.h's GEOMSURF: two edge pointers between the plane and the marks), and the same record as LSG
    (r"(struct EMBEDFACE\n\{\n    /\* 0x00 \*/ QW plane;\n    u8 unknown_0x10)\[0x8\];", r"\1[0x10];", 1),
    (r"(    /\* 0x00 \*/ QW apos\[2\];\n    u8 unknown_0x20)\[0x30\];(\n    /\* 0x50 \*/ EMBEDFACE \*pface;)", r"\1[0x38];\2", 1),
    (r"\};\n\n(/\* the edge EMBEDLSG::aipos starts)",
     r"};\ntypedef char check_EMBEDLSG[(sizeof(EMBEDLSG) == 0x80 && __builtin_offsetof(EMBEDLSG, pface) == 0x58 && sizeof(CATEGORYLSG) == 0x80\n"
     r"    && sizeof(EMBEDFACE) == sizeof(GEOMSURF) && __builtin_offsetof(EMBEDFACE, grf) == 0x20) ? 1 : -1];\n\n\1", 1),
]
TYPED_EDITS["new_204250/AddStepCustomXps.cpp"] = TYPED_EDITS.get("new_204250/AddStepCustomXps.cpp", []) + [
    (r"bevy_physics_motor_2048c8\(STEP \*, QW, GEOM \*, int\);", "bevy_physics_motor_2048c8(STEP *, QW, GEOM *, GEOMSURF *);", 1),
    (r"pgeomOther, lsg\.aiface\[0\]\)", "pgeomOther, lsg.apsurf[0])", 1),
]
# The shape's clipper: the records' address was an `int`, the shape a view at retail's offsets.
TYPED_EDITS["new_14bff8/ClsgClipEdgeToObject.cpp"] = [
    (r"struct Obj \{ [^\n]*\};\n", '#include "geom.h"\ntypedef GEOM Obj;\n', 1),
    (r"ClsgClipEdgeToObjectPruned\(Obj \*, int, QW, QW, int, int\);", "ClsgClipEdgeToObjectPruned(Obj *, void *, QW, QW, int, void *);", 1),
    (r"int c, int d\)", "int c, void *d)", 1),
    (r"self->pruned", "self->bsp.absp", 1),
]
TYPED_EDITS["clip/ClsgClipEdgeToObjectPruned.cpp"] = [
    (r"struct Xf_14C6D8 \{[^\n]*\};\nstruct So_14C6D8 \{[^\n]*\};\n", '#include "geom.h"\ntypedef GEOM So_14C6D8;\n', 1),
    (r"QW, QW, int, int\);", "QW, QW, int, void *);", 2),
    (r"int clsgMax, int alsg\)", "int clsgMax, void *alsg)", 1),
    (r"pso->pxf->pos, pso->sRadius", "pso->pxf->matWorld.row[3], pso->radius", 1),
]
# Lists of pointers moved by retail's 4 bytes an entry.
TYPED_EDITS["path/SimplifyApcgvNeighbor__FP4CBSPPiPP3CGV.cpp"] = [(r"ckept \* 4\);", "ckept * sizeof(CGV *));", 1)]
TYPED_EDITS["rwm-steprun/RemoveAlertGuard.c"] = [(r"cMoved \* 4\);", "cMoved * sizeof(struct STEPGUARD *));", 1)]
TYPED_EDITS["new_1569b8/SpawnSwHitFx_file.cpp"] += [
    (r"\(psensor->chitfx - ihitfx\) \* 4 - 4\);", "(psensor->chitfx - ihitfx - 1) * sizeof(HITFX *));", 1),
]
# The record of a limb's transform (IKLIMB, binoc_joy_186610.cpp) starts with four pointers.
TYPED_EDITS["so/CSo_Clone.cpp"] = [(r"PvAllocSwCopy\(0xE0, ", "PvAllocSwCopy(0xE0 + 4 * ((int)sizeof(void *) - 4), ", 1)]

# Matrix functions called with a transform or an object as a 32-bit integer.
TYPED_EDITS["vec-alo/BuildXfAngularRateMatrix.cpp"] = [(r"\bint arg([12])", r"sptr arg\1", 4)]
TYPED_EDITS["jsg/FInvertMatrix3_file.cpp"] = TYPED_EDITS.get("jsg/FInvertMatrix3_file.cpp", []) + [
    (r"MATRIX4_11C3D0 InvertMatrix4Affine\(int\);\nvoid __ml__FRC7MATRIX4T0\(MATRIX4_11C3D0 \*, int, MATRIX4_11C3D0 \*\);",
     'MATRIX4_11C3D0 InvertMatrix4Affine(sptr);\nvoid __ml__FRC7MATRIX4T0(MATRIX4 *, const MATRIX4 *, const MATRIX4 *);', 1),
    (r"void CalculateDmat4\(int arg0, int arg1, ", "void CalculateDmat4(sptr arg0, sptr arg1, ", 1),
    (r"__ml__FRC7MATRIX4T0\(&product, arg1, &inverse\);",
     "__ml__FRC7MATRIX4T0((MATRIX4 *)&product, (const MATRIX4 *)arg1, (const MATRIX4 *)&inverse);", 1),
]
TYPED_EDITS["splice-bif-splice-eval/RefOpConvertObjectMatrix.cpp"] = [
    (r"MATRIX4 ConvertAloMat\(int, int, ", "MATRIX4 ConvertAloMat(void *, void *, ", 1),
    (r"aref\[([01])\]\.m_tag\.m_n\b", r"aref[\1].m_tag.m_pmatrix", 2),
]
TYPED_EDITS["light-stepguard/light_stepguard_1a53e0.cpp"] = TYPED_EDITS.get("light-stepguard/light_stepguard_1a53e0.cpp", []) + [
    (r"\bInvertMatrix4Affine_1A71B0\b", "InvertMatrix4AffineByValue", 2)]
# The matrix is the fourth argument of the caller (RefCallXfRefSetGoalEulerWorld), handed on in its register.
TYPED_EDITS["so-sm/so_sm_1f77c0.cpp"] = TYPED_EDITS.get("so-sm/so_sm_1f77c0.cpp", []) + [
    (r"ROWS3 ConvertXfMat\(int, XF \*\);", "ROWS3 ConvertXfMat(int, XF *, const void *);", 1),
    (r"void XfRef_SetGoalEulerWorld\(XFREF \*obj, int a, int b\)", "void XfRef_SetGoalEulerWorld(XFREF *obj, int a, int b, const void *rows)", 1),
    (r"ConvertXfMat\(0, obj->xf->pxfParent\);", "ConvertXfMat(0, obj->xf->pxfParent, rows);", 1),
]

# Words of the player that hold an address: what holds the player (0x108C), the animation a gadget starts and the handle of the one it plays, which the
# animation functions write through; the four sources of the gadget's animation in the players' own classes.
TYPED_EDITS["include/jt.h"] = TYPED_EDITS.get("include/jt.h", []) + [(r"\bs32 (field_0x(?:108C|130C|1310);)", r"sptr \1", 3)]
TYPED_EDITS["include/murray.h"] = TYPED_EDITS.get("include/murray.h", []) + [(r"\bs32 (field_0x1AC4;)", r"sptr \1", 1)]
TYPED_EDITS["include/bentley.h"] = TYPED_EDITS.get("include/bentley.h", []) + [(r"\bs32 (field_0x1874;)", r"sptr \1", 1)]
TYPED_EDITS["jt-alo/bevy_player_input_from_pad_cm.cpp"] = TYPED_EDITS.get("jt-alo/bevy_player_input_from_pad_cm.cpp", []) + [
    (r"\(char \*\)psly \+ 0x1310\b", "(char *)&psly->field_0x1310", 1), (r"int FAsegaGone\(int\);", "int FAsegaGone(sptr);", 1)]

# The region link of an object (LINK, link.h): two pointers before the sweep query (retail 0x20) and the entry in the path zone's list (retail 0x60),
# which is 0x18, 0x2C and 0x70 bytes in on a host. Several sources declare the part they read.
TYPED_EDITS["include/link.h"] = [
    (r"    u8 unknown_0x14\[0x5C\];\n\};",
     "    u8 unknown_0x14[0xC];\n    u8 query[0x40];                /* retail 0x20: a PATHQUERY */\n    struct { void *next, *prev; } dle; /* retail 0x60: the entry in PATHZONE::dlItem */\n"
     "    u8 unknown_0x68[8];\n};\n"
     "typedef char check_LINK_host_layout[(__builtin_offsetof(LINK, zone) == 0x18 && __builtin_offsetof(LINK, query) == 0x2C && __builtin_offsetof(LINK, dle) == 0x70) ? 1 : -1];", 1),
]
TYPED_EDITS["path/InitPathzone.cpp"] = TYPED_EDITS.get("path/InitPathzone.cpp", []) + [
    (r'#include "pathzone\.h"\n', '#include "pathzone.h"\n#include "link.h"\n', 1),
    (r"&ppathzone->dlItem, 0x60\)", "&ppathzone->dlItem, __builtin_offsetof(LINK, dle))", 1)]
TYPED_EDITS["so-sm/so_sm_1f77c0.cpp"] += [(r"req\.cb = 0x70;(?=[^}]*?LINK \*plink)", "req.cb = sizeof(LINK);", 1)]
TYPED_EDITS["so-po/SetSoPathzone.cpp"] = [(r"struct LINK \{ u8 unknown_0x0\[0x10\];", "struct LINK { u8 unknown_0x0[0x18];", 1)]
TYPED_EDITS["so-po/UpdateSoPathzone.c"] = [
    (r"QW PosLoWorld\(\);", "QW PosLoWorld(void *);", 1), (r"s32 PpathzoneFindPos\(", "void *PpathzoneFindPos(", 1),
    (r"void SetSoPathzone\(s32, s32\);", "void SetSoPathzone(void *, void *);", 1), (r"void UpdateSoPathzone\(s32 arg0\)", "void UpdateSoPathzone(void *arg0)", 1),
    (r"PosLoWorld\(\), 1", "PosLoWorld(arg0), 1", 1)]
TYPED_EDITS["sm-so/AddSoLoHierarchy.cpp"] = TYPED_EDITS.get("sm-so/AddSoLoHierarchy.cpp", []) + [
    (r"void SetSoPathzone\(SO \*, int\);", "void SetSoPathzone(SO *, void *);", 1), (r"int PpathzoneFindPos\(QW, int\);", "void *PpathzoneFindPos(QW, int);", 1)]
TYPED_EDITS["sm-so/RemoveSoLoHierarchy.cpp"] = TYPED_EDITS.get("sm-so/RemoveSoLoHierarchy.cpp", []) + [
    (r"void SetSoPathzone\(SO \*, int\);", "void SetSoPathzone(SO *, void *);", 1)]
TYPED_EDITS["new_1c90d0/MakeCloneId_file.cpp"] = TYPED_EDITS.get("new_1c90d0/MakeCloneId_file.cpp", []) + [
    (r"void func_001F37C8_1CB5D0\(void \*, int\);", "void func_001F37C8_1CB5D0(void *, void *);", 1)]
TYPED_EDITS["new_17dd70/GoalFlee_PickFleePoint.cpp"] = TYPED_EDITS.get("new_17dd70/GoalFlee_PickFleePoint.cpp", []) + [
    (r"struct LINK \{ u8 unknown_0x0\[0x10\];", "struct LINK { u8 unknown_0x0[0x18];", 1)]
TYPED_EDITS["new_144b58/GoalPartnerFollow_FShouldWarp.cpp"] = TYPED_EDITS.get("new_144b58/GoalPartnerFollow_FShouldWarp.cpp", []) + [
    (r"struct Link \{ u8 unknown_0x0\[0x10\];", "struct Link { u8 unknown_0x0[0x18];", 1)]
TYPED_EDITS["new_144b58/GoalPartnerFollow_PpathzoneTarget.cpp"] = TYPED_EDITS.get("new_144b58/GoalPartnerFollow_PpathzoneTarget.cpp", []) + [
    (r"(struct LINK \{[^\n]*\n    u8 unknown_0x0\[)0x10\]", r"\g<1>0x18]", 1)]
TYPED_EDITS["new_1715f0/GoalFollowCrv_Update.cpp"] = TYPED_EDITS.get("new_1715f0/GoalFollowCrv_Update.cpp", []) + [
    (r"(struct LINK \{\n    u8 unknown_0x0\[)0x10\];\n(    /\* 0x10 \*/ )s32 id;", r"\g<1>0x18];\n\2sptr id;", 1),
    (r"unsigned func_001BD718\(QW, int, ", "unsigned func_001BD718(QW, sptr, ", 1), (r"\b(?:int|s32) id = 0;", "sptr id = 0;", 1)]
TYPED_EDITS["new_1715f0/GoalFollowCrv_Steer.cpp"] = TYPED_EDITS.get("new_1715f0/GoalFollowCrv_Steer.cpp", []) + [
    (r"\*\(LINKENTRY \*\*\)&unknown_0x14\[0x4C\]", "(LINKENTRY *)dle.next", 1)]
TYPED_EDITS["unsorted/GetSoPathzone.cpp"] = TYPED_EDITS.get("unsorted/GetSoPathzone.cpp", []) + [
    (r"u8 unknown_0x0\[0x10\];\n    s32 field_0x10;", "u8 unknown_0x0[0x18];\n    sptr field_0x10;", 1),
    (r'extern "C" s32 func_00259B18', 'extern "C" sptr func_00259B18', 1), (r"s32 result = 0;", "sptr result = 0;", 1)]
TYPED_EDITS["mpeg-memcard/UpdateMurray.cpp"] = TYPED_EDITS.get("mpeg-memcard/UpdateMurray.cpp", []) + [(r"int FAsegaGone\(int\);", "int FAsegaGone(sptr);", 1)]
TYPED_EDITS["new_17dd70/SoHit_FAnimDone.cpp"] = TYPED_EDITS.get("new_17dd70/SoHit_FAnimDone.cpp", []) + [(r"s32 FAsegaGone\(s32\);", "s32 FAsegaGone(sptr);", 1)]

# Murray's jumper is the last thing in a part the class keeps as bytes: a host's is 0xA0 bytes, not 0x70.
TYPED_EDITS["include/murray.h"] += [(r"u8 part1850\[0xB8\];", "u8 part1850[0xB8 + 0x40];", 1)]
# The jumper of a guard or of Murray is an object of its own: its table at the host's place, its state where JUMPER has it.
TYPED_EDITS["steprun-stream/InitJumper.cpp"] = [
    (r"a->vt=g_vtableJumper; a->f10=-1; a->f0=0; a->f4=0;",
     "sly2_host_set_vptr_sized(a, (void *const *)g_vtableJumper, 16); ((JUMPER *)a)->state = -1;", 1),
    (r"extern char g_vtableJumper\[\];", 'extern char g_vtableJumper[];\nextern "C" void sly2_host_set_vptr_sized(void *, void *const *, int);', 1),
    (r"\A", '#include "sly2.h"\n#include "guard.h"\n', 1),
]

# A guard's animation references: three arrays of ANIMREF inside STEPGUARD, which some sources reach by retail's offsets and as four words an entry.
GUARD_HEADERS = '#include "sly2.h"\n#include "stepguard.h"\n'
TYPED_EDITS["step-rwm/ResetGuardAnimrefArrays.c"] = [
    (r'#include "m2c_macros.h"', '#include "guardview.h"', 1),
    (r"void ResetAnimrefArray\(\);[^\n]*", "void ResetAnimrefArray(struct STEPGUARDVIEW *, struct ANIMREF *);", 1),
    (r"ResetGuardAnimrefArrays\(s32 arg0\)", "ResetGuardAnimrefArrays(struct STEPGUARDVIEW *arg0)", 1),
    (r"arg0 \+ 0xC10", "arg0->aarefC", 1), (r"arg0 \+ 0x8D0", "arg0->aarefA", 1), (r"arg0 \+ 0xA70", "arg0->aarefB", 1)]
for guard_source in ("ResetAnimrefArray", "BindAnimrefArray"):
    TYPED_EDITS["step-rwm/%s.cpp" % guard_source] = [
        (r"struct Animref \{[^}]*\};", '#include "sly2.h"\n#include "guard.h"\ntypedef ANIMREF Animref;', 1)]
TYPED_EDITS["step-rwm/CloneAnimrefArray.cpp"] = [
    (r"struct Animref \{ int pad\[4\]; \};", '#include "sly2.h"\n#include "guard.h"\ntypedef ANIMREF Animref;', 1)]
TYPED_EDITS["step-rwm/SetGuardAnimrefs.cpp"] = [
    (r"struct ANIMREF \{[^}]*\};", '#include "sly2.h"\n#include "guard.h"', 1), (r"aanimref->n = n;", "aanimref->grf = n;", 1)]
# The block of a jump animation holds a pointer, and the set of direction animations starts with one: both are copied and cleared by retail's sizes.
TYPED_EDITS["step-rwm/CloneAnimref.cpp"] = [
    (r"struct ANIMREF \{[^}]*\};", '#include "guard.h"', 1),
    (r"PvAllocJumpAnim\(0x40\); CopyAb\(n, p->pdata, 0x40\)", "PvAllocJumpAnim(sizeof(JUMPANIM)); CopyAb(n, p->pdata, sizeof(JUMPANIM))", 1)]
TYPED_EDITS["stream-chkpnt/Sw_Construct.cpp"] = TYPED_EDITS.get("stream-chkpnt/Sw_Construct.cpp", []) + [
    (r"(&this_->field_0x4648, )0x40", r"\1sizeof(JUMPANIM)", 1), (r"\A", '#include "sly2.h"\n#include "guard.h"\n', 1)]
TYPED_EDITS["steprun-stream/StartJumpAnim.c"] = [(r"memset\(pjumper, 0, 0x70\)", "memset(pjumper, 0, sizeof *pjumper)", 2)]
TYPED_EDITS["steprun-stream/CancelJumper.cpp"] = [
    (r"\A", '#include "sly2.h"\n#include "guard.h"\n', 1), (r"arg0 \+ 0x38", "&((JUMPER *)arg0)->pasega", 1)]
TYPED_EDITS["steprun-stream/LoadJumpAnim.cpp"] = [
    (r'#include "types.h"', '#include "sly2.h"\n#include "guard.h"\n#include "asega.h"', 1),
    (r"char \*PchnFindAseg\(int, int, int, int\);", "ASEGCHN *PchnFindAseg(void *, void *, int, int);", 1),
    (r"PeaFindAsegLabel\(int, int\);", "PeaFindAsegLabel(void *, int);", 1),
    (r"int PloFindSwObject_thunk\(void \*, int, int, int\);", "void *PloFindSwObject_thunk(void *, int, int, void *);", 1),
    (r"void LoadJumpAnim\(char \*arg0, int arg1\)", "void LoadJumpAnim(JUMPANIM *arg0, void *arg1)", 1),
    (r"\*\(int \*\)arg0\b", "arg0->field_0x0", 1), (r"\*\(int \*\)\(arg0 \+ 0x30\)", "*(int *)arg0->unknown_0x30", 2), (r"\*\(int \*\)\(arg0 \+ 4\)", "arg0->pobject", 6),
    (r"\*\(float \*\)\(arg0 \+ 8\)", "*(float *)arg0->unknown_0x8", 3), (r"\*\(float \*\)\(arg0 \+ 0xC\)", "arg0->tSeek2", 1),
    (r"\*\(float \*\)\(arg0 \+ 0x10\)", "arg0->tSeek3", 3), (r"\*\(float \*\)\(arg0 \+ 0x18\)", "arg0->dtMin", 1), (r"\*\(float \*\)\(arg0 \+ 0x14\)", "arg0->dtFlight", 1),
    (r"StoreLaneXWord\(arg0 \+ 0x1C, ", "StoreLaneXWord(&arg0->distance, ", 1),
    (r"char \*tail = arg0 \+ 0x20;", "char *tail = (char *)&arg0->vGravity;", 1), (r"\*\(int \*\)\(arg0 \+ 0x20\) = 0;", "*(int *)tail = 0;", 1),
    (r"char \*aseg = ", "ASEGCHN *aseg = ", 1), (r"\s*OBJ_20BD88 \*obj[23]? = \*\(OBJ_20BD88 \*\*\)\(aseg \+ 4\);", "", 3),
    (r"obj[23]?->vt->fn\(\(char \*\)obj[23]? \+ obj[23]?->vt->delta, sp( \+ 0x[12]0)?, 0, ([^;]*?), 1\.0f\);",
     r"aseg->panim->GetValues(\2, 1.0f, (float *)(sp\1), 0);", 3)]
# A direction animation: a BASIC at a host's sizes (port/sly2/host/include/sly2_host_diranim.h).
TYPED_EDITS["include/stepguard.h"] = TYPED_EDITS.get("include/stepguard.h", []) + [(r"u8 diranim\[0x40\];", "u8 diranim[0x80];", 1)]
TYPED_EDITS["steprun-stream/StartDirAnim.cpp"] = [
    (r"(?s)struct DIRANIM \{.*?\n\};", '#include "sly2_host_diranim.h"\nextern "C" void sly2_host_set_vptr_sized(void *, void *const *, int);', 1),
    (r"(?s)struct DIRANIMS \{.*?\n\};", "struct DIRANIMS;", 1),
    (r"memset\(pdiranim, 0, 0x40\)", "memset((void *)pdiranim, 0, sizeof *pdiranim)", 2),
    (r"pdiranim->pdiranims = pdiranims;", "pdiranim->achoice = (DIRCHOICE *)pdiranims;", 1), (r"pdiranim->palo = palo;", "pdiranim->proot = palo;", 1),
    (r"pdiranim->pvtable = g_vtableDirAnim;", "sly2_host_set_vptr_sized(pdiranim, (void *const *)g_vtableDirAnim, 16);", 1),
    (r"    pdiranim->field_0x[04] = 0;\n", "", 2), (r"pdiranims->paseg, palo, grfapl, &pdiranim->pasega", "pdiranim->achoice[1].paseg, palo, grfapl, &pdiranim->phandle", 1),
    (r"SubscribeLoObject\(pdiranim->pasega, ", "SubscribeLoObject(pdiranim->phandle, ", 1),
    (r"pdiranim->ppasegCurrent = &pdiranims->paseg;", "pdiranim->pchoice = &pdiranim->achoice[1];", 1)]
TYPED_EDITS["steprun-stream/LoadDirAnimSet.cpp"] = [(r"\(int\)entry->paseg", "(int)(sptr)entry->paseg", 1)]
TYPED_EDITS["step-rwm/ApplyAnimrefMotion.cpp"] = TYPED_EDITS.get("step-rwm/ApplyAnimrefMotion.cpp", []) + [
    (r"struct AnimrefObjectInstance \{[^}]*\};", '#include "sma.h"\ntypedef SMA AnimrefObjectInstance;', 1),
    (r"struct AnimrefDirectionInstance \{[^}]*\};", '#include "sly2_host_diranim.h"', 1),
    (r"\(\(AnimrefDirectionInstance \*\)ref->pinst\)->vel", "((DIRANIM *)ref->pinst)->direction", 1)]
# The animation a reference plays, and the events it sends: message 9 carries the animation, a time and the event's value, each a pointer's width on a host.
ANIMATION_OF_REFERENCE = "step-rwm/PasegaFromAnimref.cpp"
TYPED_EDITS[ANIMATION_OF_REFERENCE] = [
    (r"struct OBJHOLDER \{[^}]*\};\nstruct OBJREF \{[^}]*\};", '#include "sly2.h"\n#include "guard.h"\n#include "sma.h"\n#include "sly2_host_diranim.h"\ntypedef ANIMREF OBJREF;', 1),
    (r"return \(char \*\)pref->pholder;", "return (char *)pref->pinst;", 1), (r"pref->pholder->field_0x30", "(char *)((SMA *)pref->pinst)->pasega", 1),
    (r"pref->pholder->field_0x38", "(char *)((JUMPER *)pref->pinst)->pasega", 1), (r"pref->pholder->field_0x24", "(char *)((DIRANIM *)pref->pinst)->phandle", 1)]
TYPED_EDITS["new_1715f0/GoalAnim_FHandleMessage.cpp"] = [
    (r"s32 sender; ", "sptr sender;", 1), (r"f32 arg;  ", "f32 arg; u8 host_pad[4];", 1), (r"s32 event;  ", "sptr event;", 1),
    # the vtable by hand is retail's; the virtual function is the same slot
    (r"(?s)                    VT \*vtable = .*?\n", "", 1), (r"                    char \*self = [^\n]*\n                    void \(\*fn\)[^\n]*\n", "", 1),
    (r"fn\(self, world\);", "pguard->Slot35(world);", 1)]
# The guard's fall check and damage watch start with a pointer: retail's 0x10 and 0x14 bytes do not hold them.
TYPED_EDITS["step-rwm/PostGuardLoad.cpp"] = TYPED_EDITS.get("step-rwm/PostGuardLoad.cpp", []) + [
    (r"__builtin_new\(0x10\)", "__builtin_new(sizeof(FALLCHECK))", 1), (r"__builtin_new\(0x14\)", "__builtin_new(sizeof(GUARDDAMAGE))", 1)]
TYPED_EDITS["steprun-stream/InitFallCheck.cpp"] = [
    (r"(?s)\Avoid InitFallCheck\(void\* a0, int a1\)\n\{.*\}",
     '#include "sly2.h"\n#include "guard.h"\nvoid InitFallCheck(void *pv, void *pguard)\n{\n    FALLCHECK *pfallcheck = (FALLCHECK *)pv;\n'
     "    pfallcheck->pguard = (STEPGUARD *)pguard;\n    pfallcheck->state = -1;\n    pfallcheck->fEnabled = 1;\n}", 1)]
TYPED_EDITS["steprun-stream/ResetFallCheck.cpp"] = [
    (r"struct Guard \{[^}]*\};", '#include "sly2.h"\n#include "guard.h"\ntypedef FALLCHECK Guard;', 1),
    (r"guard->unk0x4", "guard->state", 1), (r"guard->unk0xC", "guard->fEnabled", 1)]
TYPED_EDITS["sdk/fun_0024c670.cpp"] = TYPED_EDITS.get("sdk/fun_0024c670.cpp", []) + [
    (r"int \(\*handler\)\(int\), int next", "int (*handler)(__INTPTR_TYPE__), int next", 1)]

# Local views of a script value, a tag and a payload in two words: a host's CRef holds its payload at 8. A payload read or written as a number stays a
# word there; one that is an address, or is only copied, is as wide as a pointer.
SCRIPT_WORD = "__attribute__((aligned(8)))"
SCRIPT_CELL = [(r"(struct \w+ \{ int tagk?; )int (n|value);", r"\1__INTPTR_TYPE__ \2;", 1)]
for script_cell_file in ("RefOpFindCameraObject", "RefOpHitTestObjects", "RefOpHitTestObjectsFirst"):
    TYPED_EDITS["splice-bif-splice-eval/%s.cpp" % script_cell_file] = SCRIPT_CELL
TYPED_EDITS["splice-bif-splice-eval/RefOpIsPukAcquired.cpp"] = [(r"s32 tag; s32 value;", "s32 tag; %s s32 value;" % SCRIPT_WORD, 1)]
TYPED_EDITS["splice-bif-splice-eval/RefOpSetPukAcquired.cpp"] = [
    (r"s32 value; s32 field_0x8; s32 field_0xC;", "{0} s32 value; {0} s32 field_0x8; {0} s32 field_0xC;".format(SCRIPT_WORD), 1)]
TYPED_EDITS["splice-bif-splice-eval/RefOpStartSound.cpp"] = [
    (r"s32 value; s32 field_0x8; s32 field_0xC;", "{0} s32 value; {0} s32 field_0x8; {0} void *field_0xC;".format(SCRIPT_WORD), 1),
    (r"SetEmitterUnpositioned\(void \*, s32\);", "SetEmitterUnpositioned(void *, void *);", 1),
    (r"s32 argument;", "void *argument;", 1),
]
TYPED_EDITS["unsorted/fun_00123668.cpp"] = [(r"(s32 tag; )([sf]32 value;)", r"\1%s \2" % SCRIPT_WORD, 2)]
TYPED_EDITS["unsorted/RefOpCurrentTime.c"] = [(r"(s32 tag; )(f32 value;)", r"\1%s \2" % SCRIPT_WORD, 1)]
for script_cell_file in ("emitter-font/UpdateEpsel.cpp", "emitter-font/IrowLastEpselReplay.cpp", "new_161458/bevy_game_app_job_level_loaded.cpp"):
    TYPED_EDITS[script_cell_file] = TYPED_EDITS.get(script_cell_file, []) + [
        (r"(struct \w+ \{ int \w+; )(union \{ float g; int n; \};)", r"\1%s \2" % SCRIPT_WORD, 1)]
TYPED_EDITS["lo/OnLoAdd_file.cpp"] = TYPED_EDITS.get("lo/OnLoAdd_file.cpp", []) + [
    (r"(struct EnsureOption(?:Bool|IntArgs|Arg)_\w+ \{\n\s+(?:int|s32) \w+;\n\s+)((?:int|s32|float) value;)", r"\1%s \2" % SCRIPT_WORD, 3),
    (r"(struct CRef_132D88 \{ int tagk; )(int value;)", r"\1%s \2" % SCRIPT_WORD, 1),
    (r"(struct CRef_1331F8 \{ int tagk; )int n;", r"\1__INTPTR_TYPE__ n;", 1),
]
# A call's procedure, method or list comes out of the value that names it; only a builtin's number is a word.
TYPED_EDITS["splice-eval-splice-frame/RefEvalApply.cpp"] = [
    (r"    int tagk;\n    int n;\n", "    int tagk;\n    __INTPTR_TYPE__ n;\n", 1),
    (r"g_arefopEntry\[kind\.n\]", "g_arefopEntry[(int)kind.n]", 1),
    (r"struct CALLEE \{ int pad0; int pad4; int data; CRef \(\*fn\)\(int, int, CRef \*\); int count; \};",
     "struct CALLEE { int pad0; int pad4; void *data; CRef (*fn)(void *, int, CRef *); int count; };", 1),
]
# RefSetArgsFromSplice and SetSaveValueByName (save values) take a variable number of arguments, which a host passes in another place than named ones: their
# callers in the by-address form call them as they are defined.
TYPED_EDITS["unsorted/fun_00100228.cpp"] = [
    (r'(?s)#include "sly2\.h"\n.*\Z', """#include "sly2.h"
#include "cref.h"
#include "refsplice.h"
extern "C" {
int FIsBasicDerivedFrom(void *, int);
void SetScriptValueBool(CRef *, int);
CRef RefCallFIsBasicDerivedFrom(void *object, int count, CRef *arguments)
{
    int kind = 7;
    int classId;
    RefSetArgsFromSplice(1, arguments, &kind, &classId);
    CRef result;
    result.m_tagk = TAGK_Nil;
    SetScriptValueBool(&result, FIsBasicDerivedFrom(object, classId) != 0);
    return result;
}
}
""", 1)]
for script_cell_file in ("RestartAtTask",):
    TYPED_EDITS["sensor-geom/%s.cpp" % script_cell_file] = TYPED_EDITS.get("sensor-geom/%s.cpp" % script_cell_file, []) + [
        (r"(struct CRefX \{ int tagk; )int n;", r"\1__INTPTR_TYPE__ n;", 1),
        (r"void SetSaveValueByName\(CRefX \*, CRefX \*, const char \*, int\);", "CRefX SetSaveValueByName(const CRefX &, const char *, ...);", 1),
        (r"        CRefX result;\n", "", 1),
        (r"SetSaveValueByName\(&result, &arg, RO_002A5238, 0\);", "CRefX result = SetSaveValueByName(arg, RO_002A5238, (const char *)0);", 1),
    ]
# The coercions copy a value that already has the right kind: retail leaves the two addresses in their registers.
for script_cell_file in ("CRef_RefCoerceS32.cpp",):
    TYPED_EDITS["splice-ref-splice-sidebag/" + script_cell_file] = [
        (r"void \*CopyScriptValue\(\);", "void *CopyScriptValue(struct CRef *, struct CRef *);", 1),
        (r"        CopyScriptValue\(\);", "        CopyScriptValue(result, source);", 1),
    ]

# The interpreter's nodes seen through views with retail's offsets: a host's CPair, VARB and CProc hold their value at 8 or 16 and their pointers whole.
TYPED_EDITS["new_127e90/PpairClone_file.cpp"] = TYPED_EDITS.get("new_127e90/PpairClone_file.cpp", []) + [
    (r"(struct Pair \{ int cref; int pad4; )char ref\[8\];", r"\1char ref[2 * sizeof(void *)];", 1)]
TYPED_EDITS["new_127e90/PprocClone_file.cpp"] = TYPED_EDITS.get("new_127e90/PprocClone_file.cpp", []) + [
    (r"int frame; int pad0xC; int pad0x10; int params; int body;", "Frame *frame; int pad0xC; int pad0x10; void *params; void *body;", 1),
    (r"struct Proc \{", "struct Frame;\nstruct Proc {", 1),
    (r"void PairHandle_Assign\(void \*h, int p\);", "void PairHandle_Assign(void *h, void *p);", 1),
]
TYPED_EDITS["splice-ref-splice-sidebag/CRef_RefClone.cpp"] = TYPED_EDITS.get("splice-ref-splice-sidebag/CRef_RefClone.cpp", []) + [
    (r"\(void \*\)ref->m_tag\.m_n", "(void *)ref->m_tag.m_pbasic", 8)]
TYPED_EDITS["splice-bif/ScheduleScriptCall.cpp"] = TYPED_EDITS.get("splice-bif/ScheduleScriptCall.cpp", []) + [
    (r"\(void \*\)arguments\[1\]\.m_tag\.m_n", "(void *)arguments[1].m_tag.m_pproc", 1)]
TYPED_EDITS["splice-bif-splice-eval/RefEvalSymbol.cpp"] = [(r"u8 unknown_0x0\[0xC\]; unsigned symid;", "u8 unknown_0x0[0x10]; unsigned symid;", 1)]
TYPED_EDITS["splice-eval-splice-frame/RefEvalProcBody.cpp"] = [(r"u8 unknown_0x0\[0x18\]; CPair \*code;", "u8 unknown_0x0[0x20]; CPair *code;", 1)]
TYPED_EDITS["splice-eval-splice-frame/bevy_splice_frame_set_parent_file.cpp"] = TYPED_EDITS.get(
    "splice-eval-splice-frame/bevy_splice_frame_set_parent_file.cpp", []) + [
    (r"    char cframeptr\[1\];", "    __attribute__((aligned(8))) char cframeptr[8];", 1),
    (r"void CFramePtr_Assign\(void \*\);", "void CFramePtr_Assign(void *, void *);", 1),
    (r"set_parent\(struct SPLICEFRAME \*pspliceframe\)", "set_parent(struct SPLICEFRAME *pspliceframe, void *parent)", 1),
    (r"CFramePtr_Assign\(pspliceframe->cframeptr\);", "CFramePtr_Assign(pspliceframe->cframeptr, parent);", 1),
]
# The collector walks the world's timed calls, whose expression is the second pointer of a TIMEDCALL (include/timedcall.h).
TYPED_EDITS["new_127e90/bevy_splice_eval_reset_file.cpp"] = TYPED_EDITS.get("new_127e90/bevy_splice_eval_reset_file.cpp", []) + [
    (r"(struct Link_1286E0 \{\n    int pad0;\n    Links_1286E0 links;\n)", r"\1    void *powner;\n", 1)]

# Views that derive a class from LO and leave XFM's fields as bytes (retail's 0x50 to 0xE0): XFM is 0x98 bytes past a host's LO, so the class's own first
# field sat on the last two words of the world matrix. The bytes start where XFM's own first field does: a host's LO ends in 4 bytes of padding, which a
# class of bytes alone would reuse. A longer run of bytes (an XFM and fields the unit does not name) grows by the same 8 bytes.
LO_VIEW_OF_XFM = re.compile(r"(struct \w+ : (?:public )?LO \{\s+u8 unknown_0x50\[)(0x[0-9A-F]+|0xE0 - 0x50)\];")
XFM_RETAIL_BYTES = 0x90
XFM_HOST_BYTES = 0x98


# An array of pointers sized as retail's 4-byte words: the request's byte count, then the allocation cast to a pointer to pointers in the same block.
# the last parameter of the functions that queue and cancel a callback (the host's take the callback as a PMFARG), declared or defined
CALLBACK_ARGUMENT = re.compile(r"(\b(?:QueueSwCallback|QueueSwCallbackOnce|CancelSwCallbacks)\([^;{}()]*\bPMFARG\b[^,;{}()]*, )(?:int|s32)\b")
POINTER_ARRAY_REQUEST = re.compile(
    r"(\b(?:\w+(?:->|\.)cb|int bytes) = )([^;{}+*/<>]+?)(?: << 2| \* 4);(?=(?:[^;{}]*;){0,3}?[^;{}]*\(\w+ \*\*\)\s*\w*[Aa]lloc\w*\()")
POINTER_ARRAY_ARGUMENT = re.compile(r"(\(\w+ \*\*\)\s*\w*[Aa]lloc\w*\((?:&\w+, )?)([\w.>-]+)(?: << 2| \* 4)\)")


# The player's parts (jt_parts.py lays them out): the pointers their headers do not name, the retail offsets their comments and views lack, and the
# places that kept an address in 32 bits or counted a part in retail's bytes.
# An object's frame pointer follows the vptr on a host: assigning through the object's own address, as retail's offset 0 allows, would replace the vptr.
for unit, name, minimum in (("so-sm/so_sm_1f77c0.cpp", "sm", 1), ("stepguard-jsg/AddJsgContext_file.cpp", "node", 1), ("aseg/ApplyAseg.cpp", "pasega", 1),
                            ("crv-lo/PhitfxSpawn_156548.cpp", "fx", 1), ("new_1c90d0/MakeCloneId_file.cpp", "plo(?:Target|Found)?", 5)):
    TYPED_EDITS[unit] = TYPED_EDITS.get(unit, []) + [
        (r"\bCFramePtr_Assign\((%s), " % name, r"CFramePtr_Assign(&((BASIC *)\1)->pframe, ", minimum)]
TYPED_EDITS["so-sm/so_sm_1f77c0.cpp"] += [(r"void CFramePtr_Assign\(Sm \*, ", "void CFramePtr_Assign(void *, ", 1)]
# The handle of a playing animation: its own size and vtable, and the size of its part links.
TYPED_EDITS["aseg/ApplyAseg.cpp"] += [
    (r"memset\(pasega, 0, 0x60\);", "memset(pasega, 0, sizeof(ASEGA));", 1),
    (r"\(\(ASEGAVTABLE \*\)pasega\)->vtable = g_vtableAsega;", "sly2_host_set_vptr_sized(pasega, g_vtableAsega, 16);", 1),
    (r"float GetSuck\(void \*\);", "void sly2_host_set_vptr_sized(void *, void *const *, int);\nfloat GetSuck(void *);", 1),
    (r"PvAllocAct\(0x2C\)", "PvAllocAct(sizeof(ACTASEG))", 1),
    (r"PvAllocSwPartLink\(0x14\)", "PvAllocSwPartLink(sizeof(PARTLINK))", 1),
]
# Two walks over the acts of a transform with their own view of both: the act's fields in act.h's order (then ACTADJ::pactBase), the transform's list by xf.h.
for unit, view in (("emitter-lookat/FLookatInList.cpp", r"u8 unknown_0xC\[0x4\]; LOOKAT \*plookatNext;"),
                   ("emitter-lookat/FActDrivesXf.cpp", r"u8 unknown_0xC\[0x10\]; LOOKAT \*plookatFwd;")):
    TYPED_EDITS[unit] = TYPED_EDITS.get(unit, []) + [
        (r"struct LOOKATOWNER \{ u8 unknown_0x0\[0x90\];", '#include "xf.h"\nstruct LOOKATOWNER { u8 unknown_0x0[__builtin_offsetof(XF, pactFirst)];', 1),
        (r"struct LOOKAT \{ int lookatk; u8 unknown_0x4\[0x4\]; LOOKATOWNER \*powner; %s \};" % view,
         "struct LOOKAT { int lookatk; void *palo; LOOKATOWNER *powner; s32 priority; LOOKAT *plookatNext; s32 xfk; void *vtable; LOOKAT *plookatFwd; };", 1)]
# A television draws the even and the odd lines in turn, so retail draws every other frame half a line lower and a late one a line off. A monitor
# shows whole frames, which would jump up and down: here all are drawn for the same field, and the frame before, which the game blends over a new
# one, is read at its own place instead of half a line off.
add_typed_edits({
    "gs/BlendDisplayOnBufferMismatch_file.cpp": [
        (r"g_dfieldHalfOffset = GsCurrentField\(\) == 0;", "g_dfieldHalfOffset = 0;", 2),
        (r"g_2dedb8 = field;\n    g_dfieldHalfOffset = field == 0;", "g_2dedb8 = 0;\n    g_dfieldHalfOffset = 0;", 1),
        (r"if \(field != \(s32\)\(\(GS_PRIVILEGED_REGISTERS->csr >> GS_CSR_FIELD_SHIFT\) & 1\)\)", "if (false)", 1),
    ],
    # the clock never counts less than a sixtieth of a second for a frame: with more frames a second (main.cpp's --fps) the game would run too fast
    "new_14cdb0/InitClock_file.cpp": [
        (r"void MarkClockTick__FP5CLOCK\(CLOCK \*clock, int realOnly\)\n", r'extern "C" { float g_sly2_shortest_frame = FRAME_SECONDS; }\n\g<0>', 1),
        (r"if \(seconds < FRAME_SECONDS\)\n        dt = FRAME_SECONDS;", "if (seconds < g_sly2_shortest_frame)\n        dt = g_sly2_shortest_frame;", 1),
    ],
    "frm-splice-frame/frm_splice_frame_160f98.cpp": [(r"int vTop = \(g_2dedb8 & 1\) \? 0 : 0x10;", "int vTop = 8;", 1)],
})
# A script event of an object: the arguments after the event reach PostScriptMessage in retail's registers, as the call and the frame reach RefEval through
# EvalScriptCall. The owner is the object itself, whose frame follows the vptr on a host (retail's is at 0).
TYPED_EDITS["light-stepguard/light_stepguard_1a53e0.cpp"] += [
    (r'extern "C" void PostScriptMessage\(\);', 'extern "C" void PostScriptMessage(LO *, unsigned, s32, int, void *, void *);', 1),
    (r'extern "C" void HandleLoSpliceEvent\(LO \*plo, s32 event\) \{\n    PostScriptMessage\(\);',
     'extern "C" void HandleLoSpliceEvent(LO *plo, s32 event, s32 fQueue, s32 cArg, void *pvArgs, void *prefResult) {\n'
     "    PostScriptMessage(plo, event, fQueue, cArg, pvArgs, prefResult);", 1),
]
add_typed_edits({
    # the state machines: sizes, the list's link and the running machine's vtable are the host's, and two calls pass on what retail left in registers
    "shdanim-sm/InitSm_file.cpp": [
        (r"InitDl__FP2DLi_1EFAC0\(&psm->dlsma, 0x14\);", "InitDl__FP2DLi_1EFAC0(&psm->dlsma, (int)__builtin_offsetof(SMA, psmaNext));", 1),
        (r"psm->csmt \* 0x18", "psm->csmt * (int)sizeof(SMT)", 2),
        (r"PvAllocSw\(&request, csmg \* 8, 0x10\)", "PvAllocSw(&request, csmg * (int)sizeof(SMDIST), 0x10)", 1),
        (r"struct SMAHEAP \{ DL dl; int heap; \};", "struct SMAHEAP { DL dl; SLOTHEAP heap; };", 1),
        (r"memset\(psma, 0, 0x50\);", "memset(psma, 0, sizeof(SMA));", 1),
        (r'extern "C" char g_vtableSma\[\];', 'extern "C" void *g_vtableSma[16];\nextern "C" void sly2_host_set_vptr_sized(void *, void *const *, int);', 1),
        (r"\(\(SMAVIEW \*\)psma\)->vtable = &g_vtableSma;", "sly2_host_set_vptr_sized(psma, g_vtableSma, 16);", 1),
        (r'extern "C" void PostLoLoad\(\);', 'extern "C" void PostLoLoad(LO *);', 1),
        (r"(?m)^    PostLoLoad\(\);", "    PostLoLoad(psm);", 1),
        (r"s32 IsmsFindSmOptional__FP2SM3OID_1F0438\(\);", "s32 IsmsFindSmOptional__FP2SM3OID_1F0438(SM *, int);", 1),
        (r"s32 IsmsFindSmRequired__FP2SM3OID\(void\) \{\n    return IsmsFindSmOptional__FP2SM3OID_1F0438\(\);",
         "s32 IsmsFindSmRequired__FP2SM3OID(SM *psm, int oid) {\n    return IsmsFindSmOptional__FP2SM3OID_1F0438(psm, oid);", 1),
    ],
    "lo/OnLoAdd_file.cpp": [
        (r"void PostScriptMessage\(CFrame \*\*pobject,", "void PostScriptMessage(BASIC *pobject,", 1),
        (r"CFrame \*pframe = \*pobject;", "CFrame *pframe = pobject->pframe;", 1),
        (r"(EvalScriptCall_1331F8\(pobject, ppairCall, )\*pobject,", r"\1pframe,", 1),
        (r'extern "C" void RefEval\(struct CRef \*\);', 'extern "C" CRef *RefEval(CRef *, CPair *, CFrame *);', 1),
        (r'extern "C" void c133000__as__4CRefRC4CRef\(s32, struct CRef \*\);', 'extern "C" void c133000__as__4CRefRC4CRef(CRef *, CRef *);', 1),
        (r"void EvalScriptCall\(s32 arg0, s32 arg1, s32 arg2, s32 arg3\) \{\n    char sp\[0x10\];\n    RefEval\(\(struct CRef \*\)sp\);",
         "void EvalScriptCall(void *arg0, CPair *arg1, CFrame *arg2, CRef *arg3) {\n    char sp[0x10] __attribute__((aligned(8)));\n"
         "    RefEval((struct CRef *)sp, arg1, arg2);", 1),
    ],
})
add_typed_edits({
    "include/jmp.h": [
        (r"struct LANDING \{[^}]*\};",
         "/* a safe point (safept.h SAFEPT, jp-stepzap's SP), as the jump keeps the one it lands on */\nstruct LANDING {\n    /* 0x0 */ LO *plo;\n"
         "    /* 0x4 */ void *field_0x4;\n    /* 0x8 */ void *field_0x8;\n    /* 0xC */ f32 tStamp;\n    /* 0x10 */ QW pos;\n};", 1),
        (r"    u8 unknown_0xB0\[0xC8 - 0xB0\];\n",
         "    u8 unknown_0xB0[0xC];\n    /* 0xBC */ LO *field_0xBC; /* JT::field_0x37C */\n    u8 unknown_0xC0[0x8];\n", 1),
        (r"    u8 unknown_0x148\[0x164 - 0x148\];\n",
         "    /* 0x148 */ void *apasegState[6]; /* StartJmpDirectionAseg: one animation a state */\n    /* 0x160 */ LO *ploRide;\n", 1),
        (r"    u8 unknown_0x168\[0x1C0 - 0x168\];\n",
         "    /* 0x168 */ f32 field_0x168;\n    /* 0x16C */ void *ppower;\n    /* 0x170 */ s32 field_0x170;\n    /* 0x174 */ s32 field_0x174;\n"
         "    /* 0x178 */ void *pasegGlide;\n    /* 0x17C */ u8 ablGlide[0x3C];\n    /* 0x1B8 */ void *pasegbl;\n    /* 0x1BC */ void *pblendGlide;\n", 1),
        (r"    u8 unknown_0x1C8\[0x1D0 - 0x1C8\];\n", "    /* 0x1C8 */ void *pasegLast;\n    u8 unknown_0x1CC[0x4];\n", 1),
        (r"    u8 unknown_0x1DC\[0x1F0 - 0x1DC\];\n", "", 1),
    ],
    "include/attach.h": [
        (r'#include "sw\.h"\n', '#include "sw.h"\n#include "carrypart.h"\n#include "blendentry.h"\n#include "runblend.h"\n', 1),
        # the blends and the runs as the structs their functions take them for, whose pointers are wide here
        (r"    /\* (0x070|0x330) \*/ u8 (blend([AB]))\[0x100\];[^\n]*\n",
         r"    union {\n        u8 \2[sizeof(BLENDENTRY) * 8];\n        /* \1 */ BLENDENTRY entries\3[8];\n    } __attribute__((aligned(16)));\n", 2),
        (r"    /\* 0x180 \*/ u8 runA\[0x4\];[^\n]*\n    /\* 0x184 \*/ struct ASEG \*pasegRunA;[^\n]*\n    u8 unknown_0x188\[0xA8\];\n",
         "    union {\n"
         "        u8 runA[sizeof(RUNBLEND)];\n"
         "        /* 0x180 */ RUNBLEND runBlendA;\n"
         "        struct { u8 host_pad_pasegRunA[__builtin_offsetof(RUNBLEND, pasegbl)]; struct ASEG *pasegRunA; };\n"
         "    } __attribute__((aligned(16)));\n", 1),
        (r"    /\* 0x240 \*/ u8 runB\[0x4\];[^\n]*\n    /\* 0x244 \*/ struct ASEG \*pasegRunB;[^\n]*\n    u8 unknown_0x248\[0x18\];\n"
         r"    /\* 0x260 \*/ f32 field_0x260;[^\n]*\n    u8 unknown_0x264\[0x3C\];\n    /\* 0x2A0 \*/ f32 field_0x2A0;[^\n]*\n    u8 unknown_0x2A4\[0x4C\];\n",
         "    union {\n"
         "        u8 runB[sizeof(RUNBLEND)];\n"
         "        /* 0x240 */ RUNBLEND runBlendB;\n"
         "        struct { u8 host_pad_pasegRunB[__builtin_offsetof(RUNBLEND, pasegbl)]; struct ASEG *pasegRunB; };\n"
         "        struct { u8 host_pad_field_0x260[__builtin_offsetof(RUNBLEND, abl[0].velocity)]; f32 field_0x260; }; /* the slow run's speed */\n"
         "        struct { u8 host_pad_field_0x2A0[__builtin_offsetof(RUNBLEND, abl[1].velocity)]; f32 field_0x2A0; }; /* the fast run's */\n"
         "    } __attribute__((aligned(16)));\n", 1),
        (r"s32 imember;", "sptr imember;", 1),
        (r"LO \*ptarget, s32 imember\);", "LO *ptarget, sptr imember);", 1),
        (r"    u8 unknown_0x504\[0x8\];\n", "    /* 0x504 */ void *ptemplateTargetIndicator; /* JT's name for it */\n    /* 0x508 */ struct ASEG *pasegPeekDefault; /* func_001424E0 */\n", 1),
        (r"    /\* 0x440 \*/ u8 carry\[0x30\];[^\n]*\n    /\* 0x470 \*/ struct ASEG \*pasegCarry;[^\n]*\n    u8 unknown_0x474\[0x50\];\n    /\* 0x4C4 \*/ LO \*carryTarget;[^\n]*\n    u8 unknown_0x4C8\[0x28\];\n",
         "    union { /* the carry part, with the two of its words the attachment names */\n"
         "        /* 0x440 */ u8 carry[sizeof(CARRYPART)];\n"
         "        struct { u8 host_pad_pasegCarry[__builtin_offsetof(CARRYPART, pasegbl)]; struct ASEG *pasegCarry; };\n"
         "        struct { u8 host_pad_carryTarget[__builtin_offsetof(CARRYPART, plo)]; LO *carryTarget; };\n"
         "    } __attribute__((aligned(16)));\n", 1),
    ],
    "include/carrythrow.h": [
        (r"    u8 unknown_0x8\[0x8\];\n", "    /* 0x08 */ f32 tState;\n    /* 0x0C */ struct LO *ploSource;\n", 1),
        (r"    u8 unknown_0x5C\[0xC\];\n", "    /* 0x5C */ void *pasegTurnRight;\n    /* 0x60 */ void *pasegTurnLeft;\n    /* 0x64 */ void *pasegPickUp;\n", 1),
        (r"    u8 unknown_0x9C\[0x8\];\n", "    /* 0x9C */ void *pasegAimTurnRight;\n    /* 0xA0 */ void *pasegAimTurnLeft;\n", 1),
    ],
    "cnvo-steppipe/bevy_player_p15_binoc_default_file.cpp": [
        (r"    u8 unknown_0x1C\[0x4\];\n(    /\* 0x20 \*/ s32 mode;)", r"    /* 0x1C */ struct SO *field_0x1C; /* JT::field_0xF1C */\n\1", 1),
    ],
    "include/blot.h": [(r"/\* 0xF8 \*/ s32 field_0xF8;", "/* 0xF8 */ void *field_0xF8;", 1)],  # SetBlotTransform: the transform it allocates
    # a queued callback's argument may be an object (BuildBitmapTexturePacket's character): widen_callback_arguments types the functions
    "include/swcb.h": [(r"    s32 nArg;\n", "    sptr nArg;\n", 1)],
    "button-cd/UpdateSwCallbacks.cpp": [(r"\(\(void \(\*\)\(void \*, int\)\)pcb->pmf", "((void (*)(void *, sptr))pcb->pmf", 1),
        (r"struct OWNER \{ CFrame \*pframe; \};", "struct OWNER { void *vptr; CFrame *pframe; }; /* the calling object: BASIC (lo.h) */", 1)],
    # the readers of a movie's bitmap, window and shape characters, by the layout LoadMovieCharacter's record has on a host
    "screen-font/BuildBitmapTexturePacket.cpp": [
        (r"    u8 unknown_0x8\[0x8\];\n    /\* 0x10 \*/ int shaderId;\n    u8 unknown_0x14\[0x8\];\n    /\* 0x1C \*/ int packetSize;\n    /\* 0x20 \*/ int packet;\n",
         "    void *owner;\n    int shaderId;\n    int bitmapPacketSize;\n    void *bitmapPacket;\n    int packetSize;\n    void *packet;\n", 1),
        (r"DMAS_DetachCopy\(GIFS \*, void \*, int \*, int, int \*\);", "DMAS_DetachCopy(GIFS *, void *, int *, void **, void **);", 1),
    ],
    "font-break/DrawMovieBitmapCharacter.cpp": [
        (r"    u8 unknown_0xC\[0x8\];\n    MOVIEBITMAP \*pbitmap;\n    s32 field_0x18;\n    s32 field_0x1C;[^\n]*\n    void \*pqw;\n",
         "    union {\n"
         "        struct { s32 idObject; MOVIEBITMAP *pbitmap; s32 cqwWindow; void *pvWindow; }; /* kind 6 */\n"
         "        struct { s32 idShader; s32 cqwBitmap; void *pvBitmap; s32 field_0x1C; void *pqw; }; /* kind 7: its packet, then its texture's */\n"
         "    };\n", 1),
        (r"slot->call = pcharacter->field_0x1C;", "slot->call = (s32)DMA_ADDRESS(pcharacter->pvWindow);", 1),
        (r"slot->call = pcharacter->field_0x18;", "slot->call = (s32)DMA_ADDRESS(pcharacter->pvBitmap);", 1),
        (r"struct MOVIEBITMAP \{ u8 unknown_0x0\[0x18\]; s32 cqw; void \*pqw; \};",
         "struct MOVIEBITMAP { u8 unknown_0x0[__builtin_offsetof(ROGWINDOW, cqwTexture)]; s32 cqw; void *pqw; };", 1),
        (r'#include "vifs\.h"\n', '#include "vifs.h"\n#include "rogwindow.h"\n', 1),
    ],
    "font-break/DrawMovieShapeCharacter.cpp": [
        (r"BLOT \*pblot; u8 unknown_0xC\[0x6\]; u16 count; s32 limit; u8 unknown_0x18\[0x4\]; s32 call; \};",
         "BLOT *pblot; u16 cprimitive; u16 count; s32 limit; s32 cqw; void *call; };", 1),
        (r"slot->call = pcharacter->call;", "slot->call = (s32)DMA_ADDRESS(pcharacter->call);", 1),
    ],
    "font-break/EmitGlyphDma.cpp": [
        (r"struct BLOT \*pblot; u8 unknown_0xC\[0x6\]; u16 count; s32 limit; u8 unknown_0x18\[0x4\]; s32 call; \};",
         "struct BLOT *pblot; u16 cprimitive; u16 count; s32 limit; s32 cqw; void *call; };", 1),
        (r'#include "vifs\.h"\n', '#include "vifs.h"\n#include "ee.h"\n', 1),
        (r"\(\(s64\)pcharacter->call << 32\)", "((s64)DMA_ADDRESS(pcharacter->call) << 32)", 1),
    ],
    "new_190c58/StartAttach.cpp": [(r"LO \*ptarget, s32 imember\)", "LO *ptarget, sptr imember)", 1)],
    "jp-stepzap/AddSafePointOnMember_file.cpp": [
        (r"struct SPL \{ void \*pjt; int count; u8 unknown_0x8\[8\]; SP items\[1\]; \};",
         "struct SPL {\n    /* 0x0 */ void *pjt;\n    /* 0x4 */ int count;\n    u8 unknown_0x8[8];\n    /* 0x10 */ SP items[0x20];\n};", 1),
        (r"list->count \* 32 - 32\)", "(list->count - 1) * sizeof(SP))", 2),
        (r"\(found - 1\) \* 32\)", "(found - 1) * sizeof(SP))", 2),
        (r"memset\(slot, 0, 0x20\)", "memset(slot, 0, sizeof(SP))", 2),
        (r"QW \*d = \(QW\*\)dst; QW \*s = \(QW\*\)src;\s*d\[0\] = s\[0\]; d\[1\] = s\[1\];", "*dst = *src;", 1),
    ],
    "jp-stepzap/FindBestSafePoint.cpp": [
        (r"struct SAFEPOINT \{ QW a; QW b; \};", "struct SAFEPOINT { void *plo; void *pmember; void *pgeom; float tStamp; QW b; };", 1),
        (r"memset\(out, 0, 0x20\)", "memset(out, 0, sizeof(SAFEPOINT))", 1),
    ],
    "jp/ScoreSafePoint.cpp": [
        (r"struct SAFEPOINT \{ void \*pbasic; int field4; int field8; int fieldC; QW pos; \};",
         "struct SAFEPOINT { void *pbasic; void *field4; void *field8; int fieldC; QW pos; };", 1),
    ],
    "transition/WarpJtToPoint.cpp": [(r"memset\(&safe, 0, 0x20\)", "memset(&safe, 0, sizeof(safe))", 1)],
    "transition-jp/WarpJtToSafePoint.cpp": [
        (r"    pjt->field_0x490 = \*\(QW \*\)ppoint;\n    pjt->field_0x4A0 = ppoint->pos;\n", "    *(SAFEPT *)&pjt->field_0x490 = *ppoint;\n", 1),
    ],
    "new_13f888/new_13f888_144638.cpp": [
        (r"void func_00144638\(s32 \*arg0, s32 arg1\)", "void func_00144638(void **arg0, void *arg1)", 1),
        (r"struct Act_144640 \{ JT \*jt; u8 unknown_0x4\[0x10 - 4\]; QW pos; float distance; float tNext; int flag; \};",
         "struct Act_144640 {\n    /* 0x0 */ JT *jt;\n    /* 0x10 */ QW pos;\n    /* 0x20 */ float distance;\n    /* 0x24 */ float tNext;\n    /* 0x28 */ int flag;\n};", 1),
    ],
    "new_19e110/fun_0019f3e8.c": [(r"s32 \*arg0, s32 arg1", "void **arg0, void *arg1", 1)],
    "rwm-steprun/InitRunBlend.cpp": [
        (r"struct Owner \{ int unk0; u8 unknown_0x4\[0x8C\];", "struct Owner { void *unk0; u8 unknown_0x8[0x88];", 1),
        (r"Owner \*owner, int first,", "Owner *owner, void *first,", 1),
    ],
    "new_1942f0/PostLoadJmp.cpp": [
        (r'#include "types\.h"\n', '#include "types.h"\n}\n#include "jmp.h"\nextern "C" {\n', 1),
        (r"s32 \*arg0", "JMP *pjmp", 1),
        (r"    char \*base = \(char \*\)arg0;\n", "", 1),
        (r"\*arg0, 0xC, 5, base \+ 0x17C, 0, 0, 0, base \+ 0x1B8", "(sptr)pjmp->pjt, 0xC, 5, pjmp->ablGlide, 0, 0, 0, &pjmp->pasegbl", 1),
    ],
    "cnvo-steppipe/InitJtPipe.cpp": [
        (r"    int field0;\n    int field4;\n    u8 unknown_0x8\[0x28\];\n    Limit limitA;\n    u8 unknown_0x3C\[4\];\n    Limit limitB;",
         "    /* 0x0 */ void *field0;\n    /* 0x4 */ int field4;\n    /* 0x30 */ Limit limitA;\n    /* 0x40 */ Limit limitB;", 1),
        (r"JtPipe \*pipe, int owner", "JtPipe *pipe, void *owner", 1),
    ],
    "cnvo-steppipe/PostJtLoadPipe.cpp": [
        (r"    void \*pjt;\n    u8 unknown_0x4\[0x4C\];\n    PIPEBLENDENTRY aent\[2\];\n    s32 unk70;",
         "    /* 0x0 */ void *pjt;\n    /* 0x50 */ PIPEBLENDENTRY aent[2];\n    /* 0x70 */ void *unk70;", 1),
        (r"ppipe->pjt, 0x10, 2,", "ppipe->pjt, sizeof(PIPEBLENDENTRY), 2,", 1),
    ],
    "new_19e110/UpdateJtActivePipe.cpp": [
        (r"    JTV \*pjt; int state; int pad8; PIPEV \*pipe; float s; float vS; int fReverse; float gStick; int nStick;\n"
         r"    char pad24\[0x50 - 0x24\]; float w0; char pad54\[0x5C - 0x54\]; float sv0; float w1; char pad64\[0x6C - 0x64\]; float sv1; void \*pasegbl;",
         "    /* 0x0 */ JTV *pjt;\n    /* 0x4 */ int state;\n    /* 0xC */ PIPEV *pipe;\n    /* 0x10 */ float s;\n    /* 0x14 */ float vS;\n    /* 0x18 */ int fReverse;\n"
         "    /* 0x1C */ float gStick;\n    /* 0x20 */ int nStick;\n    /* 0x50 */ float w0;\n    /* 0x5C */ float sv0;\n    /* 0x60 */ float w1;\n    /* 0x6C */ float sv1;\n"
         "    /* 0x70 */ void *pasegbl;", 1),
    ],
    "jt-alo/GetAttachCpdefi.cpp": [
        (r"struct ATTACH \{[^}]*\};",
         "struct ATTACH {\n    /* 0x0 */ JT *pso;\n    /* 0x8 */ int state;\n    /* 0x14 */ CRV *pcrv;\n    /* 0x20 */ float s;\n    /* 0x2C */ int dir;\n"
         "    /* 0x40 */ VECTOR posTarget;\n    /* 0x50 */ float speed;\n    /* 0x68 */ CAMHOLD *pcam;\n};", 1),
    ],
    # The attachment by two functions that call it the player
    "stephide/ResetJtDynamicTunnel__FP2JT.cpp": [
        (r"\A", '#include "attach.h"\n', 1),
        (r"struct JT_194118 \{[^}]*\};\n", "", 1),
        (r"JT_194118 \*self", "JT *self", 1),
        (r"self->tunnel", "(Tunnel_194118 *)((ATTACH *)self)->ptn", 1),
    ],
    "stephide/PresetJtAccelHide__FP2JT.cpp": [
        (r"struct JT \{ OBJ \*pobj; char pad\[4\]; int state; char pad2\[8\]; SOB \*pso; char pad3\[4\]; float u; \};",
         "struct JT { OBJ *pobj; char pad[4]; int state; char pad2[8]; SOB *pso; __INTPTR_TYPE__ pad3; float u; };", 1),
    ],
})

# A unit with a file in port/sly2/edits takes its edits from there, not from above.
TYPED_EDITS.update(sly2_edit_blocks.load())


def widen_pointer_arrays(text):
    """(text, count) with the allocations of pointer arrays sized by the host's pointer."""
    text, requests = POINTER_ARRAY_REQUEST.subn(r"\1\2 * (int)sizeof(void *);", text)
    text, arguments = POINTER_ARRAY_ARGUMENT.subn(r"\1\2 * (int)sizeof(void *))", text)
    return text, requests + arguments


def widen_callback_arguments(text):
    """(text, count) with the argument of a queued callback as wide as a pointer: some callers pass an object, others a number."""
    return CALLBACK_ARGUMENT.subn(r"\1sptr", text)


def widen_xfm_padding(text):
    """The text with the bytes an LO view leaves for XFM's fields as many as a host's XFM has."""
    def widened(match):
        size = XFM_RETAIL_BYTES if "-" in match.group(2) else int(match.group(2), 16)
        if size < XFM_RETAIL_BYTES:
            return match.group(0)
        return "%s0x%X] __attribute__((aligned(8)));" % (match.group(1), size - XFM_RETAIL_BYTES + XFM_HOST_BYTES)

    return LO_VIEW_OF_XFM.sub(widened, text)


def apply_typed_edits(text, relative):
    """(text, edits applied): the file with its TYPED_EDITS, or unchanged and 0 when one of them does not match as often as it must."""
    edits = TYPED_EDITS.get(relative)
    if edits is None:
        return text, 0
    edited = text
    for pattern, replacement, minimum in edits:
        edited, count = re.subn(pattern, replacement, edited)
        if count < minimum:
            print("typed edits skipped: %s: no match for %s" % (relative, pattern[:110]), file=sys.stderr)  # a team change made this one stale
            return text, 0
    return edited, len(edits)


# {source file: {address}}: pointer casts of a constant that no symbol of the source starts at (port/tools/address_tables.py: the data is
# not defined in the decompilation yet). Each becomes the address of a zero-filled object of the host's own, so the table holds a pointer
# the code can read (as zeros) and not retail's address, which on a host is no memory at all. Filled by stage().
PLACEHOLDER_CASTS = {}
PLACEHOLDER_SIZE = 0x100


def placeholder_data(text, relative):
    """(text, count): the undefined retail addresses a file casts to pointers, replaced by weak zero-filled placeholders."""
    addresses = PLACEHOLDER_CASTS.get(relative)
    if not addresses:
        return text, 0
    count = 0
    names = []
    for address in sorted(addresses):
        name = "sly2_host_data_%06X" % address
        text, replaced = re.subn(r"(\(\s*(?:const\s+)?[A-Za-z_][\w ]*\*\s*\)\s*)0[xX]0*%X\b" % address, r"\1" + name, text, flags=re.IGNORECASE)
        if replaced:
            count += replaced
            names.append(name)
    if names:
        text = "".join('extern "C" __attribute__((weak)) char %s[%d] = {};\n' % (name, PLACEHOLDER_SIZE) for name in names) + text
    return text, count


# Retail's InvertMatrix4Affine takes the result's address in the first argument register, so a caller either passes two pointers (a void
# function) or writes `MATRIX4 InvertMatrix4Affine(const MATRIX4 *)` and the compiler passes the hidden result pointer there. A host has
# two conventions for these and one symbol cannot serve both: a unit that declares the by-value form calls InvertMatrix4AffineByValue.
# The same holds for any function that returns a matrix of quadwords by value: retail passes the result's address in the first argument
# register, an arm64 host in x8. The by-value declarations name the host's wrapper (backfills.h), the pointer ones keep the game's function.
# The sources name such a matrix as they please, so the pattern of three rows and that of four list every name in use.
THREE_ROWS = "(?:MATRIX3Q|MATRIX3|MAT3|Mat3|M3|M4|ROWS3)"
FOUR_ROWS = r"(?:MATRIX4\w*|MATRIX44|M4|Mat_2314D0)"
BY_VALUE_RETURNS = ((FOUR_ROWS, "InvertMatrix4Affine"), (THREE_ROWS, "LoadRotateMatrixRad"),
                    (THREE_ROWS, "LoadRotateMatrix"), (THREE_ROWS, "LoadRotateMatrixEuler__FP6VECTORP7MATRIX3"),
                    (THREE_ROWS, "LoadRotateMatrixPanTilt"), (THREE_ROWS, "LoadLookAtMatrix"),
                    (THREE_ROWS, "ConvertXfMat"), (FOUR_ROWS, "GetXfLocalRateMatrix"), (FOUR_ROWS, "func_0011C288"),
                    (FOUR_ROWS, "GetXfChainRateMatrix"), (FOUR_ROWS, "BuildXfLocalMatrix"), (FOUR_ROWS, "LoadMatrixFromPosRotScale"),
                    # the game itself defines these by value: its definition takes the by-value name and the host has the pointer form
                    (THREE_ROWS, "BuildOrthonormalMatrixY__FP6VECTORT0P7MATRIX3"), (THREE_ROWS, "BuildRotateVectorsMatrix"),
                    (THREE_ROWS, "MatMulMatTransMat"), (FOUR_ROWS, "BuildXfSpinRateMatrix"), (FOUR_ROWS, "ConvertAloMat"))
# InvertMatrix3 is assembly; the sources that take its result by value name it with an assembler label.
INVERSE_LABEL = re.compile(r'(\bMATRIX3Q InverseOf\(const MATRIX3Q &\w*\) SLY2_ASM_LABEL\("InvertMatrix3)("\))')
BY_VALUE_DECLARATIONS = tuple((re.compile(r"^(?:extern \"C\" )?%s\s+%s\(" % (type_name, name), re.MULTILINE), re.compile(r"\b%s\b" % name), name)
                              for type_name, name in BY_VALUE_RETURNS)


def inverse_by_value(text):
    """(text, number of names changed): callers that declare a by-value matrix result use the host's by-value function."""
    total = 0
    for declaration, name_pattern, name in BY_VALUE_DECLARATIONS:
        if declaration.search(text) is not None:
            # the wrapper is a C function whatever the caller's parameter types; the unit that defines the pointer form keeps it
            if re.search(r"^[^\n;=]*\*\s*%s\([^;{]*\)\s*\{" % name, text, re.MULTILINE):
                continue
            text = re.sub(r'^(?!extern "C")(?:extern )?(?=%s\s+%s\()' % (dict((n, t) for t, n in BY_VALUE_RETURNS)[name], name), 'extern "C" ', text, flags=re.MULTILINE)
            text, count = name_pattern.subn(name + "ByValue", text)
            total += count
    text, count = INVERSE_LABEL.subn(r"\1ByValue\2", text)
    return text, total + count


VTABLE_NAME = r"(?:D_[0-9A-F]{8}|g_vtable\w+)"  # a table by its address, or as the decompilation names it
VTABLE_STORE = re.compile(r"(?:pvtbl|vtable|vtbl)\s*=\s*&?(%s)\s*;" % VTABLE_NAME)
VTABLE_DEFINITION = re.compile(r"^void \*(%s)\[(\d+)\]" % VTABLE_NAME, re.M)
FACTORY_ALLOCATION = re.compile(r"__builtin_new\((0x[0-9A-Fa-f]+|\d+)\)")
FACTORY_RETURN = re.compile(r"^([ \t]*)return (\w+);", re.M)
FACTORY_BASIC_STORE = re.compile(r"^[ \t]*\w+->(?:\w+\.)*(?:pvtbl|field_0x0|psidebag)\s*=[^;]*;\n", re.M)
HOST_CONSTRUCTOR = re.compile(r"^[ \t]*Blot_Construct\([^;]*\);\n", re.M)  # a base constructor whose edit writes the host's layout
FACTORY_MODULE = "new_100008/"
HOST_FACTORY_DECLARATIONS = (
    "#ifdef __cplusplus\nextern \"C\" {\n#endif\n"
    "void *sly2_host_object(void *, unsigned);\n"
    "void sly2_host_set_vptr_sized(void *, void *const *, int);\n"
    "#ifdef __cplusplus\n}\n#endif\n")


def vtable_lengths(texts):
    """{table name: words} of the vtables the data files define as `void *D_xxxxxxxx[words]`."""
    return {match.group(1): int(match.group(2)) for text in texts for match in VTABLE_DEFINITION.finditer(text)}


def host_factory(text, lengths):
    """(text, rewrites) of a class factory written for retail's object (the vtable stored by hand at 0xC, then BASIC's two words cleared):
    on a host the object has its vptr first, 8-byte pointers and a different size, so it is allocated twice as large and zeroed, and the
    vptr is built from retail's table (the whole of it) just before the factory returns. Leaves a host form (`__mips__`) and unknown tables alone."""
    stores = VTABLE_STORE.findall(text)
    returns = list(FACTORY_RETURN.finditer(text))
    if "__mips__" in text or not stores or not returns or stores[-1] not in lengths:
        return text, 0
    table = stores[-1]
    sizes = FACTORY_ALLOCATION.findall(text)
    if len(sizes) != 1:
        return text, 0
    text = FACTORY_ALLOCATION.sub(lambda match: "__builtin_new(%s * 2)" % match.group(1), text)
    last = list(FACTORY_RETURN.finditer(text))[-1]  # the allocation's rewrite moved the text
    # retail's stores (the vtable at 0xC, BASIC's two words) land inside the host object's own fields: clear them all, then set the vptr
    clear = "%ssly2_host_object(%s, %s * 2);\n" % (last.group(1), last.group(2), sizes[0])
    vptr = "%ssly2_host_set_vptr_sized(%s, (void *const *)%s, %d);\n" % (last.group(1), last.group(2), table, lengths[table])
    constructor = HOST_CONSTRUCTOR.search(text)
    if constructor:  # it fills the host's layout: clear the object before it runs, and drop retail's stores, which would land on its fields
        head, body = text[:constructor.start()], text[constructor.start():last.start()]
        text = head + clear + FACTORY_BASIC_STORE.sub("", body) + vptr + text[last.start():]
    else:
        text = text[:last.start()] + clear + vptr + text[last.start():]
    return HOST_FACTORY_DECLARATIONS + text, 1


# The animation curve and strip objects (PacrNew, PacpNew) are plain structs with retail's vtable at 0 (`*pobject = &D_xxxxxxxx;`): on a host the vptr is
# built from retail's table, and the object, whose fields are pointer-wide, is allocated twice as large.
HOST_VPTR_FILES = {"new_12ae28/PacrNew.cpp", "ac/PacpNew__F4ACVK.cpp"}
VPTR_STORE = re.compile(r"\*(\w+) = &?(%s);" % VTABLE_NAME)
OBJECT_SIZE = re.compile(r"allocreq\.cb = (0x[0-9A-Fa-f]+|\d+);")


def host_vptr_objects(text, lengths):
    """(text, rewrites) of a factory whose objects keep retail's table at offset 0: the vptr is built from it, the allocation doubled."""
    if "__mips__" in text:
        return text, 0
    total = 0

    def store(match):
        nonlocal total
        if match.group(2) not in lengths:
            return match.group(0)
        total += 1
        return "sly2_host_set_vptr_sized(%s, (void *const *)&%s, %d);" % (match.group(1), match.group(2), lengths[match.group(2)])

    text = VPTR_STORE.sub(store, text)
    if not total:
        return text, 0
    text = OBJECT_SIZE.sub(lambda match: "allocreq.cb = %s * 2;" % match.group(1), text)
    return HOST_FACTORY_DECLARATIONS + text, total


# The Init functions of the transform classes start with `InitXfm();`: retail leaves the object in the argument register, so the source never writes
# it, and a host passes arguments only when they are written. The object is the function's own parameter.
BASE_INIT_DECLARATION = re.compile(r"\b((?:s32|void) InitXfm)\(\);")
BASE_INIT_CALL = re.compile(r"^([ \t]+)InitXfm\(\);", re.MULTILINE)
SINGLE_PARAMETER_HEAD = re.compile(r"\(\s*(?:const\s+)?[\w ]+?[ \*]+(\w+)\)\s*\{")


def pass_object_to_base_init(text):
    """(text, rewrites) with `InitXfm();` given the object, the one parameter of the function it is in."""
    if not BASE_INIT_DECLARATION.search(text):
        return text, 0
    total = 0

    def call(match):
        nonlocal total
        heads = list(SINGLE_PARAMETER_HEAD.finditer(text, 0, match.start()))
        if not heads:
            return match.group(0)
        total += 1
        return "%sInitXfm(%s);" % (match.group(1), heads[-1].group(1))

    rewritten = BASE_INIT_CALL.sub(call, text)
    if not total:
        return text, 0
    return BASE_INIT_DECLARATION.sub(r"\1(void *);", rewritten), total


VOID_FACTORY = re.compile(r"^void (\w+)\((?:void)?\)\s*\{\s*(\w+)\(__builtin_new\((0x[0-9A-Fa-f]+)\)\);\s*\}", re.MULTILINE)


def return_factory_object(text):
    """(text, rewrites) with a class factory that only runs the constructor chain returning what it built. Retail leaves the object in the
    result register, where the class table's caller reads it; a host has nothing there unless the function returns it."""
    return VOID_FACTORY.subn(
        lambda match: "void *%s(void)\n{\n    void *object = __builtin_new(%s);\n    %s(object);\n    return object;\n}" % (
            match.group(1), match.group(3), match.group(2)), text)


CHAIN_FACTORY_UNIT = """// SPDX-License-Identifier: GPL-3.0-or-later
// Host form of class %(cid)s's factory (generated by port/tools/stage_sly2.py): retail's constructor chain stores each class's vtable at 0xC and clears
// BASIC's words; the host object is allocated twice as large, zeroed, and given its vptr from the class's retail table, as the plain factories are.
extern "C" {
void *__builtin_new(unsigned int);
void *sly2_host_object(void *, unsigned);
void sly2_host_set_vptr_sized(void *, void *const *, int);
extern void *%(table)s[];
void *%(factory)s(void)
{
    void *object = __builtin_new(%(size)s * 2);
    sly2_host_object(object, %(size)s * 2);
    sly2_host_set_vptr_sized(object, (void *const *)%(table)s, %(length)d);
    return object;
}
}
"""


# The chains the decompilation keeps in a function of their own (NewSly calls ConstructSly): the class's table is the one the factory stores, or the last
# one that function does. What the chain also builds inside the object, the host's sly2_host_construct_* do on its layout.
CONSTRUCTOR_CALL = re.compile(r"\b(Construct(?:Sly|Murray|Guard))\((?:__builtin_new|pobject)")
CONSTRUCTOR_TABLE = re.compile(r"\bp?(?:vtbl|vptr) = &?(%s)\s*;" % VTABLE_NAME)
CONSTRUCTOR_PARTS = {"ConstructMurray": "sly2_host_construct_murray", "ConstructGuard": "sly2_host_construct_guard"}


def constructor_factory_unit(source, row, lengths):
    """The host factory of a class whose constructor chain is a function (CONSTRUCTOR_CALL), or None."""
    path = source / "src" / row["source"]
    if not path.is_file():
        return None
    text = path.read_text(errors="replace")
    call = CONSTRUCTOR_CALL.search(text)
    if call is None:
        return None
    table = row["vtable"]
    if not table:
        constructor = next((source / "src" / "sdk").glob(call.group(1) + ".c*"), None)
        # the parts of the object have tables too, stored through other names (psub->vptr)
        stored = [match.group(1) for match in CONSTRUCTOR_TABLE.finditer(constructor.read_text(errors="replace"))
                  if constructor.read_text(errors="replace")[:match.start()].rsplit("\n", 1)[-1].strip() != "psub->"] if constructor else []
        table = stored[-1] if stored else ""
    if table not in lengths:
        return None
    unit = CHAIN_FACTORY_UNIT % {"cid": row["cid"], "table": table, "factory": row["factory"], "size": row["size"], "length": lengths[table]}
    parts = CONSTRUCTOR_PARTS.get(call.group(1))
    if parts:
        unit = unit.replace("extern void *", "void %s(void *);\nextern void *" % parts, 1).replace("    return object;", "    %s(object);\n    return object;" % parts, 1)
    return unit if row["source"].endswith(".cpp") else re.sub(r'extern "C" \{\n|\}\n\Z', "", unit)


def chain_factory_units(source, lengths):
    """{source file: text} of the class factories that retail builds through an inlined constructor chain of several classes (the decompilation
    writes them as C++ classes whose virtuals it never defines), each as a host factory when the class's table is known."""
    factories = source / "config" / "us" / "class_factories.tsv"
    differences = source / "config" / "recovered" / "class_diff.tsv"
    if not factories.is_file() or not differences.is_file():
        return {}
    tables = {row["cid"]: row["vtable"] for row in sly2.read_tsv(differences) if row.get("vtable")}
    units = {}
    for row in sly2.read_tsv(factories):
        unit = constructor_factory_unit(source, row, lengths) if row["shape"] == "chain" else None
        if unit is not None:
            units[row["source"]] = unit
            continue
        if row["shape"] != "chain" or not row["vtable"] == "" or row["cid"] not in tables:
            continue
        table = "D_%08X" % int(tables[row["cid"]], 16)
        if table not in lengths:
            continue
        units[row["source"]] = CHAIN_FACTORY_UNIT % {"cid": row["cid"], "table": table, "factory": row["factory"], "size": row["size"],
                                                      "length": lengths[table]}
    return units


PAIR_HANDLE_STRUCT = re.compile(r"^struct PairHandle\b[^;{]*\{", re.MULTILINE)
PAIR_HANDLE_NAME = re.compile(r"\bPairHandle\b")


def private_pair_handle(text, relative):
    """(text, renames) with a file's own `struct PairHandle` named for the file: a dozen sources declare their own counted
    handle with different members under one name, and a linker keeps one copy of each inline constructor, so one source's
    would run on another's object. The assembler labels (`PairHandle_Assign`, `PairHandle_Init`) are other words and stay."""
    if not PAIR_HANDLE_STRUCT.search(text):
        return text, 0
    suffix = re.sub(r"\W", "_", Path(relative).stem)
    return PAIR_HANDLE_NAME.subn("PairHandle_in_" + suffix, text)


UNNAMED_TYPE = re.compile(r"^((?:extern |const )*(?:struct|union))(?=\s*\{)", re.MULTILINE)


def named_data_types(text):
    """(text, count): the globals of an unnamed struct (`struct { ... } g_preent = {...};`) with their type named after them. A C++ global whose
    type has no name is private to its source for Clang, so the linker never saw the data and gave its readers zeros."""
    pieces, position, count = [], 0, 0
    for match in UNNAMED_TYPE.finditer(text):
        end = forwarded_arguments.body_end(text, match.end())
        variable = re.compile(r"\s*(?:__attribute__\s*\(\(.*?\)\)\s*)?(\w+)\s*(?:\[[^\]]*\]\s*)*[=;]").match(text, end) if end else None
        if variable:
            pieces += [text[position:match.end()], " sly2_host_type_" + variable[1]]
            position = match.end()
            count += 1
    return "".join(pieces) + text[position:], count


# The matrix product (operator* on the console) as a function that takes its result's address: the host has that form under a name of its own
# (vu0_services.cpp), since the plain name returns the matrix by value.
PRODUCT_BY_ADDRESS = re.compile(r"\bvoid __ml__FRC7MATRIX4T0\(")


# An entry point of a VU1 microprogram is an absolute symbol on the console, whose address is the offset in the VU's program memory
# (`VU1_ENTRY_C0`: 0xC0, `VU1_START_0`: 0, `D_00003AB0`: 0x3AB0). A host's linker has no such symbol: a stand-in would give the address of the stand-in.
VU1_ENTRY = r"\b(?:VU1_(?:START|ENTRY)_|D_0000)([0-9A-F]+)\b"
VU1_ENTRY_DECLARATION = re.compile(r"^extern (?:\"C\" )?char [^;]*%s[^;]*;" % VU1_ENTRY, re.MULTILINE)


def vu1_entry_points(text):
    """(text, count): the microprogram entry points as the numbers they are."""
    def without_entries(match):
        head, names = match[0][:-1].split("char ", 1)
        kept = [name for name in names.split(",") if not re.search(VU1_ENTRY, name)]
        return "%schar %s;" % (head, ",".join(kept).strip()) if kept else ""

    return re.subn(VU1_ENTRY, r"((char *)0x\1)", VU1_ENTRY_DECLARATION.sub(without_entries, text))


def adapt_unit(text, relative):
    """(text, {rewrite: count}) of a staged source file with the mechanical fixes applied."""
    counts = {}
    text, count = placeholder_data(text, relative)
    if count:
        counts["placeholder data"] = count
    if relative.endswith(".cpp"):
        text, count = named_data_types(text)
        if count:
            counts["data types named"] = count
    text, count = vu1_entry_points(text)
    if count:
        counts["VU1 entry points"] = count
    text, count = inverse_by_value(text)
    if count:
        counts["by-value matrix inverse"] = count
    if PRODUCT_BY_ADDRESS.search(text):
        text, counts["matrix products by address"] = re.subn(r"\b__ml__FRC7MATRIX4T0\b", "__ml__FRC7MATRIX4T0ByAddress", text)
    text, count = one_linkage(text)
    if count:
        counts["declarations given C linkage"] = count
    text, count = standard_min_max(text)
    if count:
        counts["gcc min and max"] = count
    text, count = standard_named_returns(text)
    if count:
        counts["gcc named return values"] = count
    text, count = EMPTY_POLL.subn(r"\1 { sly2_host_poll(); }", text)
    if count:
        counts["empty poll loops"] = count
        text = ('extern "C" ' if relative.endswith(".cpp") else "") + "void sly2_host_poll(void);\n" + text
    text, count = OPERATOR_NEW_SIZE.subn(r"operator new(__SIZE_TYPE__ \1", text)
    if count:
        counts["operator new size"] = count
    text, count = GAME_MAIN.subn(r"int sly2_game_main(int \1, char **\2)", text)
    if count:
        counts["game main renamed"] = count
    text, count = MMIO_ADDRESS.subn(mmio_address, text)
    if count:
        counts["register addresses"] = count
        text = '#include "sly2_host_mmio.h"\n' + text
    text, count = DMA_CHANNEL_HANDLE.subn("void *sceDmaGetChan(s32);", text)
    text, variables = DMA_CHANNEL_VARIABLE.subn(r"extern void *\1;", text)
    if count or variables:
        counts["DMA channel handles"] = count + variables
    text, count = widen_pointer_arrays(text)
    if count:
        counts["pointer arrays"] = count
    text, count = widen_callback_arguments(text)
    if count:
        counts["callback arguments"] = count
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


# Retail's class table (g_aclassinfo, 199 records of 0x14 bytes: parent, id, a bound, size, factory) is written as one global per record, each
# five 32-bit words or pointers. On a host the records differ in size and sit in separate objects, so indexing the table by class id
# (PloNew, FIsCidDerivedFrom) reads the wrong bytes. The staging replaces the record files by one generated array of CLASSINFO and
# aliases every record's retail name to its element. The last record (class 198) is a longer structure of its own (BSPCLASSDATA, kept as it
# is); the array holds a copy of its first five words for lookups by id.
CLASS_TABLE_ADDRESS = 0x2BAAE8
CLASS_TABLE_SIZE = 0x14
CLASS_TABLE_COUNT = 199
CLASS_HOST_RECORD_SIZE = 0x20  # a host's CLASSINFO: two pointers, three words and the padding before the second pointer
CLASS_TABLE_FILE = "data/host_class_table.cpp"
CLASS_RECORD = re.compile(r"^(?:void \*|unsigned int )(\w+)\[5\] = \{(.*)\};", re.MULTILINE)
SYMBOL_ADDRESS_FILES = ("config/matching/symbol_addrs.txt", "config/recovered/provisional_symbol_addrs.txt")
SYMBOL_ADDRESS = re.compile(r"^\s*([A-Za-z_]\w*)\s*=\s*0x([0-9A-Fa-f]+)\s*;", re.MULTILINE)
CLASS_LAST_RECORD = re.compile(r"^BSPCLASSDATA D_002BBA60 = \{\{((?:[^,]*,){4}[^,]*),", re.MULTILINE)


# The option records (include/eopid.h; data/brx.cpp): retail's index (what a level's stream names, LoadOptionsFromBrx) is the record's place in a table of
# 0x28-byte words from 0x2AC880. A host's records are separate globals of another size (16-byte PMFs), and a record that Splat cut in two is one of them, so
# the host cannot step from the first by the index: the staging builds the table of pointers, by the retail address each record's name carries.
OPTION_TABLE_FIRST = 0x2AC880
OPTION_TABLE_END = 0x2BAAE8
OPTION_TABLE_STRIDE = 0x28
OPTION_TABLE_FILE = "data/host_option_table.cpp"
OPTION_RECORD = re.compile(r"^EOPID D_([0-9A-F]{8})\b", re.MULTILINE)


def option_table_unit(text):
    """The source of the table of pointers to the host's option records by retail index, or None when the text defines none."""
    present = {int(match.group(1), 16) for match in OPTION_RECORD.finditer(text)}
    if not present:
        return None
    count = (OPTION_TABLE_END - OPTION_TABLE_FIRST) // OPTION_TABLE_STRIDE
    addresses = [OPTION_TABLE_FIRST + OPTION_TABLE_STRIDE * index for index in range(count)]
    lines = ['// Generated by port/tools/stage_sly2.py: the host option records by retail index.', '#include "eopid.h"']
    lines += ["extern EOPID D_%08X;" % address for address in addresses if address in present]
    lines.append("EOPID *g_host_option_table[%d] = {" % count)
    lines += ["    %s," % ("&D_%08X" % address if address in present else "0") for address in addresses]
    lines += ["};", "int g_host_option_count = %d;" % count]
    return "\n".join(lines) + "\n"


# The retail offsets of the option records (data/brx.cpp: ibGet, ibSet, ibLoad) name a member of the object's class by where retail laid it out; a host's classes
# (a vptr first, wide pointers) lay the same members out elsewhere. The staging reads each header's `/* 0xNN */ type name;` members, makes per struct the pairs
# (retail offset, host offset) and per vtable table the struct its class's constructor takes, and the host looks an offset up by the object's table
# (option_services.cpp, sly2_host_option_offset).
CLASS_OFFSETS_FILE = "data/host_class_offsets.cpp"
CLASS_OFFSET_STRUCT = re.compile(r"^struct (\w+)(?:\s*:\s*(?:public\s+)?(\w+)(?:\s*,[\s\w,]*)?)?\s*\{", re.MULTILINE)  # of several bases the first, which is where the object starts
MEMBER_MACRO = re.compile(r"(?m)^#define[ \t]+(\w+)[ \t]((?:/\*(?s:.*?)\*/|\\\n|[^\n])*\n?)")  # a comment may run over the end of a line
CLASS_OFFSET_MEMBER = re.compile(r"^\s+/\*\s*(0x[0-9A-Fa-f]+)\s*\*/\s+[A-Za-z_][\w \*&:<>,]*?[\s\*&](?!packed\b)(\w+)(?:\[[^\]]*\])*(?:\s*__attribute__\(\([^()]*(?:\([^()]*\))?\)\))?\s*;",
                                 re.MULTILINE)
RECORD_MEMBER = re.compile(r"\*/\s+(?:struct\s+)?([A-Za-z_]\w*)\s+\w+\s*;")  # a member that is one record, not a pointer or an array
POINTER_ARRAY_MEMBER = re.compile(r"\*\s*\w+\[(\d+|0x[0-9A-Fa-f]+)\]\s*;")
CLASS_OFFSET_TABLE = re.compile(r"^void \*(%s)\[(\d+)\] = \{(.*)\};" % VTABLE_NAME, re.MULTILINE)
CLASS_OFFSET_SLOTS = (7, 14, 15)
INSTALLED_TABLE = re.compile(r"\bsly2_host_set_vptr(?:_sized)?\(\s*(\w+)\s*,[^;]*?\b(g_vtable\w+|D_[0-9A-F]{8})\b")
CLASS_CONSTRUCTOR_METHOD = 6  # slot 7 of a table, counted from its first method (slot 1)
FUNCTION_OPENING = re.compile(r"^[^\n;{}()]*\b\w+\s*\([^;{}()]*\)\s*\{", re.MULTILINE)

CLASS_OFFSET_PRELUDE = """// Generated by port/tools/stage_sly2.py: the host offsets of the members the headers annotate with retail's.
#include <stddef.h>
struct ClassOffsetEntry { int retail; int host; int size; };
struct ClassOffsets { const ClassOffsetEntry *entries; int count; const ClassOffsets *base; };
"""


def cplusplus_view(text):
    """The text as a host C++ compile sees it: `__cplusplus` defined, `__mips__` not, other conditions taken as true."""
    known = {"__cplusplus": True, "__mips__": False, "VERSION_EU": False}
    output = []
    stack = []  # (active before this block, this branch's value, whether a branch was already taken)
    active = True
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("#"):
            directive = stripped[1:].strip()
            word = directive.split()[0] if directive.split() else ""
            if word in ("ifdef", "ifndef", "if"):
                condition = None
                names = re.findall(r"\w+", directive[len(word):])
                if word == "ifdef" and names and names[0] in known:
                    condition = known[names[0]]
                elif word == "ifndef" and names and names[0] in known:
                    condition = not known[names[0]]
                elif word == "if" and re.fullmatch(r"\s*defined\s*\(?\s*(\w+)\s*\)?\s*", directive[2:]) and names[-1] in known:
                    condition = known[names[-1]]
                elif word == "if" and re.fullmatch(r"\s*!\s*defined\s*\(?\s*(\w+)\s*\)?\s*", directive[2:]) and names[-1] in known:
                    condition = not known[names[-1]]
                value = True if condition is None else condition
                stack.append((active, value, value))
                active = active and value
                continue
            if word == "else" and stack:
                before, value, taken = stack[-1]
                stack[-1] = (before, not taken, True)
                active = before and not taken
                continue
            if word == "endif" and stack:
                active = stack.pop()[0]
                continue
        if active:
            output.append(line)
    return "\n".join(output)


# The world's lists take the object as an `s32` in some sources: an address on a host.
LIST_ENTRY_AS_WORD = re.compile(r"(\bvoid (?:Append|Remove)DlEntry\w*\(s32 \*, )s32\);")


def widen_pointer_words(staged_root):
    """Widen the parameters, results and variables that hold addresses in 32-bit words (pointer_words.py); the number of words widened."""
    sources = {path: path.read_text() for path in sorted((staged_root / "src").rglob("*.c*")) if path.parent.name != "data"}
    helpers = {Path(name).name for name in (*HOST_HELPER_FILES, *REPLACED_HEADERS)}
    headers = {path: path.read_text() for path in sorted((staged_root / "include").glob("*.h")) if path.name not in helpers}
    changed, words = pointer_words.widen_tree(sources, headers)
    for path, text in changed.items():
        path.write_text(text)
    return words


def widen_object_arguments(staged_root):
    """Give the script bindings pointer-wide variables for their object arguments (object_arguments.py); the number of variables widened."""
    changed, count = object_arguments.widen_objects({path: path.read_text() for path in sorted((staged_root / "src").rglob("*.c*"))})
    for path, text in changed.items():
        path.write_text(text)
    return count


# The script interpreter's own table and the options of the loader: the functions in them return a CRef by value to their caller.
SCRIPT_TABLES = ("data/splice-eval-splice-frame.cpp", OPTION_TABLE_FILE)
RESULT_THUNKS_FILE = "data/sly2_result_conventions.cpp"


def join_result_conventions(staged_root):
    """Join the callers and functions that disagree on where a script value is returned (result_conventions.py); the functions given a second form."""
    sources = staged_root / "src"
    texts = {str(path.relative_to(sources)): path.read_text() for path in sorted(sources.rglob("*.c*"))}
    tables = tuple(table for table in SCRIPT_TABLES if table in texts)
    code = {path: text for path, text in texts.items() if path in tables or not path.startswith("data/")}
    changed, unit, names = result_conventions.join_conventions(code, tables)
    for relative, text in changed.items():
        (sources / relative).write_text(text)
    if unit is not None:
        (sources / RESULT_THUNKS_FILE).write_text(unit)
    return len(names)


def complete_forwarded_arguments(staged_root):
    """Write out the arguments retail's wrappers hand on in registers (forwarded_arguments.py); the number of calls completed."""
    sources = staged_root / "src"
    texts, widened = {}, {}
    for path in sorted(sources.rglob("*.c*")):
        relative = str(path.relative_to(sources))
        if relative.startswith("data/"):
            continue
        text = path.read_text()
        texts[relative], count = LIST_ENTRY_AS_WORD.subn(r"\1sptr);", text)
        if count:
            widened[relative] = texts[relative]
    changed, calls = forwarded_arguments.complete_tree(texts, [path.read_text() for path in sorted((staged_root / "include").rglob("*.h"))])
    for relative, text in {**widened, **changed}.items():
        (sources / relative).write_text(text)
    return calls


def align_c_views(staged_root):
    """Lay the headers' C views out as the host lays out the C++ classes (c_views.py); needs clang, without which nothing compiles anyway."""
    try:
        clang = width_debt.clang_executable()
    except (OSError, RuntimeError, SystemExit):
        return {}
    return c_views.align_c_views(staged_root, clang, cplusplus_view) if clang else {}


def lay_out_player_parts(staged_root):
    """Give the parts of the player a host's layout (jt_parts.py); the number of retail offsets moved. Needs clang, as align_c_views does."""
    try:
        clang = width_debt.clang_executable()
    except (OSError, RuntimeError, SystemExit):
        return 0
    return jt_parts.lay_out_parts(staged_root, clang, cplusplus_view) if clang else 0


def lay_out_unit_views(staged_root, offset_map, class_headers):
    """Lay the units' own views of a class out as the class (unit_views.py), and list those it leaves; the number laid out. Needs clang."""
    try:
        clang = width_debt.clang_executable()
    except (OSError, RuntimeError, SystemExit):
        return 0
    if not clang:
        return 0
    changed, left = unit_views.lay_out_unit_views(staged_root, clang, offset_map, class_headers, cplusplus_view)
    (staged_root.parent / "unit_views_left.txt").write_text("".join("%s %s %s\n" % view for view in left))
    return len(changed)


def without_named_members(body):
    """A class body without the insides of `struct { ... } name;` and `union { ... } name;`: those members belong to `name`, not to the class."""
    opened = []
    for match in re.finditer(r"[{}]", body):
        if match.group() == "{":
            opened.append((match.end(), bool(re.search(r"\b(?:union|struct)\s*$", body[:match.start()]))))
        elif opened:
            start, anonymous_form = opened.pop()
            if anonymous_form and re.match(r"\s*(?!__attribute__)[A-Za-z_]", body[match.end():]):
                body = body[:start] + re.sub(r"[^\n{}]", " ", body[start:match.start()]) + body[match.start():]
    return body


def with_member_macros(text):
    """A header with the macros that hold a class's members (MOUNT_FIELDS, shared by its C and its C++ view) written out where they are used."""
    macros = {match[1]: match[2].replace("\\\n", "\n") for match in MEMBER_MACRO.finditer(text) if CLASS_OFFSET_MEMBER.search(match[2].replace("\\\n", "\n"))}
    if not macros:
        return text
    use = re.compile(r"(?m)^[ \t]*(%s)[ \t]*;?[ \t]*$" % "|".join(map(re.escape, macros)))
    text = MEMBER_MACRO.sub("", text)
    for _ in range(4):  # a derived class's macro may use its base's
        text, count = use.subn(lambda match: macros[match[1]], text)
        if not count:
            break
    return text


def annotated_structs(text):
    """[(name, base or None, [(retail offset, member, its type when it is one value)])] of the structs a C++ view of a source defines at its top level."""
    text = with_member_macros(text)
    blocks = []
    names_seen = set()
    for match in CLASS_OFFSET_STRUCT.finditer(text):
        if match.group(1) in names_seen:
            continue
        names_seen.add(match.group(1))
        depth = 1
        end = match.end()
        while end < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            end += 1
        if depth:
            continue
        members = []
        seen = set()
        blocks_open = []  # whether each open nested block is an anonymous union or struct (its members belong to this struct)
        top_level = []
        for line in without_named_members(text[match.end():end - 1]).split("\n"):
            if all(blocks_open):
                top_level.append(line)
            for character_index, character in enumerate(line):
                if character == "{":
                    blocks_open.append(bool(re.fullmatch(r"\s*(?:union|struct)\s*", line[:character_index])))
                elif character == "}" and blocks_open:
                    blocks_open.pop()
        for member in CLASS_OFFSET_MEMBER.finditer("\n".join(top_level)):
            if member.group(2) in seen or "(" in member.group(0).split("__attribute__")[0]:  # a function
                continue
            seen.add(member.group(2))
            retail = int(member.group(1), 16)
            record = RECORD_MEMBER.search(member.group(0))
            members.append((retail, member.group(2), record.group(1) if record else None))
            array = POINTER_ARRAY_MEMBER.search(member.group(0))
            if array:  # an element is 4 bytes in retail and 8 on a host: each needs an entry of its own
                members += [(retail + 4 * index, "%s[%d]" % (member.group(2), index), None) for index in range(1, int(array.group(1), 0))]
        if members or match.group(2):  # a class that adds no field still leads to its base's
            blocks.append((match.group(1), match.group(2), members))
    return blocks


def with_embedded_members(members, records):
    """The members, each record among them followed by its own: a pointer inside it moves what comes after, so its place alone does not say where
    they are. `records` is {struct: its members}. A record whose header counts from the start of the class that holds it is left as it is."""
    completed = []
    for retail, member, record in members:
        completed.append((retail, member, record))
        inside = [entry for entry in records.get(record, ()) if entry[0] > 0]
        end = min((other for other, _, _ in members if other > retail), default=None)
        if not inside or (retail > 0 and min(offset for offset, _, _ in records[record]) >= retail):
            continue
        for offset, name, kind in with_embedded_members(inside, records):
            if end is None or retail + offset < end:
                completed.append((retail + offset, "%s.%s" % (member, name), kind))
    return completed


def header_records(staged_root):
    """{struct: its members} of the structs the headers define."""
    records = {}
    for header in sorted((staged_root / "include").glob("*.h")):
        for name, _, members in annotated_structs(cplusplus_view(header.read_text(errors="replace"))):
            records.setdefault(name, members)
    return records


def class_offset_tables(blocks, records):
    """The lines that define the offset tables of the structs `blocks` (annotated_structs) names, with the members of the records in them."""
    blocks = [(name, base, with_embedded_members(members, records)) for name, base, members in blocks]
    lines = []
    for name, base, members in blocks:
        if base:
            lines.append("extern const ClassOffsets g_offsets_%s __attribute__((weak));" % base)
    for name, base, members in blocks:
        lines.append("static const ClassOffsetEntry entries_%s[] = {" % name)
        lines += [] if members else ["    {-1, 0, 0},  /* no field of its own */"]
        lines += ["    {0x%X, (int)__builtin_offsetof(%s, %s), (int)sizeof(((%s *)0)->%s)}," % (retail, name, member, name, member) for retail, member, _ in members]
        lines.append("};")
        lines.append("extern const ClassOffsets g_offsets_%s;" % name)
        lines.append("const ClassOffsets g_offsets_%s = {entries_%s, %d, %s};" % (name, name, len(members), ("&g_offsets_%s" % base) if base else "0"))
    return lines


def class_offset_units(staged_root):
    """{relative file: source} of the generated class offset units, and the names of the structs they define."""
    include_dir = staged_root / "include"
    units = {}
    defined = {}
    records = header_records(staged_root)
    for header in sorted(include_dir.glob("*.h")):
        if header.stem.endswith("view") or header.stem.startswith("sly2_host_"):
            continue  # a retail-layout view of a class, or a helper of the host's: not a class the options name
        blocks = annotated_structs(cplusplus_view(header.read_text(errors="replace")))
        if not blocks:
            continue
        lines = [CLASS_OFFSET_PRELUDE, '#include "sly2.h"', '#include "%s"' % header.name] + class_offset_tables(blocks, records)
        defined.update((name, header.name) for name, _, _ in blocks)
        units["data/host_class_offsets_%s.cpp" % header.stem] = "\n".join(lines) + "\n"
    return units, defined


def add_unit_class_offsets(staged_root, defined):
    """Append to each unit the offset tables of the classes only it defines (a class no header has: FRAGILE, ROV, CAMOBJ): their layout is known
    nowhere else. Of the units that define a class of one name, the one that names most members has the table. {class: its base}."""
    best = {}
    for path in sorted((staged_root / "src").rglob("*.cpp")):
        if path.relative_to(staged_root / "src").parts[0] == "data":
            continue
        for name, base, members in annotated_structs(cplusplus_view(path.read_text(errors="replace"))):
            if base and name not in defined and (name not in best or len(members) > len(best[name][2])):
                best[name] = (path, base, members)

    def reaches_header(name):
        visited = set()
        while name in best and name not in visited:
            visited.add(name)
            name = best[name][1]
        return name in defined

    by_unit = collections.defaultdict(list)
    for name, (path, base, members) in sorted(best.items()):
        if reaches_header(name):
            by_unit[path].append((name, base, members))
    records = header_records(staged_root)
    for path, blocks in by_unit.items():
        with path.open("a") as unit:
            unit.write("\n" + "\n".join([CLASS_OFFSET_PRELUDE] + class_offset_tables(blocks, records)) + "\n")
    return {name: base for blocks in by_unit.values() for name, base, _ in blocks}


def first_parameters(sources, defined):
    """{function: the classes of `defined` its definitions and declarations take a pointer to first, in the order they appear}."""
    parameters = collections.defaultdict(list)
    for match in re.finditer(r"\b(\w+)\s*\(\s*(?:struct\s+)?(\w+)\s*\*", sources):
        if match.group(2) in defined and match.group(2) not in parameters[match.group(1)]:
            parameters[match.group(1)].append(match.group(2))
    return parameters


def returned_classes(sources, defined):
    """{function: the first class of `defined` a definition or declaration of it returns a pointer to}."""
    returned = {}
    for match in re.finditer(r"\b(\w+)\s*\*\s*(\w+)\s*\(", sources):
        if match.group(1) in defined:
            returned.setdefault(match.group(2), match.group(1))
    return returned


def derives_from(name, ancestor, bases):
    """Whether class `name` is `ancestor` or derives from it, by {class: its base}."""
    visited = set()
    while name and name not in visited:
        if name == ancestor:
            return True
        visited.add(name)
        name = bases.get(name)
    return False


def refine_class_map(mapping, table_methods, parameters, bases, new_tables=()):
    """Move a table's class down to the one its own methods name. The slots class_offset_map_unit reads may hold an inherited method (an
    explosion that is initialised as any transform), so a method that only this table holds decides: its object is the table's own class,
    when that derives from the class found so far. A table of `new_tables` no class was found for takes any class its own methods name."""
    def depth(name):
        chain = []
        while name and name not in chain:
            chain.append(name)
            name = bases.get(name)
        return chain

    holders = collections.Counter(method for methods in table_methods.values() for method in set(methods))
    for table, current in [*mapping.items(), *((table, None) for table in new_tables if table not in mapping)]:
        named = set().union(*(parameters.get(method, ()) for method in table_methods.get(table, ()) if holders[method] == 1))
        derived = {name for name in named if name != current and (current is None or current in depth(name))}
        deepest = max(derived, key=lambda name: (len(depth(name)), name), default=None)
        if deepest is not None and derived <= set(depth(deepest)):  # two unrelated classes: neither is taken
            mapping[table] = deepest


def installed_classes(sources, defined):
    """{table: class} for the tables a unit puts on an object it declares as a pointer to a class of `defined`; a table that different
    classes are given names none. sources: the text of each unit, as an object's declaration is looked up in its own unit."""
    installed = collections.defaultdict(set)
    for source in sources:
        for match in INSTALLED_TABLE.finditer(source):
            declared = re.findall(r"\b(\w+)\s*\*\s*%s\b" % match.group(1), source[:match.start()])
            if declared and declared[-1] in defined:
                installed[match.group(2)].add(declared[-1])
    return {table: classes.pop() for table, classes in installed.items() if len(classes) == 1}


def class_offset_map_unit(staged_root, defined, unit_bases=None):
    """The source of the table of vtable tables and the structs of their classes, or None. unit_bases: {class only a unit defines: its base}
    (add_unit_class_offsets); such a class is taken where no header's class is, or below the header's class the methods lead to."""
    unit_bases = unit_bases or {}
    source_text = {}
    for path in (staged_root / "src").rglob("*"):
        if path.suffix in (".cpp", ".c") and not path.relative_to(staged_root / "src").parts[0] == "data":
            source_text[path] = path.read_text(errors="replace")
    joined = "\n".join(source_text.values())
    parameters = first_parameters(joined, defined)
    mapping = {}
    table_methods = {}
    bases = {}
    for header in sorted((staged_root / "include").glob("*.h")):
        for match in CLASS_OFFSET_STRUCT.finditer(cplusplus_view(header.read_text(errors="replace"))):
            if match.group(2):
                bases[match.group(1)] = match.group(2)
    for path in sorted((staged_root / "src" / "data").glob("*.cpp")):
        for match in CLASS_OFFSET_TABLE.finditer(path.read_text(errors="replace")):
            items = [item.strip() for item in match.group(3).split(",")]
            # a table may be followed by others in the same array: its own methods end at the first empty slot after the first
            methods = [item.replace("(void *)", "").strip() for item in items[3::2]]
            table_methods[match.group(1)] = methods[:methods.index("0")] if "0" in methods else methods
            for slot in CLASS_OFFSET_SLOTS:
                if 2 * slot + 1 >= len(items):
                    break
                function = items[2 * slot + 1].replace("(void *)", "").strip()
                if not re.fullmatch(r"[A-Za-z_]\w*", function):
                    continue
                if parameters.get(function):
                    mapping[match.group(1)] = parameters[function][0]
                    break
    if not mapping:
        return None
    refine_class_map(mapping, table_methods, parameters, bases)
    if unit_bases:  # by the definitions only: a unit's declaration may name a view of its own
        definitions = "\n".join(match.group(0) for match in FUNCTION_OPENING.finditer(joined))
        unit_parameters = first_parameters(definitions, unit_bases)
        all_bases = {**bases, **unit_bases}
        for table, methods in table_methods.items():  # the class's own constructor names it outright
            constructed = unit_parameters.get(methods[CLASS_CONSTRUCTOR_METHOD], ()) if len(methods) > CLASS_CONSTRUCTOR_METHOD else ()
            if len(constructed) == 1 and (table not in mapping or derives_from(constructed[0], mapping[table], all_bases)):
                mapping[table] = constructed[0]
        refine_class_map(mapping, table_methods, unit_parameters, all_bases, table_methods)
    for table, name in installed_classes(source_text.values(), {*defined, *unit_bases}).items():
        # only a table of the data units can be declared as one; the constructor that stores it knows a derived class the methods do not show
        if table in table_methods and (table not in mapping or derives_from(name, mapping[table], {**bases, **unit_bases})):
            mapping[table] = name
    lines = [CLASS_OFFSET_PRELUDE]
    lines += ["extern void *%s[];" % table for table in sorted(mapping)]
    lines += ["extern const ClassOffsets g_offsets_%s __attribute__((weak));" % name for name in sorted(set(mapping.values()))]
    lines.append("struct ClassMapEntry { void *const *table; const ClassOffsets *offsets; };")
    lines.append("extern const ClassMapEntry g_host_class_offsets[];")
    lines.append("const ClassMapEntry g_host_class_offsets[] = {")
    lines += ["    {%s, &g_offsets_%s}," % (table, mapping[table]) for table in sorted(mapping)]
    lines.append("    {0, 0}};")
    # the options that name their object through a target function (grf 0x2000): the struct the function returns, from its definition
    brx = staged_root / "src" / "data" / "brx.cpp"
    targets = {}
    returned = returned_classes(joined, defined)
    if brx.is_file():
        for entry in re.finditer(r"(?:void \*|unsigned int )D_[0-9A-F]{8}\[10\] = \{(.*?)\};", brx.read_text(errors="replace")):
            words = [re.sub(r"\(void \*\)", "", word).strip() for word in entry.group(1).split(",")]
            if len(words) < 10 or not re.fullmatch(r"[A-Za-z_]\w*", words[9]):
                continue
            try:
                if not int(words[1], 0) & 0x2000:
                    continue
            except ValueError:
                continue
            if words[9] in returned:
                targets[words[9]] = returned[words[9]]
    lines += ["extern const ClassOffsets g_offsets_%s __attribute__((weak));" % name for name in sorted(set(targets.values()) - set(mapping.values()))]
    lines.append("struct TargetMapEntry { void (*function)(); const ClassOffsets *offsets; };")
    lines += ['extern "C" void %s() __attribute__((weak));' % name for name in sorted(targets)]
    lines.append("extern const TargetMapEntry g_host_target_offsets[];")
    lines.append("const TargetMapEntry g_host_target_offsets[] = {")
    lines += ["    {%s, &g_offsets_%s}," % (name, targets[name]) for name in sorted(targets)]
    lines.append("    {0, 0}};")
    return "\n".join(lines) + "\n"


def symbol_addresses(source):
    """{name: address} of the decompilation's symbol files; the first that names a symbol wins."""
    addresses = {}
    for file in SYMBOL_ADDRESS_FILES:
        if (source / file).is_file():
            for name, address in SYMBOL_ADDRESS.findall((source / file).read_text(errors="replace")):
                addresses.setdefault(name, int(address, 16))
    return addresses


def address_of(name, addresses):
    """The retail address a symbol names: from the symbol files, or in the name itself (D_<address>); None otherwise."""
    if name in addresses:
        return addresses[name]
    return int(name[2:], 16) if re.fullmatch(r"D_[0-9A-F]{8}", name) else None


def class_record_words(text, addresses=None):
    """[(address, name, [five words])] of the class records a data file defines (the words as written, casts and all)."""
    found = []
    for match in CLASS_RECORD.finditer(text):
        address = address_of(match.group(1), addresses or {})
        if address is not None and CLASS_TABLE_ADDRESS <= address < CLASS_TABLE_ADDRESS + CLASS_TABLE_SIZE * CLASS_TABLE_COUNT:
            found.append((address, match.group(1), [word.strip() for word in match.group(2).split(",")]))
    return found


def class_table_unit(records, last_record_words, names=None, addresses=None):
    """The text of the generated class table: records is {address: five words}; last_record_words is the BSP class's first five;
    names is {address: the record's symbol} (D_<address> when absent)."""
    records = dict(records)
    names, addresses = names or {}, addresses or {}
    last = CLASS_TABLE_ADDRESS + CLASS_TABLE_SIZE * (CLASS_TABLE_COUNT - 1)
    records[last] = last_record_words
    assert sorted(records) == [CLASS_TABLE_ADDRESS + CLASS_TABLE_SIZE * index for index in range(CLASS_TABLE_COUNT)], "the class table has a gap"
    table = names.get(CLASS_TABLE_ADDRESS, "D_%08X" % CLASS_TABLE_ADDRESS)
    functions = set()
    rows = []
    for address in sorted(records):
        parent, cid, bound, size, factory = [word.replace("(void *)", "").strip() for word in records[address]]
        if not parent[0].isdigit():
            parent = "&%s[%d]" % (table, (address_of(parent, addresses) - CLASS_TABLE_ADDRESS) // CLASS_TABLE_SIZE)
        if not factory[0].isdigit():
            functions.add(factory)
            factory = "(void *(*)(void))" + factory
        rows.append("    {%s, %s, %s, %s, %s}," % (parent, cid, bound, size, factory))
    lines = ['// SPDX-License-Identifier: GPL-3.0-or-later', '// Generated by port/tools/stage_sly2.py: retail\'s class table as one array of host-sized records.',
             '#include "classinfo.h"', 'extern "C" {']
    lines += ["void %s(void);" % name for name in sorted(functions)]
    lines += ["CLASSINFO %s[%d] = {" % (table, CLASS_TABLE_COUNT)] + rows + ["};", "}",
              "/* the aliases below assume this record size (checked by a typedef: the units build as C++98) */",
              "typedef char class_record_size_check[sizeof(CLASSINFO) == %d ? 1 : -1];" % CLASS_HOST_RECORD_SIZE]
    lines += ['#ifdef __APPLE__', '#define SLY2_PREFIX "_"', '#else', '#define SLY2_PREFIX ""', '#endif']
    for address in sorted(records):
        index = (address - CLASS_TABLE_ADDRESS) // CLASS_TABLE_SIZE
        if 0 < index < CLASS_TABLE_COUNT - 1:
            name = names.get(address, "D_%08X" % address)
            lines.append('__asm__(".globl " SLY2_PREFIX "%s\\n.set " SLY2_PREFIX "%s, " SLY2_PREFIX "%s+%d");'
                         % (name, name, table, index * CLASS_HOST_RECORD_SIZE))
    return "\n".join(lines) + "\n"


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

    PLACEHOLDER_CASTS.clear()
    for hit in (address_tables.scan(source) if (source / sly2.MANIFEST).is_file() else []):
        if hit.kind == "cast" and hit.target == "undefined":
            PLACEHOLDER_CASTS.setdefault(hit.file, set()).add(hit.value)
    classified = with_stageable_handlers(classified)
    staged_files, left_out = select_files(classified, read_source)
    staged_data = []
    for file in data_files(source, {row["file"] for row, _ in classified}):
        if LOCAL_ASSEMBLY.search(without_asm_labels(width_debt.without_comments(read_source(file)))):
            left_out[file] = REASON_LOCAL_ASSEMBLY
        else:
            staged_data.append(file)

    class_records, class_names = {}, {}
    addresses = symbol_addresses(source)
    class_names[CLASS_TABLE_ADDRESS] = next((name for name, address in addresses.items() if address == CLASS_TABLE_ADDRESS),
                                            "D_%08X" % CLASS_TABLE_ADDRESS)
    for file in list(staged_data):
        records = class_record_words(read_source(file), addresses)
        if records:
            for address, name, words in records:
                class_records[address] = words
                class_names[address] = name
            staged_data.remove(file)
    class_unit = None
    if class_records:
        last_record = CLASS_LAST_RECORD.search(read_source("data/puffer-slotheap_2bba60.cpp"))
        if last_record is None:
            raise RuntimeError("expected the BSP class record in data/puffer-slotheap_2bba60.cpp")
        class_unit = class_table_unit(class_records, [word.strip() for word in last_record.group(1).split(",")],
                                      class_names, addresses)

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
            text, _ = apply_typed_edits(widen_xfm_padding(text), relative)
        (staged_root / relative).write_text(text)

    for name in HOST_HELPER_FILES[2:]:
        shutil.copyfile(HOST_HELPERS / name, staged_root / "include" / name)
    unit_rewrites = collections.Counter()
    lengths = vtable_lengths(apply_typed_edits(read_source(file), "data/" + Path(file).name)[0] for file in staged_data)  # an edit can join a cut table
    factory_path = source / "config" / "us" / "class_factories.tsv"
    plain_factories = {row["source"] for row in sly2.read_tsv(factory_path) if row["shape"] == "plain"} if factory_path.is_file() else set()
    chain_units = chain_factory_units(source, lengths)
    for file in list(staged_files) + staged_data:
        destination = staged_root / "src" / file
        destination.parent.mkdir(parents=True, exist_ok=True)
        original = read_source(file)
        edited, edits = apply_typed_edits(widen_xfm_padding(original), file)
        if file in chain_units:
            destination.write_text(chain_units[file])
            unit_rewrites["chain factories"] += 1
            continue
        edited, count = without_assembly_functions(edited)
        if count:
            unit_rewrites["functions of assembly left out"] += count
        edited = prefix_asm_labels(edited)
        # the table of factories misses the ones decompiled since: every source of the factories' module that has the shape of one is rewritten
        if file in plain_factories or file.startswith(FACTORY_MODULE):
            edited, count = host_factory(edited, lengths)
            if count:
                unit_rewrites["host class factories"] += count
        if file in HOST_VPTR_FILES:
            edited, count = host_vptr_objects(edited, lengths)
            if count:
                unit_rewrites["host vptr objects"] += count
        edited, count = pass_object_to_base_init(edited)
        if count:
            unit_rewrites["base init arguments"] += count
        edited, count = return_factory_object(edited)
        if count:
            unit_rewrites["factories returning their object"] += count
        edited, count = private_pair_handle(edited, file)
        if count:
            unit_rewrites["private pair handles"] += count
        text, counts = adapt_unit(edited, file)
        if edits:
            counts["typed edits"] = 1
        elif file in TYPED_EDITS:
            counts["typed edits skipped"] = 1
        destination.write_text(text)
        unit_rewrites.update(counts)

    if class_unit is not None:
        (staged_root / "src" / CLASS_TABLE_FILE).write_text(class_unit)
        staged_data.append(CLASS_TABLE_FILE)

    option_unit = option_table_unit(read_source("data/brx.cpp")) if "data/brx.cpp" in staged_data else None
    if option_unit is not None:
        (staged_root / "src" / OPTION_TABLE_FILE).write_text(option_unit)
        staged_data.append(OPTION_TABLE_FILE)

    unit_rewrites["calls given the arguments retail left in registers"] = complete_forwarded_arguments(staged_root)
    unit_rewrites["functions given a second result form"] = join_result_conventions(staged_root)
    if (staged_root / "src" / RESULT_THUNKS_FILE).exists():
        staged_data.append(RESULT_THUNKS_FILE)
    unit_rewrites["object arguments in pointer-wide variables"] = widen_object_arguments(staged_root)
    unit_rewrites["words widened to addresses"] = widen_pointer_words(staged_root)
    unit_rewrites["retail offsets moved to the player's parts"] = lay_out_player_parts(staged_root)
    unit_rewrites["C views laid out as their class"] = sum(len(views) for views in align_c_views(staged_root).values())
    offset_units, offset_defined = class_offset_units(staged_root)
    for relative, text in offset_units.items():
        (staged_root / "src" / relative).write_text(text)
        staged_data.append(relative)
    offset_map = class_offset_map_unit(staged_root, offset_defined, add_unit_class_offsets(staged_root, offset_defined)) if offset_units else None
    if offset_map is not None:
        (staged_root / "src" / CLASS_OFFSETS_FILE).write_text(offset_map)
        staged_data.append(CLASS_OFFSETS_FILE)
        unit_rewrites["units' own views laid out as their class"] = lay_out_unit_views(staged_root, offset_map, offset_defined)

    unit_rewrites["split globals joined"] = len(split_globals.join_all(staged_root))

    drafts = []
    for file in (*HOST_DRAFT_UNITS, *near_miss_drafts(source)):
        draft = source / "nonmatching" / file
        if draft.exists() and not (source / "src" / file).exists():
            destination = staged_root / "src" / file
            destination.parent.mkdir(parents=True, exist_ok=True)
            draft_text, _ = apply_typed_edits(draft.read_text(errors="replace"), file)
            text, counts = adapt_unit(draft_text, file)
            destination.write_text(text)
            unit_rewrites.update(counts)
            drafts.append(file)

    reasons = collections.Counter(left_out.values())
    return {
        "host_drafts": drafts,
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
    if report["host_drafts"]:
        print("  unverified near-miss drafts staged in place of assembly: %s" % ", ".join(report["host_drafts"]))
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
