# The native port

The port will run the decompiled game natively on Windows, macOS and Linux,
with the game's data read from your own disc. The current architecture and
staged plan are in [docs/port/DESIGN.md](../docs/port/DESIGN.md) and
[docs/port/ROADMAP.md](../docs/port/ROADMAP.md).
The [OpenRAC reuse plan](../docs/port/OPENRAC_REUSE.md) explains the native
port pattern and marks the current hardware-model launcher as experimental,
not the target gameplay architecture.

The raw-disc tools recover standalone VAG audio samples and extract the
NTSC-U executable's 46 catalogued resource ranges. The catalog tool can also
decode all ranges with the retail LZ routine. The native launcher serves exact
catalog sector ranges from the extracted files on later runs and reads other
ranges from the ISO. Usage and limits are in
[docs/port/ASSETS.md](../docs/port/ASSETS.md).

The first port tool inspects the decompilation's committed sources and reports
matching coverage:

```sh
python3 port/tools/sly1.py status --source /path/to/sly1-decomp
python3 port/tools/sly1.py status --version eu --json
```

`port/tools/sly2.py status` does the same for Sly 2 from sly2-decomp's committed ByteMatch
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

It is a planning/status tool, not a host build. The host build and its current
limits are described in [the port roadmap](../docs/port/ROADMAP.md).

Host generation can be run with `python3 port/tools/sly1.py hostgen`; it
defaults to `--asm off`. The CMake `port_hostgen` target now explicitly keeps
assembly translation off. Use `--asm on` only for a separate research output;
do not make that output a dependency of the playable port. Generated sources
stay in the ignored build tree, separate from matched decomp source and
port-only backfills.

The `port_native` launcher still links generated code to the experimental
guest-memory and PS2-device runtime. Its visible memory-card prompt is not a
native service implementation or a playable milestone. The target gameplay
architecture is compiled Sly C/C++ with native host services and renderers;
see the [architecture correction](../docs/port/OPENRAC_REUSE.md).

Older forced-level and VIF/GS findings describe the experimental guest-runtime
path only; see the dated history in the [roadmap](../docs/port/ROADMAP.md).
Port-only C backfills stay under `game/sly1-us/hand/native_c/` or
`game/sly1-us/native/`, outside `sly1-decomp`.

## Current native status (2026-11-28)

The sibling `sly1-decomp` checkout is current with upstream `91de6fc6`
(2026-11-26):
4,807/4,807 US functions and 100% of code matched; 99.97% of data matched.
That coverage is not native-host readiness. The match includes 311 original
assembly functions, and the host build needs port-only replacements and native
services.

The latest decomp update removed incompatible callback casts and reordered
float parameters to match their callers across 15 shared functions. This is
valuable source cleanup, but it also invalidated several host-generation
rewrites that expected the old cast signatures. The adapter is being refreshed
to leave the new, type-correct calls intact; keep these compatibility edits in
`port/tools/compile_decomp_host32.py`, never in the matched sibling source.

With process-local menu input, the host32 build reaches Paris gameplay state
and advances game frames. Native OpenGL receives level meshes and textures
and displays sky, water, buildings and roofs. A fresh post-draw capture also
shows a small, fragmented Sly silhouette near the edge of the frame. The scene
is badly distorted and incomplete, and Sly is not confirmed controllable; this
is not playable. The graphics blocker is scene composition: some native draws
extend outside clip space and visible gaps remain unattributed. Existing
captures do not justify a default projection or culling change. Keep graphics
work on native OpenGL, not the PlayStation VU renderer. Keep host-only function
replacements separate from matched decompilation and retire them when
equivalent functions are decompiled.

The direct host32 build enables the native OpenGL world renderer by default;
the VU NDC diagnostic renderer remains disabled. This makes the intended
renderer the normal host32 configuration instead of requiring a special CMake
toggle.

Current evidence and next steps are in the [playable TODO](../docs/port/PLAYABLE_TODO.md),
[graphics handoff](../docs/port/SLY_GRAPHICS_HANDOFF.md), and
[port roadmap](../docs/port/ROADMAP.md). Older dated findings in those files
are investigation history; use their latest checkpoint sections for status.

Keep functional behavior replacements in `game/sly1-us/native/` or
`game/sly1-us/hand/native_c/`, separate from matching decompilation. Retire
each replacement when equivalent hostable decomp C is available. The older
guest-memory/device-model launcher remains research scaffolding and is not
the target gameplay architecture.

To translate the selected assembly functions into the native build output
directly, hostgen also supports:

```sh
python3 port/tools/sly1.py hostgen --asm on --native-asm   --source /path/to/sly1-decomp   --asm-source /path/to/sly1-decomp-with-asm
```

Without `--native-asm`, `--asm on` writes a separate research output. In
either mode the configured `asm.only` list limits translation to the selected
functions listed in `hostgen.json`.

Port-side replacements are listed in `game/sly1-us/libraries.tsv`, with their
native implementations in the runtime. The `extra_entries` list in
`game/sly1-us/hostgen.json` identifies additional retail assembly entry points
needed by the port. A matching entry supplied by the decompilation takes
precedence over that list. Some launcher paths still contain guest-addressed
EE/DMA/VIF/VU/GS compatibility services from the earlier startup experiment;
they are diagnostic scaffolding, not the target gameplay architecture.

Remaining playable milestones include coherent native scene rendering,
visible and responsive Sly, collision/gameplay, title flow, audio and saves.
See the [roadmap](../docs/port/ROADMAP.md) for the release gates.

OpenRAC's port design and its own authored code may be used with the credit
required by [the sourcing policy](../docs/policy/SOURCING.md#openrac). Sly's
code and behavior are researched independently from retail.

Everything here is AGPL-3.0-or-later ([LICENSE.md](../LICENSE.md)).
