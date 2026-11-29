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
| Sound (`snd_*`) | 22 | native audio |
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

The SDK also reads and writes hardware registers directly in matched C (for example the timer registers at `0x10001010`
and the GS at `0x12001000`). A host build needs those either behind a device model or inside a replaced module; which is
the open design decision of the Sly 2 port.
