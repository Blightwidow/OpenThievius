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
directory the port made as a card. The port inserts a card with `sly2_host_memcard_insert`. Three of the game's card functions (`McRead.cpp`, `McWrite.cpp`, `FindMemcardFile.cpp`) pass buffers and paths as `s32`, which
truncates a 64-bit pointer; staging replaces them with typed versions of the same few lines, only when the file is exactly the
text it knows. `tests/test_sly2_card_game_code.py` builds the game's own card code (17 staged units) against this card and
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

What this does not solve: the DMA tags the game builds hold buffer addresses in a 31-bit field (`AddDmaRefs`: `cqw | 0x40000000
| (sptr)pqw << 32`), the functions that start a transfer take the tag address as an `s32`, and the DMA-visible memory (tag
buffers, GIF data, textures) is allocated by the game. Walking those tags needs the arena the next step builds: one host region
for everything the DMA and the GS see, whose offsets are the addresses the tags hold.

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
