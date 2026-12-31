<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Native port

The goal is a native Sly 1 PC build using the decompiled game source and
assets from the player's own disc. Start with the
[implementation plan](../docs/port/NATIVE_PC_PLAN.md) for the current pin,
evidence and acceptance criteria.

## Build and run

The Linux/i386 SDL3 launcher is the development baseline. Follow the build
commands and local dependency notes in the plan. The verified historical
baseline used decomp `91de6fc6`. Migration to `5026fbf02` is in progress and
its native link and gameplay remain unverified.

The launcher target is `port_native_sdl_host32`. The executable takes the
US retail ELF and ISO or BIN as its two arguments. Keep all retail files,
generated sources and captures outside version control.

## Architecture

Compile staged decompiled C++ for the host, with port-only adaptations in
`port/`. SDL3 handles the window and input, and native OpenGL handles
world rendering. The separate `port_native` guest runtime and VU
interpreter are diagnostic infrastructure. See [design](../docs/port/DESIGN.md)
and [asset preparation](../docs/port/ASSETS.md).

Automated game runs require approval under [CONTRIBUTING](../CONTRIBUTING.md).
Run the asset-free repository checks before requesting a game run.

## Sly 2

The native 64-bit Sly 2 port is built with `port/tools/build_sly2.py`. Where it stands is in
[SLY2_PROGRESS.md](../docs/port/SLY2_PROGRESS.md), and what was played is in
[SLY2_COVERAGE.md](../docs/port/SLY2_COVERAGE.md).

`port/tools/sly2.py status` reports Sly 2's matching coverage from sly2-decomp's committed ByteMatch
reports: matched C, unmatched C, permanent blockers and original data, by category and unit.

```sh
python3 port/tools/sly2.py status [--version us|eu] [--source /path/to/sly2-decomp]
```

`port/tools/stage_sly2.py` is the skeleton of Sly 2's host build: it copies the plain C of
`sly2.py hostable` into an ignored tree, applies keyed rewrites to the copy (pointer-wide
`sptr`/`uptr`, no retail layout assertions or `sizeof`-based padding, stubbed EE helper headers)
and, with `--check`, compiles every staged unit syntax-only for x86-64 without `__mips__`:

```sh
python3 port/tools/stage_sly2.py --source /path/to/sly2-decomp --out build/port/sly2 --check
```

`port/sly2/host/` holds the host versions of Sly 2's 39 shared EE helpers (`ps2inline.h`,
`vu0inline.h`): portable C over the PS2 vector-unit float model of `port/common/ps2_float.h`
(truncation, no NaN or infinity), written from the operations sly2-decomp's headers describe.
Staging puts them where the decompilation's helper headers were, so the files that use them
compile on a host; the functions link against `ps2_float_c.cpp`. `tests/test_sly2_host_helpers.py`
builds and runs them natively.

`port/sly2/host/kernel.{h,cpp}` are host versions of the EE kernel calls Sly 2's matched C makes
through its syscall stubs (the `system` blockers): threads, semaphores, interrupt handlers, the cycle
counter. Scheduling is deterministic: one guest thread holds the token and it changes hands only inside
a kernel call, by priority (lower number first, FIFO within a priority), and an interrupt runs its
handlers at a kernel-call boundary. `sly2.py services` reports how many of the system blockers the
matched C references and which of those the host still lacks. `tests/test_sly2_host_kernel.py` runs
35 scenarios (scheduling, the SIF, OSD and GS calls of `sdk_services.{h,cpp}`, and the backfills of `backfills.{h,cpp}`) in separate processes (they also run clean under ThreadSanitizer). The
kernel also has a timer thread for blocking delays. Retail's address-named SDK functions the decompilation has
not named yet are implemented where their meaning is clear: the critical-section pair `func_00239450` and
`func_002394A0` (interrupts off and back on, 26 sources), the timed delay `func_00235518`, the interrupt-guarded
`DisableIntc` and `DisableDmac` wrappers, the cache routines and the kernel-patching routines (nothing on a host).

`pad_services.{h,cpp}` and `pad_source.{h,cpp}` replace Sly 2's SDK pad library (the first IOP client API replaced) with
one host DualShock 2 fed by the port's `Pad`; `tests/test_sly2_host_pad.py` replays the game's own negotiation against it.

`memcard_services.{h,cpp}` replace Sly 2's memory card library with a card that is a directory on the host;
`tests/test_sly2_host_memcard.py` runs 15 scenarios (open modes, reads and writes, directory listings and paging, a full
card, an unformatted card, the handle limit, path safety, and `Format` that only wipes a directory made as a card).
`tests/test_sly2_card_game_code.py` runs the game's own staged card code (needs a sly2-decomp checkout) against it.

`cd_services.{h,cpp}` replace Sly 2's CD library with reads from the disc image (cooked or raw, through `runtime/disc_reader.cpp`, which Sly 1 shares);
`tests/test_sly2_host_cd.py` builds synthetic images and replays the game's read loop and its disc check.

`tests/test_sly2_frame_loop.py` runs the game's DMAS and SwapGsBuffers on a guest thread with the driver, the device, the bridge and the window,
showing a moving triangle frame by frame (`SLY2_SHOW=1` to watch).

`heap.{h,cpp}` are the game's heap for a 64-bit host: one registered block the game's typed allocator runs over;
`tests/test_sly2_heap_game_code.py` runs the game's software heap, stack heap and `__builtin_new` on it.

`display_driver.{h,cpp}` are the GS's vertical blank (field bit, INTC cause 2) and the frame flip (the DISPFB registers changed); the
game's own `SwapGsBuffers` runs against it in `tests/test_sly2_display_driver.py`. `gs_services.{h,cpp}` are the GS path calls.

`display_window.{h,cpp}` open a window with the direct renderer behind the GIF channel; `tests/test_sly2_display_window.py` draws a triangle
from the game's own DMAS into a hidden window on the GPU and reads the pixels back (`SLY2_SHOW=1` shows it).
`tests/test_sly2_frame_oracle.py` draws whole scenes the same way and compares every pixel with a reference rasteriser
(`port/tools/frame_compare.py`); `SLY2_FRAME_ARTIFACTS=<dir>` writes PNGs of a failing scene.
`macos_app.cpp` gives `platform/window.cpp` the two macOS functions this repository does not carry.

`direct_display.{h,cpp}` connect that hook to `renderer/direct`'s GIF interpreter, which turns the packets into draws (no GL call);
`tests/test_sly2_direct_renderer.py` builds the renderer sources and checks a triangle and a sprite from the game's own DMAS.

`gs_bridge.{h,cpp}` feed the GIF channel's packets to the Sly 1 runtime's GIF parser, which decodes them into vertices and offers
them to a renderer hook; `tests/test_sly2_gs_bridge.py` runs a triangle and a sprite from the game's own DMAS through it.

`dma_address.{h,cpp}` give the DMA its view of memory (registered regions, synthetic 31-bit addresses, a trap for a pointer in none) and walk
the GIF channel's chains into a sink; `tests/test_sly2_host_dma.py` tests it and `tests/test_sly2_dma_game_code.py` runs the game's own `DMAS` through it.

`mmio.{h,cpp}` and `include/sly2_host_mmio.h` are the register model: the SDK's fixed-address hardware accesses (DMA, interrupt
controller, GS) go to a block of host memory that a device thread drives; `tests/test_sly2_host_mmio.py` tests it and
`tests/test_sly2_mmio_game_code.py` runs the game's own DMA and GS setup against it.

`sound_services.{h,cpp}` execute the sound library's commands in a module that makes no sound (see `docs/port/SLY2_HOST_BOUNDARY.md`);
`tests/test_sly2_host_sound.py` tests it and `tests/test_sly2_sound_game_code.py` runs the game's own wrappers against it.

`varargs.cpp` and `include/sly2_host_varargs.h` give the game's variadic functions the EE's 8-byte argument slots from the
host's own `va_list`; `tests/test_sly2_host_varargs.py` covers formats, `*` widths, `long long`, doubles and pointer lists.
`tests/test_sly2_printf_game_code.py` runs the game's own printf core (`sdk/fun_00235b08.c`) on those slots and compares 12
formats with the host's snprintf (the float formatter is not matched yet, so no `%f`).

[docs/port/SLY2_HOST_BOUNDARY.md](../docs/port/SLY2_HOST_BOUNDARY.md) records where the Sly 2 host replaces the
console (the IOP at its clients, the kernel by `kernel.cpp`) and what is left to decide.

`port/tools/link_report.py` is the measure of how far Sly 2's staged code is from linking: it stages (data files
included), compiles every unit to an object, and counts the symbols a link would need that nothing defines, each classified
by what sly2-decomp records (linkage mismatch, data, blocker, a unit that failed, no matched C yet, unknown). `--stubs`
writes traps for the missing functions (`port/sly2/host/trap.cpp` stops the run naming the first one called), so a link can
close before every function exists. `--aliases` writes tail-jump aliases that settle the linkage mismatches (where the
code calls a function by its C name and the definition was compiled as C++, or the reverse), made only where there is
one candidate:

```sh
python3 port/tools/link_report.py --source /path/to/sly2-decomp --out build/port/sly2-link [--tsv missing.tsv] [--stubs traps.c] [--aliases aliases.c]
```

`sly2.py hostable` sorts the matched C by what a host build needs from the port (plain C, C that uses
the shared inline-assembly helpers, blockers) and `--tsv FILE` writes the classified function list
for the staging step to read:

```sh
python3 port/tools/sly2.py hostable [--source /path/to/sly2-decomp] [--tsv build/port/sly2-hostable.tsv]
```

`port/tools/width_debt.py` measures how far the decomposition is from compiling
for 64-bit pointers (the shipping target; i386 is only the bootstrap). It
compiles every unit with Clang, syntax only, for x86-64 against an i386
control, and reports pointer casts, narrowing, failing `check_X` layout
assertions and raw-offset reads, with `sptr`/`uptr` as they are and widened.
It writes nothing into the checkout:

```sh
python3 port/tools/width_debt.py [--game sly1|sly2] [--source /path/to/the-decomp] [--json]
```

`--game sly2` reads a sly2-decomp checkout (about 100 seconds for its 4,697 units).

The port compiles its own staged copy of the decomposition, not the checkout. To measure
what its rewrites still leave (with `host_abi64.h`, the 64-bit twin of `host_abi.h`):

```sh
python3 port/tools/compile_decomp_host32.py --source /path/to/sly1-decomp --out build/port/host32 --stage-only
python3 port/tools/width_debt.py --staged build/port/host32/staged
```

It is a planning/status tool, not a host build.

## Documentation

- [Implementation plan and verification](../docs/port/NATIVE_PC_PLAN.md)
- [Approved reuse and credits](../docs/port/SLY1_NX_REFERENCE.md)
- [Historical investigations](../docs/port/history/README.md)
