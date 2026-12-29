<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Sly 2 port: where it stands

The unattended loop (`port/tools/sly2_agent.py`) reads this file at the start of every step and rewrites it at the end. Keep it
short: what is true now, not a diary. History is in `git log`.

## Now (2026-12-29, sly2-decomp pin d4b7eecb, the final one: the team has stopped)

Every gap is the port's to close. Host edits of a unit are files in `port/sly2/edits/` (format: `port/tools/sly2_edit_blocks.py`); an edit
file replaces the unit's `TYPED_EDITS` entry in `stage_sly2.py`.

`sly2_loop.py check` (plain) at 58a8401: milestone 7 of 9 (first sound) in three runs, no crash, 4454 functions, 0 units fail, no edit skipped,
picture 4.1 % not black, sound 24.5 %. **The plain check presses nothing, so it stays at the game's "no memory card" prompt**, which pauses the
fade from black. That is why the picture is dark there: it is not a drawing fault.

**With the prompt dismissed by a script the game goes on to player control** (`bevy_player_input_from_pad_cm` is called):
`--input port/sly2/input/start_without_card.txt` or the same path in `SLY2_INPUT`. 45 s without a crash, 4655 functions, about 22 frames a second
(traced build; 16 before). Before the last fixes 71.6 % of the picture was not black at 20 s, with sound to the end, so milestones 8 and 9 should be
reached with the script. The check itself was NOT run with it: that would raise `best.json` and make the plain check read WORSE.

**For the maintainer:** let the loop's check set `SLY2_INPUT=port/sly2/input/start_without_card.txt` and raise `best.json` once. Until then the plain
check cannot pass milestone 7, whatever is fixed. See also "Proposed milestones".

**What the scripted picture shows:** pyramid, sky, museum, the "PRODUCTION" billboard. Wrong or missing:
1. No character is visible; a cane-like object lies on the roof. `UploadGlobPoseMatrices` (globs that bend with bones) is new and its output was
   never checked: look at the VU1 program that reads it, at the bone matrices, and at whether Sly's globs are queued at all.
2. The card prompt's text shows only horizontal lines, and credit text is partly missing (see "Movie text" in the side queue).
3. `DisplayWindow::present` may cut frames in the wrong place (it takes all that is queued when DISPFB changes). Not checked since the GS thread.

**Next action:** 1 (character), then text, then a script that pushes the stick and a check that the player's position changes, then gamepad and
keyboard with `--show`.

**Speed:** about 22 frames a second. The device thread is about 55 % busy (nearly all VU1 interpreter), the GS thread (`host/gs_thread.cpp`) about 59 %:
sprites that read their own target run on one thread, and `make_state`/`load_clut` flush. The game's own thread and call tracing were not
optimised. `fps.sh EXE SECONDS` counts frames, `prof.py EXE AFTER` samples each thread.

**Sound:** `host/sound_mixer` plays the banks and streams the game asks for, to the speakers (`SLY2_SPEAKERS`) or `SLY2_AUDIO_FILE`;
`SLY2_TRACE_SOUND=1` lists the commands. Gaps: step kinds 4, 20, 24, 27, 29, 30, 31; movie sound (command 0x3B family); the answers to extension
commands 0xB and 0xC. `wavlevels.py` prints the levels of a recording.

**Input and card:** `--input FILE` / `SLY2_INPUT` (format: `host/input_script.h`), `--card` / `SLY2_CARD`. Sly 2 reads the two button bytes in the
other order than Sly 1: the swap is in `host/pad_source.cpp`, keep it out of the shared pad code.

**Suite:** the known failing modules are `test_port_renderer_e2e`, `test_sly2_` frame_loop, dma_game_code, direct_renderer, frame_oracle,
card_game_code, stream, gs_bridge, display_window, heap_game_code (their programs do not compile or link), and `test_sly2_host_dma`: its program is
killed (signal 9) as it starts, probably by Falcon, not confirmed. Do not alter the program to get past it: a person has to allow it. So the DMA chain
tests have NOT been run on the host code since 6a1c076.

**Tools for pictures:** `SLY2_TRACE_DRAWS=1` (every draw of each frame), `SLY2_TRACE_VIF=1` (60 MB in 9 s, keep the tail). In
`port/sly2/scratch/tmp`: `build.sh` (cached build), `go.sh NAME SECONDS ARGS` (one run; `look/NAME.{log,calls,ppm,png,wav}`, `EXE=` picks
the program), `kicks.py`, `frame.py`, `strip.py LOG PROGRAM N`, `vu1dis.py`, `mkedits.py`, `suite.py` (the suite, 6 at a time; `suite.sh` is broken).

**VU1:** program 0x140 still sends packets without an end (quadwords 0xF6 and 0x2DD): dropped with a warning; blot or text.

**A crash that comes and goes with optimisation or layout is a wrong offset, not the compiler:** the last four crashes were views or options at retail
offsets writing over a pointer. `padviews.py CALLS` lists the private views left in functions a run reaches (91). Suspicious: LoPositionView, LOTASK,
SAFEMEMBER, SURFACEBASE (UpdateJtBalance), JtcsRadius, JTCSINFO, JTALPHA, HitFxTarget, LASERBEAMLOS, PATHOBJECT, GOALVIEW, RECONBLOTVIEW,
LOCLASS13VIEW, XPSOBJ, XFSETLINK, GADGETPHYS, HudLabelBlot, POOLO. Options for members inside an embedded record are placed from the nearest named
member (`TranslateOffset` in `option_services.cpp`) and can land wrong: name the member, as `bentley.h.edit` does.

**Look first at our own stand-ins.** Four stops of this step were host functions from before the decompilation had the real one, or an edit of
ours with a typo that dropped a whole function. Three checks, before reading any game code:
- `<build>/left_out_functions.txt`: a game function there other than `LoadGlobsetBndTreeFromBrx_file` (sdk ones are known) is our bug.
- `host replaces ...` lines in `scratch/loop/build.log`, and `shadow.py` (below): each stand-in whose comment says "draft" or "not
  decompiled" should be compared with the staged source and removed when the game's is typed. Left to do in `so_services.cpp`: CSo_Clone,
  ClonePo, RemapSoXfRef, MeasureCrv, FillCrvcCache, ConstrFromCnstr, SetXfKind, EnsureSoOxa, PxfFromAloRef; also CAseg_LoadFromBrx,
  InitRogWindow, HookupCg, SetStepGravityRatio, LoadOptionFromBrx. Not every one is wrong: some exist for the host's layout.
- `typed edits skipped` in `build.log`: one block that misses drops all the unit's edits. Staging widens padding arrays of view structs
  before edits apply, so an edit must not quote a `u8 unknown_...[...]` line of a view: add a new struct and edit the uses.

## sly1-nx may be used (author's go-ahead, AGENTS.md "Approved project reuse")

SlyC00per's Sly 1 port, AGPL-3.0-or-later; a copy at 3e882f2 is in `port/sly2/scratch/sly1-nx` (ignored by git, read only). Its PS2 model
(VIF1, VU1, GS) is this port's design too. This is an exception to "derive everything yourself": credit what is taken in
`THIRD_PARTY_NOTICES.md`, take no game data, and check that Sly 2 behaves the same before relying on it.

- Sound: `docs/AUDIO.md`, `port/audio/audio.cpp`, `port/platform/iop.cpp`: banks, VAG samples, command replies.
- Picture: `docs/RENDERER.md` (destination alpha, volumes, shadows' small targets), `port/render/gs.cpp`.
- Movies: `docs/VIDEO.md`, `port/video/`. Saves: `port/platform/memory_card.cpp`. 64-bit: `docs/DESIGN.md`.

## GS compared with sly1-nx (3e882f2, 2026-12-29)

`software_gs.cpp` matches sly1-nx's reference rasteriser (`port/render/gs.cpp`) on destination alpha test, blending, FBA/PABE/COLCLAMP,
texture functions and palette layout: no missing fix found there. Not run side by side. Leads from its `docs/RENDERER.md`, untested on Sly 2:

- Sly 1 darkens with volumes: walls write alpha 0x80 with a blend that keeps colour (TEST 0x71001, ALPHA 0x6A), then a dark polygon
  is drawn with DATE. For the black full-screen sprite (seen before the software GS): is DATE set on it, and did an earlier pass write the mask?
- Sly 1 ends each frame with a sprite of the previous frame at FIX 0x30 (motion blur). A possible source of doubled edges.
- It drops the odd field's half line (`ofy & ~15`) in its GPU path only; ours keeps it, as its reference rasteriser does.

## Side queue

- **Movie text (`CMOVIETEXT`), next when text is drawn.** About ten units keep their own view with `text`, `cursor`, `font`, `baseFont`,
  `markupFont` as ints: `screen-font/InitMovieText`, `InitCharacterMovieText`, `RewindMovieText`, `ReadMovieTextChar`, `SetMovieTextBaseColor`,
  `font-break/CMovieText_*`, `DrawMovieTextCharacter` (0xA0 bytes on the stack). They need one shared host layout. With it: `MOVIEFONT` in the two Init
  units (a `characters` pointer at 0x54, characters 0x40 apart; the host's are 0x80), `TEXTCHARACTER` / `Char_216BC8` and `FONTCHARACTER`
  (`FindFontCharacter`) by LoadMovieCharacter's record, `fbfont.h`. Bitmap, window and shape characters are done, but no frame has drawn one.
- **Blend tables with retail strides that hold `ASEG *`:** `EnsureAsegBlendDynamic` (0xC); plain blends (`ENT`/`BLENDENT` are 48 bytes on a host against
  the 0x20 stride; dropping their 8 padding bytes gives 32), `BuildPlainBlend` (own ASEG/CHN/VT views, an `int pasegbl`). Run blends: `RUNBLEND` is 192
  bytes on a host, its readers use retail's 0x90 to 0xA0 (`func_0020B840`, `ResetRunBlendFootsteps`, `SetRunBlendU`, `UpdateRunBlendFootsteps`).
- `SOHIT::Slot82(int)`: `func_0017F5B0` queues it with an object pointer, so slot 82's argument (sohit.h, `CallSohitSlot82`) should be an `sptr`.
- Player views still at retail offsets: PLAYERJT in AddJsgContext_file, JTSTANDVIEW, JTJUMPVIEW, `GoalBrain_Update`'s JTVIEW (0xE20), `fun_001453f0`,
  `TARGETVIEW::imember` in FAttachGroundTarget. GOAL's subclasses have views whose fields no header names. `BLOTNODE::next` (0xB4).
- `<stage>/unit_views_left.txt` lists the class views `unit_views.py` leaves (84): look there when a unit reads a wrong field.
- `HandleJtMessage`: five events of message 9 (0x15E, 0x162, 0x1C7, 0x1C8, 0x27C) stop in `jt_services.cpp`.
- `CedgeFindAtPos` (left out: 32-bit tree view, 12-byte nodes) and the pcbsp view of `sm/FPointInAloParts`.
- Views over larger bases: CARRY is an XFM plus bytes, its objects may be SOs (0x180). Local `*VIEW` structs at retail offsets:
  the C views pass covers headers only.
- `LoadSwPzgraphFromBrx_file.cpp` allocations `cpathzone * 4` and `* 8`; `missile_proxy_12eb48.cpp` (`csnd << 2`, slot `<< 4`, sound
  `* 0x14`); `bomb-crusher/SortUniquePso` sorts pointers as ints.
- Calls still short of arguments: `python3 port/sly2/scratch/tmp/missing_args.py STAGED`.
- Option targets: `func_002599F8`, `func_00259A08` to `A78`, `B00`, `B10` return `object + retail offset` as an int: do as the `Pmember*`
  units do (`sly2_host_option_offset`). Still unmapped: `GetCurrentOscillatorWave/Wobble`, `PemitboxEnsure*`, `PvEmit*Ensure*`. The
  `option offset ... names no annotated member` lines (Sly and Bentley 0x554 to 0x614 and 0xE90 to 0xEF4, `PtnfnFromTn`) move with the
  member before them; name the members to be sure.
- `GetCmPos.c` (0x90) still reads at a retail offset.
- Vtables stored by hand: `CloneVehicle`/`AddVehicleGun` (D_002C94A0), `po-screen/fun_00211c58`, the menus and `StaticInitMenus`.
- Menus: list link 0x14 in `jump/StartupJmt__Fv.cpp`; `CGc_PushScreen()`/`PopScreen()` without the screen in `PauseMenu_Show/Hide`.
- Missing arguments: `WakeSo()` (DiscardSoXpsWith), `GetPoVjoyMode()` (FPoHasVjoyMode), `TranslateSoToPos()` (TranslateStepToPos),
  `PauseEmitterIndefinite`, `AdjustCmCpdefi`, `CompleteSaveScan`, `GetSuck_154D88`.
- Pointer arrays sized `<< 2`: `ClearGuardPathMode_file.cpp:137`, `HashTable_Clear/Resize`. `InitIkLimb` has no limb lengths (VU0).
- No unit test covers CSo_Clone's copies of limbs, mirrors and segments.
- 29 units have functions left out for not compiling (start of `port/sly2/scratch/loop/build.log`); each is a trap.
- Guard views still at retail offsets: message 9 in `Chaser_HandleMessage`, `UpdateGuardSensor`, `fun_0020a818`, `ClearGuardPathMode`.
- `memset(&x, 0, retail size)` on structs that are larger on a host (WKR, 0x60).

Added 2026-12-29:
- `views.py` lists flat retail views still laid over classes: LASERBEAMLOS, LOCLASS13VIEW, PATHOBJECT, SLYGLOW, JTSTANDVIEW, MURRAYJUMPVIEW,
  JTCSINFO, SAFEMEMBER, XFLINKVIEW, OWNED, SOLISTED, LoPositionView, WRMATRICES, LOTASK, RECONBLOTVIEW, SPAWNEDRIP, EMITO, ATTACHTARGETVIEW,
  JTALPHA, CLUTTEX0, SURFACEBASE, GADGETSTATE, SPAWNGOAL, SCRIPTOBJ, and the messages BOMBMSG, WKRMSG, GADGETMSG, MSGHIT.
- Narrow pointers: `jt/PloFindScriptObject_file.cpp` (`int asegResult`), `sndsystem.h` field_0x74, `RIP::Init`'s third argument,
  `ReadbackRelitColors`. No host vptr: `new_100008/fun_00113698.cpp`, `po-screen/fun_00211c58.cpp`, `g_meter`.
- `SLY::PvPart1320/1C30/1FF0` still return `this` + retail's offset. The bomb PMF D_002A4B10 is virtual (index 0x4e) and would trap.

Scripts in `port/sly2/scratch/tmp` (ignored by git): `go.py N LINES` (build, one run, source of the top N crash functions), `show.sh NAME`,
`d.sh SCRIPT LINES` (lldb), `watch.py` (watchpoint on a field), `off.py HEADER CLASS FIELD` (host offsets), `abi.py` (definitions that take an
integer where a caller passes a pointer), `shadow.py` (host functions that hide a game one), `views.py`, `narrow.py`, `slots.py`,
`symdis.py NAME` (retail disassembly with names: read it, never commit it), `mkedits.py` (`edit(unit, [(old, new)])`), `suite.py` (all
tests, 6 at a time, 8 minutes).

## How the build works

- Host changes go in `port/sly2/host`, rewrites of staged source in `TYPED_EDITS` (`port/tools/stage_sly2.py`), aliases in
  `ALIASES` (`port/tools/build_sly2.py`). The staged copy of the last build is `port/sly2/scratch/loop/build/stage/staged`.
- A `TYPED_EDITS` set applies whole or not at all. The dict literal holds keys far apart: search for a key before adding one,
  a second entry silently replaces the first.
- A unit that does not compile is left out without an error.
- Mach-O cannot alias a symbol of another object at an offset (`place_world_aliases`).
- `sly2_host_build.without_host_replaced` renames host-defined names in units that also hold other functions.

- Passes that run by themselves, so do not repeat them by hand: C views of classes at host offsets (`c_views.py`), arguments left in
  registers (`forwarded_arguments.py`), 32-bit words that hold addresses (`pointer_words.py`), callers and functions that disagree on how a
  CRef is returned (`result_conventions.py`; not for variable argument lists: edit those callers), object arguments of script bindings
  (`object_arguments.py`), globals of unnamed struct types (`named_data_types`), arrays of pointers (`widen_pointer_arrays`), matrices by value (`BY_VALUE_RETURNS`), class
  factories (`host_factory`, `chain_factory_units`, `constructor_factory_unit`).
- `jt_parts.py` gives the player's parts their storage in JT and moves raw retail offsets; `unit_views.py` lays out a unit's own view of a class by the
  class (`NAMED_VIEWS` for views under another name); `widen_callback_arguments` types the functions of the world's callback queue.
- A queued interrupt is delivered by whoever leaves the processor idle (`run_idle` in `kernel.cpp`). If runs hang again, `scratch/tmp/hangs.sh BINARY RUNS`
  counts them; start four at once, since the old hang needed a loaded machine (6 of 48 before the fix, 0 of 96 after).
- Every function a header in `port/sly2/host` declares counts as defined by the host, and the game's is then left out. Declare what the
  game defines in the `.cpp` that calls it.
- A host's CRef is 16 bytes with the payload at 8. In a local view, make a number `__attribute__((aligned(8)))` and an address
  `__INTPTR_TYPE__`: the upper half of a number's payload is not written, so never read it at full width.
- `BSP_NO_END` (0x7FFFFFFF) stands for "no end" where retail compares node addresses.
- The object cache (`port/sly2/scratch/loop/object-cache`) keeps a build at about 30 to 40 seconds.
- `scratch/tmp/it.sh` (whole check, under a minute), `d.sh SCRIPT` (lldb, from the repository root), `mkedits.py` (`edit(unit, [(old, new)])`
  writes an edit file), `vudis.py ADDRESS SIZE` (retail disassembly to read, never to commit), `raw.py` (table functions at raw offsets).
- An edit's old text is matched after `widen_xfm_padding`: do not include an `unknown_0x50[...]` line of an LO class.
- A run that ends in a host trap (exit 70) reads as milestone 0: look at the end of `run-1.log` before believing WORSE.
- Quick tools in `port/sly2/scratch/tmp`: `suite.py` (whole test suite in parallel, about 5 minutes), `restage.sh` (stage and syntax check,
  35 seconds), `dbg.sh SCRIPT` (lldb on the last build), `byvalue.py STAGED` (functions whose declarations disagree on by-value results).
- More tools there: `syncmp.py` (new syntax errors of `tmp/st4/staged` against `tmp/st5/staged`), `lostdata.py` (data the build left as
  zeros), `slots.py` (object arguments received in a 32-bit variable). Other work shares the machine: use `check --seconds 90`, since a
  slow run cut at 30 seconds reads as WORSE.
- Known failing tests: `test_port_renderer_e2e` (`TIMER_ABSTIME`), and, when `OPENTHIEVIUS_SOURCE_SLY2` is set (they are skipped otherwise),
  ten whose programs use names older than this pin: `test_sly2_` `frame_loop`, `mmio_game_code`, `dma_game_code`, `direct_renderer`,
  `frame_oracle`, `card_game_code`, `stream`, `gs_bridge`, `display_window`, `heap_game_code`. `test_sly2_vu0` shows how to bring one
  up to date.

## Patterns that keep recurring

Retail 32-bit views (pointers in `s32` parameters or int slots, 8-byte members holding pointers), hard-coded retail offsets
and sizes (heap overflows that vary from run to run), registers the source never writes (pass the object), same-named local
structs in different units, factories declared `void` that must return the object, retail vtables
(`sly2_host_set_vptr_sized`), an object's frame read or assigned at retail's offset 0 (a host has the vptr there: name `pframe`), `memset` and slot sizes
of retail, names the decompilation defines differently from its manifest.

Found this step, each fixed as a pattern: list links and slot sizes as retail literals (host units too); an option offset into a class only a
unit defines, a pointer array, or an array of structs holding pointers; 12-byte blend entries (packed pointer at +4); LO plus bytes for XFM;
`this + 0xNNNN` accessors; a pointer field declared `s32` (the option loader prints `stores an object in a member of 4 bytes`).

- A member shared by a pointer and flags (`GEOM::plvo` and `grf`, `LO::pgrfentry` and `grfSw`): the wide pointer covers the bits after it, or
  the word reads half the pointer. Give the pointer a member of its own, or widen the word.
- A part embedded as `u8 name[N]` with later members that are really inside it (`SLY::carry`): reserve `sizeof` the part and alias them.

## Open gaps

Option type 4 (VU0); `XfmObject` and `Hnd` have no member registry
entry. Movies are not there. `PostGuardSpawnerLoad` has a flat `SCRIPTOBJ` view. The built-in font's
bitmap and palette headers (`InitStaticBitmapA/B`: `PALH`, `BMPH`, `CopyPaletteHeader`) are copied as retail's 32 bytes.

## Dead ends

- A host stand-in in `backfills.cpp` or a host unit replaces the game's function silently: a print in the game's code that never shows means that.
- The matrix product: `A * B` applies B first. Do not swap operands in an edit.
- The game's heap does not check: a level that overflows it shows as a bus error far away. It is 64 MiB now.
- The decompilation's own `HandleJtMessage` is a view at retail offsets; `jt_services.cpp` does its work on JT's fields.
- Running built programs from `/private/tmp`: endpoint protection kills them. Keep build and temporary directories in
  `port/sly2/scratch`.

## Proposed milestones

All with an input script, since nothing past the memory card prompt can be reached without a button:
1. The prompt is dismissed and `bevy_player_input_from_pad_cm` is called.
2. The player's position changes when the script pushes the stick, and the character is drawn.
3. No crash for 5 minutes of scripted play.
4. 30 frames a second on average over a scripted run.
5. The first level's end is reached by a script.
