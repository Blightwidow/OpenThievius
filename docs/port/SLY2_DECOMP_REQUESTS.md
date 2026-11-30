# What the Sly 2 port asked of sly2-decomp, and what is left

A note for the sly2-decomp team, from the 64-bit host port (PR #3). The first version asked for five things; sly2-decomp `80813d5` (PR #87)
did four of them, byte-neutral. A second list went with the handover of `3b6d59a` (PR #88), answered below. Figures are against `3b6d59a`.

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
   description of the GS registers, which are unverified against retail.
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

## Where the whole game's start-up stops (port `tests/run_sly2_whole_game.py`)

The port links every staged unit and runs the game's own `main`. `StartupAll` gets through `StartupDma`, `StartupThread`, the IOP
start-up (a host no-op: the table held retail's raw address 0x1A7630), `StartupGs`, the heap and two more steps, and stops in
`StartupFont`: `InitFonts` walks `D_002BE320`, a table of retail's addresses (`{0x29a7a8, 0x2a28e8}`) as `int`, and reads the `FONTD`
records there. Nothing defines that data (no symbol at 0x29A7A8), and a raw retail address is not a pointer on a host. What would let
it go on: the data typed with real pointers (`FONTD` with its `pfontf`, `pbmp`, `pclut` pointing at defined objects), the table
holding pointers (`FONTD *D_002BE320[2]`), the way the sound and DMA tables were typed. The same will hold for every table of addresses
the start-up and the first frames read; the port can list them (the `int` tables read through casts) if that helps.

## What the port can offer back

- `port/tools/width_debt.py --game sly2` and `stage_sly2.py --check` list the remaining cast sites and which units fail for what; both run
  against a plain checkout.
- The host header versions of your helpers are portable C over the PS2 vector-float model (`port/common/ps2_float.h`).
