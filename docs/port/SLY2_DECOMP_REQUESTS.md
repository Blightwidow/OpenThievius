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

## Where the whole game's start-up stops (port `tests/run_sly2_whole_game.py`)

The port links every staged unit and runs the game's own `main`. `StartupAll` now gets through `StartupDma`, `StartupThread`, the IOP
start-up (a host no-op: the table's raw address 0x1A7630 is still a cast of a constant), `StartupGs`, the heap, `StartupFont` and on, and
stops at the first function that has no C: `AllocZpr` (0x170548, assembly in `config/us/calls.tsv`), which the font and bitmap-upload code
(`font/fun_0015f710`, `gs/PqwVifsBitmapUpload__Fi`, `gs/FBuildUploadBitmapGifs__FiP3GSBP4GIFS`) call to place a block in the GS memory.

### What is left of the list (`port/tools/address_tables.py`)

61 addresses held as numbers: 11 table entries that are sizes, and 50 pointer casts of constants: 27 naming no symbol (`ub-light` 20, at
0x2A68A8 to 0x2A6980 in rodata; `new_14bff8`: 0x2BD4C8 and 0x14C1F0 twice, the latter inside a function; `new_160260`: 0x2C44E4;
`sdk_2c49d4_2c5de0`: 0x23B600, 0x1D0C40, 0x129100), 12 naming a function (the table steps 0x1A7630 and 0x1B2940 among them) and 11 round
numbers. Some are not pointers; the tool says which, a person decides.

## What the port can offer back

- `port/tools/width_debt.py --game sly2` and `stage_sly2.py --check` list the remaining cast sites and which units fail for what; both run
  against a plain checkout.
- The host header versions of your helpers are portable C over the PS2 vector-float model (`port/common/ps2_float.h`).
