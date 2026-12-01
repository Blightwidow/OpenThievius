<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Sly 2: where the host replaces the console

Measured at sly2-decomp `main` `52cb69b` (2026-11-29) with `port/tools/sly2.py` and a count of the SDK's named
functions that non-SDK source files mention. The design follows [DESIGN.md](DESIGN.md): replace the console's library
boundaries with native services, and do not model the EE, IOP, DMA or GS as the gameplay path.

## The IOP is replaced at its clients

The game reaches the IOP through the SDK's SIF and RPC layer, which is matched C sitting on five calls (`sceSifSetDma`,
`sceSifDmaStat`, `sceSifStopDma`, `sceSifGetReg`, `sceSifSetReg`). Those five are used by two things only: the boot
sequence that reboots the IOP and loads its modules, and the movie audio path (`CQueueOutputIop_SendToIop`). The rest of
the game uses the SDK's *client* APIs, so those are where native services go:

| Domain | SDK functions the game's code calls | Replaced by |
|---|---:|---|
| Sound (`snd_*`) | 22 | a sound module that executes the library's commands (`sound_services`); audio output to follow |
| Memory card (`sceMc*`) | 10 | save files on the host |
| Pad (`scePad*`) | 10 | the port's input (`port/platform/pad`) |
| CD (`sceCd*`) | 4 | reads from the disc image |
| Graphics synchroniser (`sceGs*`) | 9 | the renderer |
| MPEG (`sceMpeg*`) | 4 | a host decoder |
| DMA (`sceDma*`) | 3 | the renderer's submission path |
| Config (`sceScf*`) | 2 | the OSD word of `sdk_services.h` |

130 named SDK functions are called from outside `src/sdk`; the rest of that count is libc and runtime functions (math,
`qsort`, `exit`, exception handling) and engine classes that sly2-decomp keeps in the `sdk` unit. Until a client is
replaced, the SIF layer under it answers as a machine with no IOP (`port/sly2/host/sdk_services.h`): no transfer is
queued, none is pending, and the two handshake registers are storage.

## What the host runs instead of the kernel

`port/sly2/host/kernel.{h,cpp}` replaces the EE kernel calls (threads, semaphores, interrupt handlers, the cycle
counter, a timer for delays) with a deterministic scheduler, and `sdk_services.{h,cpp}` the small SDK calls for the
OSD configuration, the GS interrupt mask, the video mode and the SIF registers. `sly2.py services` reports what is left.

`pad_services.{h,cpp}` is the first client API replaced: the SDK's pad library (which binds IOP servers, sends requests
through SIF RPC and reads frames the IOP writes) is replaced at the calls the game makes, `scePadInit` through
`scePadSetActDirect`. One DualShock 2 is present at port 0 slot 0, in analog mode, with two actuators and pressure mode, and
requests complete at once. The values it returns are the ones the game's own negotiation (`src/joy/InitJoy_file.cpp`,
`UpdateJoy`) accepts: mode ids 4 and 7, an actuator count of 2 with descriptors `{1, 2, 0}` and `{1, 1, 1}`, pressure
mode supported, and a state of 6 when a pad is present. `pad_source.{h,cpp}` connects it to the port's
`openrac::platform::Pad`, which fills the 32-byte read buffer and takes the rumble back; the platform layer installs it
with `sly2::host::use_platform_pad`.

`memcard_services.{h,cpp}` replaces the memory card calls (`sceMcGetInfo` through `sceMcSync`) with a card that is a
directory on the host, one per port and slot. The game's own save code (`src/memcard`) fixes the protocol: a call starts a
command and returns 0 when it is queued, and `sceMcSync` reports the command number and its result, which
`McErrorFromResult` maps to the game's error codes; the host's results are the numbers that map to the right ones (0 or a
count or a handle, -2 not formatted, -3 full, -4 not found, -5 refused or no card, -6 directory not empty, -7 too many files
open). A card holds directories and files in 1 KiB clusters (8192 by default; the game wants about 100 KB free), a file is
reported with the attributes the game's slot check accepts, and a marker file means `sceMcFormat` can only wipe a
directory the port made as a card. The port inserts a card with `sly2_host_memcard_insert`.
`tests/test_sly2_card_game_code.py` builds the game's own card code (17 staged units) against this card and
replays a save, a load, a listing and a delete, a card pulled out and put back, a missing card, an unformatted card and a full one.

`cd_services.{h,cpp}` replaces the CD calls (`sceCdRead`, `sceCdSync`, `sceCdGetError`, `sceCdBreak`, `sceCdMmode`,
`sceCdGetDiskType`, `sceCdDiskReady`, `sceCdGetReadPos`, and the address-named aliases the retail symbol table gives them at
their call sites) with reads from the player's disc image, cooked (2048-byte sectors) or raw (2352, Mode 1 or Mode 2), through the image reader shared with the Sly 1 port (`runtime/disc_reader.cpp`; also raw images with the 150-sector pregap).
The game's own code fixes the conventions: `sceCdRead` returns 1 when a read is accepted and 0 when not (the game syncs, reads
the error and tries again, so with no disc it retries until one is opened), `sceCdSync(0)` waits and returns 0 and any other
mode returns 1 while a read runs (reads finish at once here), and `sceCdGetDiskType` must return `0x14`, a PS2 DVD. Reading
the real image also makes the game's disc check (`UpdateCd` reads one sector and compares a sum over it) pass.

`sound_services.{h,cpp}` answers the sound library (989snd). Its client in `src/sdk` batches commands into buffers, sends
them to the IOP by SIF RPC and reads the results from buffers the IOP writes by DMA; the batching and callback tables live in
data the decompilation types as 32-bit words, so staging leaves the transport (10 files: start, flush, returns, bank load,
the no-wait and waiting senders, the CD sync, and the data) out and the host defines it. The game's own wrappers stay: each
packs its arguments into a command (`snd_PlaySoundVolPanPMPB` is command 0x3B with six ints, `snd_SetMasterVolume` 9,
`snd_StopSound` 0x15, and so on) and calls the transport. The module makes no sound and executes every command at once:
a play gives a new sound handle and the sound has already finished when asked (`snd_SoundIsStillPlaying_CB` reports 0, so
nothing in the game waits for a line nobody hears), a bank load gives a new bank number, the master volume reads back what
was set (0x400 at the start), and a command's callback is called with its result by the next `snd_FlushSoundCommands`.
Every command also goes to an observer (`sly2_host_sound_set_observer`), which is where a mixer on `platform/audio` connects:
what the commands mean for the audio (voices, banks as the sound module loads them from the disc, sequencing) is the next
step, and needs the bank formats, which the decompilation does not carry. Two of the wrappers (`snd_SoundIsStillPlaying_CB`,
`snd_SendIOPCommand21`) pass the callback and its argument as ints, so staging types them. `tests/test_sly2_sound_game_code.py`
builds the game's wrappers against the module, and `tests/test_sly2_host_sound.py` tests the module alone.

`backfills.{h,cpp}` holds the port-only versions of assembly functions in the game's and SDK's code that touch the
hardware: the game clock's start-up (`StaticInitClock`, which reads the cycle counter and calls `InitClock`) and the
handlers of hardware nothing raises on a host (the VIF1 interrupt, the MPEG output queue's write into the IPU, the SIF
command callback).

Five referenced blockers are still open, each for a reason: `func_00239598` (searches kernel memory; its caller loops
until two searches agree), `func_00235478` (the SDK's interrupt-context completion notifier over its own ring buffer and
semaphore, to go with the IOP replacement), `func_00239F28` and `AddIntcHandler2` (the alarm and timer module), and
`sceGsSetDefClear` (builds a GS clear packet, which belongs with the renderer's packet design).

Left on purpose, to be replaced as modules rather than function by function:

- the SDK's **kernel patching** (`InitExecPS2`, `InitAlarm` and their kin copy code into kernel memory and install syscall
  handlers). The OSD word is stored as written, so the SDK's own check, `PatchIsNeeded`, says no patch is needed;
- the SDK's **alarm and timer module** (`func_00239F28` and the code around it programs the EE timer registers and an
  interrupt handler directly), whose job `SetAlarm` and the kernel's timer thread do on a host;
- the **IOP reboot** (`func_00239198`), which has nothing to reboot.

The SDK also reads and writes hardware registers directly in matched C: the DMA channels and controller (`0x10008000` to
`0x1000E0FF`), the interrupt controller (`0x1000F5xx`), the IPU (`0x10002000`), the timers and the GS (`0x12000000`,
`0x12001000`), in 50 source files. A 64-bit macOS host cannot map those addresses, so the decision is taken: a device model.
Staging rewrites every cast of a constant in that space, `(volatile u32 *)0x1000F590`, to the same place in one block of host
memory (`SLY2_MMIO(0x1000F590)`, `include/sly2_host_mmio.h`; the block is a zero-filled global, so the data tables that hold
register addresses can hold it too), 175 sites in all, and `mmio.cpp` gives the block its behaviour. The table of the DMA
channels' register blocks holds pointers into it, and `sceDmaGetChan` and the variables that keep its result are pointers.

The device is a thread that watches the ten channels. When the game sets `STR` in a channel's `CHCR`, it runs the channel's
handler (`sly2_host_dma_set_handler`: where the GIF channel will feed the renderer), clears `STR`, sets the channel's bit in
`D_STAT` and raises its DMAC interrupt in the kernel model; a channel with no handler finishes at once and moves nothing. The
GS display registers the game writes are read back for the display. `tests/test_sly2_mmio_game_code.py` builds the game's own
`sceDmaReset`, `sceDmaPutEnv`, `sceDmaGetChan` and `sceGsPutDispEnv` against it, and `tests/test_sly2_host_mmio.py` tests the
device alone.

### DMA addresses

A DMA tag holds its buffer's address in 31 bits and the transfer call takes the first tag as an `s32`, so a host pointer cannot
go in. The port keeps the tags in the console's format (a tag's second doubleword can carry VIF codes, so there is no room for a
wider address, and the renderer keeps reading what Sly 1's reads) and translates at the boundary (`dma_address.{h,cpp}`):

- every region of host memory a transfer may read is **registered once** (the game's heap, the program's data and bss, which
  registers itself on first use, and the host's 16 KB scratchpad, which answers at `0x70000000` as on the console) and gets a
  range of synthetic 31-bit addresses below `0x70000000`, in registration order, 64 KB aligned;
- `DMA_ADDRESS(pointer)` (`sly2_host_dma_address`) gives the address and `sly2_host_dma_pointer(address)` the way back; a pointer in no region is a
  **trap that names it**, not a wrong address; a region is contiguous, so there is no edge to cross;
- the decompilation names the sites that write a pointer into a tag (`AddDmaRefs`, `AddDmaCall`, `DMAS_DetachCopy`, `func_00241728`)
  with its `DMA_ADDRESS` macro (`include/ee.h`, the identity on the console, since `80813d5`); `sly2_host_ee.h` defines it as
  `sly2_host_dma_address`, and staging appends an include of it to the staged `types.h`;
- the GIF channel's handler (`sly2_host_gif_attach`) walks a chain from `TADR` in these addresses (cnt, next, ref, refs, call, ret,
  refe, end, the scratchpad flag in bit 63, the two-deep call stack) or a normal-mode run, and hands each run of quadwords to a
  sink: where `renderer/direct` connects.

`tests/test_sly2_host_dma.py` tests the translation and the walk, and `tests/test_sly2_dma_game_code.py` builds the game's own
`DMAS` (`AddDmaCnt`, `AddDmaRefs`, `AddDmaCall`, `AddDmaEnd`, `Detach`) and its `func_00241728` and runs the chain through the device
into a sink.

`gs_bridge.{h,cpp}` connects the sink to the Sly 1 runtime's GIF parser (`runtime/gs_stream.cpp`, built unchanged): each run of
quadwords goes to `openrac_guest_gif_stream_write_from`, which decodes the GS register writes into native vertices (a triangle
is three, a sprite two triangles) and hands the packet on to a renderer, a hook (`sly2_host_gs_set_renderer`) that
`runtime/sdl_renderer.cpp` or the direct renderer fills in. The parser keeps the GS status register in guest memory at
`0x12001000`: `openrac_guest_base` is placed so that base plus that address is the register block's GS page, and the parser's GS
interrupt (cause 0) is raised in the kernel model. `tests/test_sly2_gs_bridge.py` sends a triangle and a sprite through the
game's own `DMAS`, `func_00241728`, the device and the parser and checks the vertices.

`direct_display.{h,cpp}` is the first renderer on that hook: it feeds the packets to `renderer/direct`'s `GifInterpreter`, the part
of OpenRAC's direct renderer that reads GIF tags and register writes and makes draws (vertices in normalised device coordinates, one
GPU state per draw, the texture pool for image uploads) without any GL call. `tests/test_sly2_direct_renderer.py` builds the renderer
sources and the game's own `DMAS`, `func_00241728` and the device, sends a triangle and a sprite, and checks the draw: a triangle at
the packet's coordinates is one draw of three vertices with the colour the packet set, a sprite one draw of two triangles. Drawing
them is the interpreter's `DirectRenderer` with a window and a GL context (`platform/window`, `runtime/sdl_renderer.cpp`'s setup),
which is the next step.

`display_window.{h,cpp}` is the window: SDL's window and OpenGL context (`platform/window`), the texture pool and the direct renderer.
The device thread queues the packets the game's chains carry; `present()` on the GL thread draws them into a frame of the window's
size and copies it to the window, so a frame can be read back whatever the window's state (`read_pixel`, between the draw and the
swap). `tests/test_sly2_display_window.py` opens a hidden window on this machine's GPU (an Apple M5 Pro, OpenGL 4.1 over Metal),
sends a triangle from the game's own `DMAS` through the device, the bridge and the renderer, and reads the pixels: the triangle's
colour inside it and black outside; with no primitive the frame stays black. It skips where there is no window or no SDL3. Run it
with `SLY2_SHOW=1` for a visible window (raised to the front) that draws the same triangle for five seconds, or with
`SLY2_FRAME_OUT=<file>` to dump the frame as drawn (a line `width height`, then RGBA rows) for a picture of it. (A sprite that this
test once sent came out as a quarter of its rectangle. That was the test's window offset, which put the sprite's centre at the
picture's corner; with the console's usual offset, the middle of the 4096 square at the picture's middle, a sprite is whole.)

`tests/test_sly2_frame_oracle.py` compares whole pictures. A scene is a list of GS register writes; the program sends it down the
same path (the game's `DMAS`, `func_00241728`, the device, the bridge, the renderer) into a hidden window and writes every pixel of the
frame out. `port/tools/frame_compare.py` computes the picture the chip would make from the same writes, from the public hardware
description and not from the renderer (a vertex is a 12.4 coordinate less the window offset, a pixel is sampled at its centre, a flat
triangle takes its last vertex's colour and a sprite its second's, alpha blends as `(Cs - Cd) * As / 128 + Cd`), and the two agree to
three levels everywhere but within three quarters of a pixel of a primitive's edge. The scenes are a flat triangle, a Gouraud
triangle, a sprite, two overlapping sprites, a scissored sprite, a blended sprite, a textured sprite (an 8 x 8 texture sent by IMAGE
packets to a block, selected with TEX0_1, drawn as a decal with nearest sampling), a textured triangle (uv interpolated affinely) and an
8-bit texture with its palette (indices sent as format 0x13, a 16 x 16 palette stored with entries 3 and 4 bits apart swapped, CLD 1) on a
sprite and on a triangle, and the renderer's rule that leaves out an
opaque untextured sprite filling a whole-frame scissor (400 lines or more, or 200 to 240 in the low-resolution mode) is pinned as a
scene of its own: the renderer clears the frame itself, so the game's clears and fades are dropped. A frame twice the picture's size
(a Retina display) is compared at its own resolution. When a scene fails, the message says how many pixels differ and the box they lie
in; with `SLY2_FRAME_ARTIFACTS=<directory>` set, three PNGs per failed scene are written: the frame, the reference (grey where the
comparison skips) and the differences in red. A new scene is a function in the test that adds primitives to a `Scene`;
`tests/test_frame_compare.py` tests the reference and the comparison themselves without a window. The textured scene found a real bug: the
renderer makes a texture's GL object at its first use, and a draw that reads one texture binds the placeholder to the second unit, so
the placeholder (never used before) was made then and bound over the draw's own texture on unit 0; the sprite came out as the
placeholder's magenta and black. `DisplayWindow::open` now makes the placeholder's GL texture up front. The palette scenes passed on the first run and fail when the scene's swizzle is left out (the test bites). Not covered yet: 4-bit
textures, perspective-correct texturing (ST and Q), texture modulation by a vertex colour, fog, depth testing with a test other than "always", and
render targets.

### The display driver

`display_driver.{h,cpp}` is the GS's timing and the game's frame flip. A thread ticks at the display rate and does what the GS does
each vertical blank: it toggles the field bit of the status register (CSR bit 13, which the game reads to pick the field it draws),
sets the vertical-blank flag (bit 3), notes whether the DISPFB registers changed since the last tick (the game swapped buffers: a frame
is finished) and raises INTC cause 2 in the kernel model. The game's own handler (`VBlankS_Interrupt`) then signals the semaphore
`SyncVBlank` waits on. `pump()`, on the thread that owns the window, waits for a tick and calls the presenter
(`DisplayWindow::present`) when a frame finished. `gs_services.{h,cpp}` give the two GS path calls (`sceGsResetPath`, and
`sceGsSyncPath`, which waits for the GIF channel's transfer and times out).

Staging counts the two handlers (`VBlankS_Interrupt`, `ResetGs`) as plain, so the game's whole GS and frame file is staged now
(`StartupGs`, `SwapGsBuffers`, `SyncVBlank`, `GS_Interrupt`, `ClearFrameBuffers` ...). `tests/test_sly2_display_driver.py` runs the game's
own `SwapGsBuffers`: four swaps take at least three ticks (each waits in `SyncVBlank` for the vertical blank), the frame counter reaches
four, the driver sees the DISPFB change and `pump` shows a frame; with no swap no frame is shown, and the field bit toggles each tick.
It also found a bug in the kernel model: the game's `NewSema` and the kernel's own semaphores put the maximum count at +4 and the
initial count at +8 of the parameter block (the EE's layout), the decompilation's SDK files name those two words the other way round,
and the kernel model had followed the names, so a semaphore the game made empty started full.

`tests/test_sly2_frame_loop.py` puts the pieces together as far as they go. A guest thread of the kernel model runs what the game's frame
loop does each frame with the game's own code: its `DMAS` builds the chain, `func_00241728` starts it, `SwapGsBuffers` waits for the
vertical blank, swaps the display environments and waits for the GIF path. The main thread owns the window and pumps the driver. A
triangle moves four pixels a frame for forty frames: the driver shows 39 of them, one each tick, the leftmost lit column goes from 220 to
376 and never moves left (a late tick may show two steps at once, so the test asks for monotonic motion over more than 100 pixels,
not for every step). The game's `StartupGs` is not run yet: its clear packets and draw environments are built with `GIFS`, which the
decompilation typed as a class with a real vtable in `80813d5` (two units of the graphics path, `FBuildUploadBitmapGifs` and
`PqwVifsBitmapUpload`, still cast pointers to ints), so the test sets up what `StartupGs` leaves (the display environments, the
semaphore, the handler) itself and puts its own packet where the game's draw lists would go.

What is still open:

- **The heap.** The game's allocator (`src/memcard-memory`) is a bump allocator over the range from the image's end to `EE_MEMORY_END`,
  typed by the team since `80813d5`. Staging does the host part with a few edits (`TYPED_EDITS` in `stage_sly2.py`: all of them apply or
  none does): the names retail spells with the address of the caller's file (`g_2f6384_1AE168`) become the one name; its start-up takes
  the range from `heap.cpp`, one 28 MiB block registered with the DMA (`EE_MEMORY_END` is its end); and its stubs `malloc` and `free` (they
  return 0 and nothing) are dropped, since on a host they would replace the C library's. The allocator's state is not in the
  decompilation's data yet, so `heap.cpp` defines it. `tests/test_sly2_heap_game_code.py` runs the game's software heap
  (up, with clear, copy and `FreeSw`), stack heap (down, with saved tops and `CStackFrame`) and `__builtin_new`, and checks that what they
  hand out has a DMA address. The frame-loop test takes its chain's buffer from the game's own stack allocator.
- **Sites left as they are:** `SaveSprBuf`'s argument list (the pointers pass through ints) and the uncached alias `| 0x20000000`
  (`SaveSprBuf`, `CMpeg_Start`).

## How far from linking

`port/tools/link_report.py` measures it. At sly2-decomp `52cb69b`, staged for the machine's own target: 4,691 units, **4,609
compile to objects** (4,495 before the fixes below), 7,336 symbols defined, and **5,204 symbols a link still lacks**. More
units compiling means more symbols referenced, so the total moved up while the share defined went up too.

| Missing | Symbols | What closes it |
|---|---:|---|
| data (`D_`, `RO_`, `B_`, `g_` globals) | 2,421 | the team's data-in-C work |
| linkage mismatches (called as C++, defined as C, or the reverse, and gcc2-style method names) | 920 | `link_report.py --aliases`: tail-jump aliases between the names, one candidate each; with them 4,284 are still missing |
| unnamed or unknown | 727 | read from retail, or the decompilation names them |
| in a unit that failed to compile | 560 | the 71 units below |
| blockers (VU0 and the rest) | 318 | a host version each |
| no matched C yet | 220 | the team's matching, or a trap |
| in a file left out | 38 | the 8 left-out files |

The host services cover 64 more and libc and the runtime 10. Trap stubs close the function categories and fail by name on
the first call; the data and the linkage mismatches are fixes, not code to fake.

### The 71 units that do not compile

114 of the 196 that failed before are fixed. 113 were the port's own helper header including `<string.h>` after the
decompilation had declared `memset` with a 32-bit size (the helpers use the compiler's builtin now), and 14 more by small
staging rewrites: GCC's `<?` and `>?` on plain operands, `fabsf` and `strcpy` called with no declaration, `operator new` taking
a 32-bit size, the game's `main` renamed so it cannot clash with the port's, and a host `vu0class.h` for `PlaneDistance`.
What is left, and why it is left (the vararg units are fixed, which is the drop from 82 to 71):

- **64 units turn a pointer into an `int`** (124 sites: `(s32)pslotso->aslot[3].paseg`, `(int)apv`). The result lands in 32-bit
  fields and arrays, so rewriting the cast would make the code compile and truncate addresses at run time, which is worse than
  failing. They need the fields typed in the decompilation (route A), and are counted in `width_debt.py`.
- **The 10 that used gcc 2.95's variable-argument builtin** (`__builtin_next_arg`, which gives the EE's register save area of
  8-byte slots) are fixed with a host vararg model (`varargs.cpp`): staging replaces `__builtin_next_arg(last) - N` with the slots
  built from the host's own `va_list`, by parsing the format string where a format follows (the printf core, `printf`,
  `sprintf`, the SDK formatters), otherwise as pointer-sized slots (the save path builder, the splice list, `SaveSprBuf`).
  Two limits: pointer slots read a fixed 24 slots, so the callers must stop at their own count or end marker, as retail's do;
  and an argument that retail passes as an `int` holding a pointer is still a width-debt site in the decompilation.
- **2 are gcc 2.95's setjmp-based exception runtime** (`__builtin_setjmp`), which the host's C++ runtime replaces.
- The rest are single cases: a `return` named value, a function declared with two linkages, two calls through pointers whose
  types disagree.

What the port shares with the Sly 1 port and OpenRAC, and what it cannot, is in [SLY2_REUSE.md](SLY2_REUSE.md).

### The first drawing and the game's own start-up

`tests/test_sly2_startup_gs.py` runs the game's `StartupDma` and `StartupGs` to their end (reset of the graphics path, the display and
draw environments of `sceGsSetDefDBuff` with the staged near-miss drafts of `sceGsSetDefDispEnv` and `sceGsSetDefClear`, the clear and
draw environment packets, the semaphores, the vertical blank wait) and reads out what they built; the register values come from the
drafts and are unverified against retail. `tests/test_sly2_first_drawing.py` then runs `CProg::Draw`, the start-up progress bar, and
compares the picture with the game's formulas: the first picture the game's own code draws on the host. Facts the two taught:

- A guest thread's stack is memory the DMA must reach (`ClearFrameBuffers` builds its chain in locals): the kernel reports each
  thread's stack to a registrar (`sly2_host_set_stack_registrar`), which is `sly2_host_dma_register_region`.
- `sceGsPutDrawEnv` hands the DMA a raw 28-bit address; staging patches it to `DMA_ADDRESS` (`TYPED_EDITS`). Without it the draw
  environment never arrived and the renderer drew under its default offset, 112 lines low.
- The link report tells overloads apart by the retail address in the manifest (a float and a double `GTrunc`), aliases gcc 2.95 method
  names to clang's members, and leaves vtables to the host files that define their virtuals (`dmas_virtual.cpp`, `gifs_virtual.cpp`).
- The renderer made the placeholder texture's GL object in the middle of a draw, over the draw's own texture: the window makes it up
  front.

### The whole game on the host

`port/tools/build_sly2.py` (CMake target `port_sly2`, run by `tests/run_sly2_whole_game.py`) stages every unit, compiles them, and links the lot
with the host services, the renderer and `port/sly2/main.cpp`, which runs the game's own `main` (`sly2_game_main`) on a guest thread. It needs a few mechanisms the smaller tests did not:
the game's SDK units that the host replaces (pad, memory card, CD) are left out of the link where the host defines the same names;
non-static helpers that share a name across units (`T`, `SetBoolRef`) are compiled again renamed; vtables the decompilation lays out as
data become placeholders that trap by class; constructors are aliased by their retail names. The start-up table's third step, the
IOP's start-up, is a host no-op (`backfills.cpp`). Against `dbe9f6f` the run passes `StartupDma`, `StartupThread`, that step, `StartupGs`, the heap
start-up, `StartupFont` and the rest of the table, and the game's loop runs the boot queue to the transition request and stops at `ExecuteSwLoadRequest`, the level loader, which has no C yet (see SLY2_DECOMP_REQUESTS.md).
