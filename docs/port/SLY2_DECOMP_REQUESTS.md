# What the Sly 2 port asked of sly2-decomp, and what is left

A note for the sly2-decomp team, from the 64-bit host port (PR #3). The first version asked for five things; sly2-decomp `80813d5` (PR #87)
did four of them, byte-neutral. A second list went with the handover of `3b6d59a` (PR #88), answered below, and a third one (the addresses held as numbers) was done in `3d66a48` (PR #89). Figures are against `3d66a48`.

## Done in `80813d5`, and what the port did with it

- **Allocator, memory card, sound callbacks, `DMAS_DetachCopy`, `func_00241728`** are typed (`ALLOCREQ`, `void *`, `EE_MEMORY_END`). The port
  deleted its seven whole-file replacements (`TYPED_UNITS`) and most of its allocator edits; what staging still does to the allocator is
  unify the `_1AE...` names, take the start of the range from the host heap and drop the stubs `malloc` and `free` (they return 0 and
  nothing, and would replace the C library's on a host).
- **`DMAS`, `GIFS` and `VIFS` classes** with one virtual (`EndPrim`) and compiler-made constructors. The port's tests now construct a `DMAS`
  with `new (buffer) DMAS`, and a host file (`dmas_virtual.cpp`) defines the one virtual the matched C declares and never defines.
- **`EE_REGISTER`, `DMA_ADDRESS`, `EE_UNCACHED`** in `include/ee.h`. The port defines them for the host (`sly2_host_ee.h`, appended to the staged
  `types.h`) and deleted its DMA-tag rewrites. A register becomes the same place in a block of host memory, a DMA address the synthetic 31-bit
  address of a registered region.
- **Data typed from its readers** (the DMA channel table, the sound client tables). The port's channel-table split is gone.
- **Semaphore labels** fixed in the five SDK sources.

## Answered in `3b6d59a`, and what the port did with it

- **Pointers in ints.** `StartupGs`'s `int address = (sptr)B_002DEB80` and fourteen sites like it are fixed; the graphics path's
  `PqwVifsBitmapUpload`, `FBuildUploadBitmapGifs`, `InitDzg` and the VIFS builder chain now use `QW *` or `sptr`. 4,639 of 4,705 staged units
  compile for x86-64 (4,634 before); 60 still cast a pointer to a smaller type. Still open: `*(int *)ppvOut` in `VIFS_227010::AddVifUnpackRefs`,
  the other units (message handlers, goal code), and the `0xCCCCCCCD` magic divide in `InitDzg`, which is wrong on 64-bit. The
  `-Wshorten-64-to-32` pass waits on the sources compiling for a host; `stage_sly2.py --check` could run it once the count is small.
- **`FindMemcardFile`** is `extern "C"`; the port's alias for it (and its test's) is gone. `CStackFrame_Construct` and `_Destructor` were
  already C. `B_003D4A60` and `g_2dded0` (a variable declared with both linkages) are not done.
- **The five helpers** (`PvAllocCopyImpl`, `CreateSlotheapSwAlign`, `func_00236960`, `FrameRenderLoop`, `CopyAqw`) are defined and matched; the
  port's tests that stand in for them do so because they build only a few units, not because the code is missing. `CopyAqw__FPvT0i_157660` is the
  call-site alias name of `CopyAqw__FPvT0i`, which `link_report` already resolves.
- **`DMAS::EndPrim`** is declined: retail's table is `D_002CE488` (`src/data/dmas.cpp`), and a second `_vt$4DMAS` would duplicate it. The port
  keeps `dmas_virtual.cpp` (one empty virtual) instead of the alias suggested: a clang vtable is `{offset, type information, EndPrim}` with the
  object pointing at `EndPrim`, and the retail table has its entry one word further on, so `_ZTV4DMAS` cannot simply be an alias of
  `D_002CE488`; it would be that plus eight bytes, which depends on the two layouts agreeing.

## Still open

1. **`sceGsSetDefDispEnv` and `sceGsSetDefClear`** are retail assembly (the team's C of the second is a near miss, score 20; the first is walled
   at 126), and `StartupGs` through `sceGsSetDefDBuff` needs both. Until one matches, the port writes host versions from the public
   description of the GS registers, which are unverified against retail. What the port could check without the retail code: the draft's
   display values are the public libgraph ones (NTSC DX 0x27C, DY 0x32 interlaced and 0x19 not; PAL 0x290 and 0x48), the magnification is
   `(2560 + width - 1) / width` as the display width 2560 needs, and `test_sly2_startup_gs.py` reads the built environments back against
   them. The score of 126 is a schedule difference, as the wall says; nothing checked disagrees with the hardware description. What stays
   unchecked: the PAL and the progressive branches' constants and the draft's order of writes.
2. **Pointers that pass through ints**, as above (60 units; graphics path first for what remains).
3. **Declaration mismatches** (six units): a variable declared in C linkage in one file and C++ in another (`B_003D4A60`, `g_2dded0`), two
   overloads that differ only in return type (`TriggerRumbleRumpat`), `GetJtFocusScore`, `func_0020CA98`, `ReadVector__18CBinaryInputStreamP6VECTOR_117ED0`.
4. **Data not yet defined.** About 2,400 `D_`/`B_`/`g_` symbols have no definition in the staged tree (the port zero-fills placeholders in
   its tests). The allocator's state (`g_2f6380`, `g_2f6384`, `g_2f6388`, `B_002F638C`, `g_2f639c`, `B_002F6390`, `B_002F63A0`) is one of
   them, defined by the port's `heap.cpp` for now. Not started on the team's side.

## Found by running the game's start-up and its first drawing (port commits `5c63cfc` to `31992d0`)

The port now runs `StartupDma`, `StartupGs` and `CProg::Draw` (the start-up progress bar) on a host and compares the picture with the
game's own formulas. What that found, for the team:

1. **Pointers cut to 28 bits for the DMA, and the uncached alias.** `sceGsPutDrawEnv` writes `(uptr)draw & 0x0FFFFFFF` to the GIF
   channel's address register, where `DMA_ADDRESS(draw)` would do; the font and blot draws (`font-break/fun_00217298`,
   `font-break/CMovieText_Draw`, `screen-font/BuildBlotDmaHeader`) store `tag & 0x0FFFFFFF` in a slot for a later tag; and eight CD
   and IOP-handshake functions read through `(uptr)&x | 0x20000000`, which `EE_UNCACHED` covers. The port patches all of these with
   keyed edits (`TYPED_EDITS`, a test checks each still applies to your text), but source that says `DMA_ADDRESS` and `EE_UNCACHED`
   would let it drop them. Not patched, needing typing more than a macro: the movie and decoder ones (`mpeg/BuildMpegGifs`,
   `sdk/sceMpegGetPicture` (the destination is an `unsigned`), `fun_00252608`, `fun_002536b8`, `fun_0024a908`, `fun_00253478`,
   `fun_0024b9f0`: addresses held in `int` fields and written to the IPU and SPR channels' registers), `sprbuf/SaveSprBuf_file`
   (the SPR channel's scratchpad address; its `SPRBUF` holds addresses in `unsigned`), and `screen-font/DrawBlotMovie`, whose
   `Uncache` and `Recache` or and mask a pointer and a local `DMAS_213300` view whose `base` is an `unsigned` (real `DMAS` has a
   vtable pointer now).
2. **Names that differ from the retail symbol.** `FillScreenRect__FP4RGBAP4GIFSffff` is defined as C++ `FillScreenRectImpl`
   (`game/OnGameLoad_file.cpp`): callers use the retail name, so a host link cannot match them without help.
3. **Float and double overloads.** `GTrunc__Ff` is defined as `GTrunc_11D7F0` and `GTrunc__Fd` as `GTrunc`: the port tells them apart by
   the manifest's address, but a C++ overload (`float GTrunc(float)`) would need no help.
4. **`AddPrimPack__4GIFSiiUl`** is declared `(GIFS *, int, int, int)` by its callers and defined `GIFS::AddPrimPack(int, int, u64)`: the
   fourth argument's upper half is right only by luck on a 64-bit host.
5. **Data placement.** The draw environments are `B_002DEBD0`, `B_002DEBE0`, `B_002DECC0` and `g_2decd0`, offsets 0x50, 0x60, 0x140 and
   0x150 into the `DBuff` at `B_002DEB80`. A definition of the record (or the names as references into it) would let a link close
   with the real data; the port aliases them in its tests.

## Done in `3d66a48`, and what the port did with it

- **The start-up address tables** (`D_002BE320` fonts, `D_002BE080`, `D_002BE200`, `D_002BE248`, `D_002C3268`, `D_002C0BF8`, `D_002C830C`,
  `D_002C49D4`, `D_002BBB10`, `D_002ACCB8`, `D_002AD578`) hold typed pointers. `address_tables.py` went from 118 addresses held as numbers to
  61: no table entry that names an object is left (the 11 table ones are sizes). `StartupFont` now runs on a host.
- **`EE_PHYSICAL`** (22 sites) and **`EE_UNCACHED`** (the eight CD functions) are in `include/ee.h`. The port defines `EE_PHYSICAL` in
  `sly2_host_ee.h`: a value wider than 32 bits is a host pointer and becomes its DMA address, a narrower one is masked as retail does. The
  keyed edits that did this for the draw environment, the font and blot chains and the CD reads are gone (a test checks that every edit left
  still applies).
- **`FillScreenRect`** under its retail name (the port's alias is gone); `GTrunc__Ff`, the `AddPrimPack` declarations, `sceDmaReset`'s symbol
  and `DBUFF` are in too (the port still resolves overloads by address and still aliases the draw environments in its tests). Helpers that
  share a name across units are still renamed by the port in the whole-game build (`PushDli`, `PopDli`, `PvStep` and more).

## Done in `885af06` (PR #90), and what the port did with it

- **Symbolic table addresses:** `address_tables.py` goes from 61 to 22 (the 22 left are sizes: 11 table entries, 11 casts). The port's keyed edit
  for the start-up table's 0x1A7630 and its placeholders for the undefined casts are no longer needed (the placeholder rewrite stays in staging,
  inert while nothing is undefined).
- **`include/zpr.h`:** one shared `ZPR`; the port's resizing of the two stack locals is gone.
- **`g_2dded0`** has one linkage. **`AllocZpr`** stays walled but its draft (score 21) is correct, so the port stages it as a near-miss draft and
  dropped its own host version.

## Done in `dbe9f6f` (PR #94), and what the port did with it

- **Pointers held in ints became pointers** across 110 directories (`width_debt.py` pointer-wide code sites 501 to 44 on the branch): the units
  that failed to compile for a pointer cast now compile, so `bevy_game_app_job_level_loaded`, `AddBootQueueMovie`, `RunNextBootQueueEntry` and
  the rest of the boot queue run. The port's keyed edit for the level-loaded handler is gone.
- **`OnDifficultyEvent`** has a typed draft (score 65, walled); the port stages it as a draft and dropped its no-op.
- One effect on the port: `DmaEnvironment::field0C` is a pointer now, so the struct is 0x20 bytes on a host and `sceDmaReset`'s 0x14-byte local
  was too small; a keyed edit sizes it (the same shape as `ZPR`).
- A naming case for `link_report.py`: `RunNextBootQueueEntry` is defined as `RunNextBootQueueEntry__FP5BOOTQ` while every caller uses the
  retail name; the report now aliases a bare name to its one gcc 2.95-suffixed definition.

## Where the whole game stops (port `tests/run_sly2_whole_game.py`)

`StartupAll` runs its whole table and the game's loop runs the boot queue to the transition request, then stops at `ExecuteSwLoadRequest`
(0x20E890, 1840 bytes, a near miss of score 327 in `nonmatching/`): the function that loads a level. Nothing past it runs on the port until it
has C; the port will not guess a 1840-byte level loader.

### Past the level loader (an experiment: `run_sly2_whole_game.py --explore ExecuteSwLoadRequest,UpdatePlayTime`, `SLY2_HOST_TRAP_CONTINUE=1`)

With the level loader and `UpdatePlayTime` (a near-miss draft with the console's struct offsets) treated as doing nothing, the loop runs a few
frames and meets, in order: `func_00147F40` (0x147F40, 960 bytes, score 278: the per-frame world update `UpdateSw` calls) and then a **gcc 2.95
pointer to member function held as a constant**: the memory card thread is created with `RO_002A6E88.v` (and `RO_002A6D88`, `RO_002A6E90`),
eight bytes of rodata `{delta, index, retail address of the function}`, which `MemcardThreadMain` calls as `pfn(object + delta)`. On a host the
function address is a retail address, so the call jumps nowhere. The same representation is in `UpdateSmack`, `UpdateSwCallbacks` and
`CancelSwCallbacks`. What would let a host run it: the constants naming their function (a symbol for the member function and the delta beside
it, as a small struct the code calls), the way the tables of function addresses became symbolic.

### After `0903ae9` (#100): the memory card thread's member function

`UpdatePlayTime` and `func_00147F40` (both added to `HOST_DRAFT_UNITS`) now run: the loop goes through the world update and stops in
`MemcardThreadMain` (signal 10). `PMF` and `MCPMF` hold `pfn` as a pointer, so they are 16 bytes on a host (8 on the console), but
`CreateMemcardThread__FP7MEMCARDii` takes the constant as an `s64` (`D_002A6E88.v`, declared `B8`) and `card->pmf = *(MCPMF *)&f.pmf` reads 16
bytes out of 8: the function pointer is its low half. The constant itself is right (`{0, -1, {FormatMemcard}}`); passing a `const MCPMF *`
(or the record by value) on a host instead of the `s64` would carry the whole pointer. `CbWrite` and the callbacks that store a `PMF` in a `CB`
(`QueueSwCallback`) have the same size question.

### After `b0a36d7` (#101): the sound update

The memory card thread, the queued callbacks, the slot heaps and the option records no longer stop the run; `stage_sly2.py --check` is 4924 of
4931 units clean. The loop now reaches `UpdateSw` and `UpdateSnd` (the sound system's per-frame update) and stops in
**`SetSndbankVolumeFactor`** (0x1FEA60, 912 bytes, a draft of score 57 in `nonmatching/light-button/`). The draft reads `SNDSYSTEM` through
`char *` with retail's offsets (0x13C, 0x1C0, 0x200, 0x204, 0x208, 0x228) and holds the two PMF constants as `Pmf_1FEA60` locals, so on a host
the offsets are wrong (the object holds pointers) and the PMF is 16 bytes. What would let a host run it: the volume table, the bank objects and
the pointer list typed in `SNDSYSTEM`, and the call through `PMF` / `PMF_ARG` like the queued callbacks. (`UpdateSnd` called the SDK's cycle
counter under a file-local name with a clock argument: the port aliases `TickReadCount_1FD830` to its own `TickReadCount`.)

### After `c5b7d26` (#102): the blip lists

`SetSndbankVolumeFactor`'s typed draft is staged (score 66) and the run goes through `UpdateSnd`. The next frame dies in `RemoveDlEntry`
(a bad access at 0xF) called by `ClearPendingFrame` from `OpenFrame`: the frame's two lists (`dlBlipg`, `dlBlip`) are created by
`StartupFrame` with retail's link offsets as literals, `InitDl(B_002DEAF0, 0x454)` and `InitDl(B_002DEB00, 0x1090)`, and `InitBlipg`
does `InitDl(&pblipg->dlBlips, 0x1090)`. `BLIP` holds two pointers (`psp`, `pblipg`) ahead of its `DLE` (`dle`), so on a host the entry sits
at 0x1098, not 0x1090, and the list reads and writes the neighbouring words (and `BLIPG`'s entry after `dlBlips` is shifted too).
`include/swheaps.h` already has `BLIP_SIZE` and `BLIPG_SIZE`; the same header would give `BLIP_DLE_OFFSET` and `BLIPG_DLE_OFFSET`
(like `WKR_DLE_OFFSET`) for those three call sites, with `BLIPG`'s entry named in the header. `FRMBLIP` (`ClearPendingFrame`'s view of a
blip, `extra` at 0x1088) needs the same (`extra` is `BLIP::psp`).

Answered by #103 (the link offsets and the frame buffers' set-up) and #105 (the constructor list: `config/us/constructor_list.tsv`).

### After `fc6500c` (#105): the constructor list runs

The port's own staging edits for #103 and the two hand-built packet builders are gone. `port/sly2/host/constructor_list.cpp` runs
`D_002C85C0` from entry 210 down to entry 1 on the game's thread before its `main`, skipping entry 179 (it has no function). All 210 entries run;
entry 91 builds the `GIFS` and `VIFS`. What the port still supplies: aliases for two stray C++ overloads of the packet builders' constructors
(`__4GIFS(int *)`, `__4VIFS(int *)`, declared a second time in `frm_splice_frame_160f98.cpp`), and no-op host versions of three entries whose
file the staging leaves out for inline assembly: `StaticInitializeSidebagSlotheaps_thunk` (only counted slot heaps, which another entry creates
first), `func_0015CD48` (the explosion file's records) and `InitStaticBitmapB_thunk` (a 256-entry palette `RO_002A2900` and two copied headers):
the last two leave their tables zero until their files are staged (`InitEmitb_file.cpp` and `InitStaticBitmapB_file.cpp`).

The next stop is `func_00147F40` (the world update) calling `PosLoWorld` on 0x18: **`PpoSwFocusBase` reads `ppoFocusBase` through `SWVIEW`**
(`include/swview.h`, the C view of `SW`: retail offsets, 4-byte pointers), so on a host it reads the wrong word of the world. The 19 C sources
that include `swview.h` (`PpoSwFocusBase`, `PpoSwFocus`, `FIsPoSwFocus`, `FIsPoSwFocusBase`, `QueueSwCallbackOnce`, `PdcbAllocSw`,
`func_00210120`, `FSwHandsOff`, the `Increment`/`Decrement` counters, `SetSwFogHsv`, ...) have the same problem. What would let a host run them:
the sources as C++ over `SW` (as `swview.h`'s own note says a C++ source does), or a host `SWVIEW` that is `SW`'s own layout.

### After `33a5865` (#106): the world update runs

The port's two aliases for the packet builders' constructors are gone (the stray overloads are deleted). `PpoSwFocusBase` and the other `SWVIEW`
readers are C++ over `SW`: `UpdateSw` and `func_00147F40` complete. The next stop is `CGc_Update` calling `BusyMenu_Update` on `B_002E65A0`
(a bad access reading `pblot`): the menus' flat views (`MENUVIEW`, vtables stored by hand in `StaticInitMenus` and entry 127's constructors), the
larger menu change `#91` already names. No function is missing before it.

For the decomp's stager question (`InitStaticBitmapB_file.cpp`, `StaticInitializeSidebagSlotheaps_file.cpp`, `InitEmitb_file.cpp`): the port's
stager leaves out a file whose text has `asm` or `__asm__` (`stage_sly2.py`, `LOCAL_ASSEMBLY`). Two of them declare a symbol label
(`__asm__("LoadExplgFromBrx")`, `asm("PairHandle_Init")`) that names assembly (`PairHandle_Init`, `PairHandle_Assign`), so staging them
fails to link; they stay out and their thunks are no-ops. `InitStaticBitmapB_file.cpp` is staged, but its thunk has no function: the file
writes the static initialiser as C++ initialisers (as entry 179), so `constructor_list.tsv` lists entry 3 as `constructs` where it behaves
like `generated`.

### After `1b3718a` (#107): the menus run, the render thread does not

`CGc_Update` and `BusyMenu_Update` complete: the whole-game run lasts its 30 s and exits 0, with no function missing. The game then waits in
`OpenFrame` (`WaitSema(g_2deb1c)`) for ever, because `FrameRenderLoop`, which signals it, is never started: `StartupThread` stores the render
thread's id in `B_004425D0.render` and `StartupFrame` starts the thread from `B_004425D4`. At retail these are one word; on a host each `B_`
name is its own object, so `StartThread(0, 0)` is called. Writing the id into `B_004425D4` in a debugger makes the thread run. The fix is in
the decomp (`StartupFrame` reads `B_004425D0.render`); other words read under one name and written under another at a fixed offset would
split the same way.

### After `30c257c` (#108): the render thread runs, the movie thread holds the DMA lock

#108 starts `FrameRenderLoop`, and the port aliases the 102 suffixed names of `config/us/suffixed_globals.tsv` to their base objects
(`port/tools/build_sly2.py`). `presented` stays 1: `FrameRenderLoop` waits in `EnterCritSect(&B_002DFB40)` inside `SendDmaSyncGsFinish`, and
`MpegDisplayThread` holds that lock waiting for the GS FINISH that `ResetGs` turns into a signal. The thread should be asleep on
`B_002F66B0.sema` and is not: `func_001B2940` stores the semaphore through its local `MPEGSTATE` (fixed `s32` offsets, `sema` at 0x23C), while
the thread reads `CMpeg::sema`, which is at 616 (0x268) on a 64-bit host because `CMpeg` holds pointers (`sema` 616, `pending` 620, `pbBuffer` 280,
size 624, measured with clang). It reads 0, calls `WaitSema(0)`, runs with a null `pbBuffer` and sends a finish packet at `0x3F8E80` (the "console
address" warning). Typing `func_001B2940` over `CMpeg` in a scratch copy lets the thread sleep and the render thread past the lock.

The next stop is `func_00241728` (SIGSEGV, from `SendDmaSyncGsFinish` in `FrameRenderLoop`): `g_2de594` and `g_2de598`, the DMA channel
pointers, are `int` in five files and `sceDmaChan *` in others, so a host reads half a pointer. Not yet confirmed by a change.

### After `42d3bf9c` (#111): the DMA builders pass `this`, one bad tag is left

Whole-game run at `42d3bf9c`: exit 0, `presented` 3 (was 2 at `4d65dd8`). The `[warn] DMA tag at ... (id 6)` line is still there but changed: the
`ret` tag at 0x46a2ce0 now claims 11504 quadwords (0x2CF0), where it claimed 27888 (0x6CF0) before. 0x2CF0 is the low 16 bits of the tag's own
data address (0x46a2cf0), so an address (the cursor or a tag pointer) is still ORed into the QWC field by some writer other than the six fixed
ones. Not traced yet. Suspects from #91: the hand-written `ret` tags in `BuildBlotDmaHeader`, `CMovieText_Draw` and `fun_00217298` (each
stores a `s64` 0x60000000 through a pointer-typed cursor field), and the `s32 dmas` / `s32 vifs` writers in `LoadGlobsetBndTreeFromBrx_file.cpp`.

### After `9334f3c9` (#112): host-sized GIFS and VIFS locals, 1479 frames

Whole-game run at `9334f3c9`: exit 0, `presented` 1479 of 1800 vblanks (was 3 at `42d3bf9c`). One `[warn] DMA tag at 0x46a2cd0 (id 6): 27920
quadwords from 0x46a2ce0, only 50 in its region` remains (QWC 0x6D10), so a `ret` tag is still written wrong, now at a different place. The
suspects #112 left are `struct L` in `LoadGlobsetBndTreeFromBrx_file.cpp`, `PqwVifsBitmapUpload`, the other `GIFS` stubs with typed fields and the
hand-written `ret` tags. Not traced.

Traced afterwards: the warning was the port's, not the decompilation's. The chain is `BlendPrevFrame`'s packet (a `QW aqw[100]` local, `cnt` of 77
quadwords then an `end` tag), intact when STR is written. The port raised GS FINISH while the walk was still delivering the FINISH quadword, which
woke `SendDmaSyncGsFinish`; `BlendPrevFrame` returned and its stack was reused before the walk read the end tag. The port now raises FINISH when the
transfer has been read to its end: 12 of 12 whole-game runs present 1799 of 1800 frames with no DMA warning (it varied from 141 to 1799 before).
Nothing to change in the decompilation for it.

## The camera manager has two layouts on a 64-bit host

Found when the whole-game run reached `SetCmPolicy` (`InitCm`, the first frame of the level load). `CM_Construct` is C and writes through
`cplcy.h`'s C view of `CM`; everything else reads `cm.h`'s C++ `CM : BASIC`. On the PS2 the two are one layout (retail's 4-byte pointers).
On a 64-bit host they are not: a C file that includes `cplcy.h` gets `offsetof(CM, cpman) == 944` and `offsetof(CM, vtable) == 24`, a C++ file
gets `cpman` at 1104 and the vptr at 0 (clang, x86-64 and arm64 alike). `CM_Construct` and `InitCpman` run (the call trace shows them), and the
camera manager the C++ side reads is still all zero.

What the port did meanwhile: `SetCmPolicy` has host code over the real `CM`, `CPR` and `CPLCY` types, and calls the policy's virtuals through the
vtable the C code stored (`{delta, function}` pairs from slot 1), as the C++ view's vptr is never set.

What would help, in order of preference: (1) one layout for both views, e.g. the C view of `CPLCY` and `CM` generated from the C++ class with the
vptr first, so `CM_Construct` and `InitCpman` write where the C++ code reads; (2) `CM_Construct` and the `Init*` functions of the policies as
C++ constructors of the real classes. Either way the same applies to every class whose constructor is C (`CPTN`, `CPLOOK`, `CPLCYCAMOBJ`, ...).

## What the port can offer back

- `port/tools/width_debt.py --game sly2` and `stage_sly2.py --check` list the remaining cast sites and which units fail for what; both run
  against a plain checkout.
- The host header versions of your helpers are portable C over the PS2 vector-float model (`port/common/ps2_float.h`).
