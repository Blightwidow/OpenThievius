<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Sly 1 native port: design

This note describes the architecture for the OpenThievius port. It uses
OpenRAC as a process and architecture reference. Sly-specific work is based
on retail Sly 1 and public PlayStation 2 documentation, with the explicit
maintainer-approved `sly1-nx` code and research reuse recorded in
[`SLY1_NX_REFERENCE.md`](SLY1_NX_REFERENCE.md). No Ratchet & Clank research
or game data is used.

The matching decompilation is the sibling repository
[`sly1-decomp`](https://github.com/OpenThievius/sly1-decomp). It remains the
source of game code and is not edited by the port. The port lives in this
repository under `port/`.

## Direction

The target is a native PC port for Windows, macOS and Linux. The game's
decompiled C++ is compiled for the host and runs as a normal program. Port
code replaces platform services and draws the game through native rendering
code. This design does not run the retail executable in an emulator.

It also does not model EE/IOP processors, SIF, DMA, VIF, VU or GS as the
gameplay architecture. Replace console library boundaries with native
services and implement native rendering for Sly's drawing systems. The
current device-model work is experimental research and must not be extended
as the route to a playable port. See
[`OPENRAC_REUSE.md`](OPENRAC_REUSE.md) for the architecture comparison and
reuse plan.

The source checkout is pinned in the implementation plan. Matching coverage
and native compatibility are separate measures. Stage host adaptations in
the ignored build tree and keep the original checkout read-only.

## Proposed shape

```text
player's retail disc -> extractor -> validated files and port-ready assets
                                      |
sly1-decomp C++ ----------------> host preparation -> native game program
                                      |                    |
                                      +------------ platform services
                                                           |
                                             native renderer, audio, input
```

- **Source boundary.** Build from a user-selected `sly1-decomp` checkout. Keep
  generated C, object files, executables and extracted game data out of git.
- **Host build.** The current direct Linux launcher is a 32-bit i386 bootstrap.
  It lets staged game code use 32-bit retail addresses as host pointers and
  keeps pointer-sized fields at the retail width. It compiles decompilation
  source for i386; it does not execute the retail MIPS ELF. Staged sources and
  objects stay under `build/port/`, and the decomp checkout stays read-only.
  This is not the shipping architecture: the port targets 64-bit Windows,
  macOS, and Linux. A 64-bit port must keep guest addresses and fixed-layout
  game records 32-bit, then translate guest addresses at explicit host access
  boundaries. Widening pointers or changing `sptr`/`uptr` mechanically would
  break layouts and pointer arithmetic. The existing 64-bit hostgen output is
  an experiment and is not playable.
- **Runtime services.** Replace calls to console libraries with host services
  for files, timing, controllers, sound, threads and saves. Derive the APIs
  from Sly's decompiled call sites and retail behavior. Reuse suitable generic
  OpenRAC service, window and platform modules with their original licenses;
  adapt only the title-specific API semantics. Do not include Sony SDK source,
  samples or headers.
- **Graphics.** Research Sly's rendering code and assets from retail. Build
  native renderers for the game's drawing subsystems and expose the data they
  need from host-native game code. Do not build an instruction-level model of
  the GS, VU, VIF or DMA as a compatibility path.
- **Assets.** The NTSC-U executable has a 46-entry catalog for data stored
  outside the disc file system. Build extractors and converters from the
  player's own disc and formats understood through Sly's retail code. Validate
  the boot executable against `games/sly1/game.json`; PAL's catalog is not yet
  checked.
- **Versions.** Start with NTSC-U. Keep PAL as a follow-up target and use the
  decompilation's cross-version matching to avoid building version-specific
  assumptions into shared port code.

## Remaining decisions

1. Define the 64-bit address and fixed-layout record model using the
   actual host ABI boundaries identified during the i386 bootstrap.
2. Select platform audio and media backends and validate their behavior.
3. Define portable asset cache formats where direct disc reads are insufficient.

SDL3, native OpenGL, CMake and the source staging adapter are already in use.
The [implementation plan](NATIVE_PC_PLAN.md) tracks their verification.

## Research rules

OpenRAC's own authored code, tools and design may be reused with the
attribution required by `docs/policy/SOURCING.md`. Do not reuse its
third-party-derived work, Ratchet & Clank code, game research, symbols,
formats or assets. Sly-specific facts must be derived independently from
retail Sly 1, public PS2 documentation and our own experiments. Never put
disc data, executable bytes, extracted assets, generated disassembly or
toolchains in this repository.

## Reference

- [OpenRAC reuse plan](OPENRAC_REUSE.md)
- [OpenRAC port design](https://github.com/OpenRAC/OpenRAC/blob/develop/docs/port/DESIGN.md)
- [OpenRAC hostgen](https://github.com/OpenRAC/OpenRAC/tree/develop/port/tools/hostgen)
- [Sly 1 decompilation roadmap](https://github.com/OpenThievius/sly1-decomp/blob/master/docs/ROADMAP.md)
- [Sly 1 disc research](https://github.com/OpenThievius/sly1-decomp/blob/master/docs/DISC.md)
