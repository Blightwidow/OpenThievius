# What the Sly 2 port asked of sly2-decomp, and what is left

A note for the sly2-decomp team, from the 64-bit host port (PR #3). The first version asked for five things; sly2-decomp `80813d5` (PR #87)
did four of them, byte-neutral. Figures are against `80813d5`.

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

## Still open

1. **Pointers that pass through ints.** 64 of the 4,705 staged units still do not compile for x86-64 (`stage_sly2.py --check`; messages
   "cast from pointer to smaller type"), mostly message handlers and goal code (`HandleSlotSoMessage`, `GoalBrain_Update`, `SetCoinState`...).
   The ones in the graphics path matter first: `gs/FBuildUploadBitmapGifs__FiP3GSBP4GIFS.cpp`, `gs/PqwVifsBitmapUpload__Fi.cpp`,
   `dmas-dzg/InitDzg_file.cpp`, `vifs/__4VIFS_file.cpp`.
2. **Declaration mismatches** (seven units): a variable declared in C linkage in one file and C++ in another (`B_003D4A60`, `g_2dded0`), two
   overloads that differ only in return type (`TriggerRumbleRumpat`), `GetJtFocusScore`, `func_0020CA98`, `ReadVector__18CBinaryInputStreamP6VECTOR_117ED0`.
3. **Data not yet defined.** About 2,400 `D_`/`B_`/`g_` symbols have no definition in the staged tree (the port zero-fills placeholders in
   its tests). The allocator's state (`g_2f6380`, `g_2f6384`, `g_2f6388`, `B_002F638C`, `g_2f639c`, `B_002F6390`, `B_002F63A0`) is one of
   them, defined by the port's `heap.cpp` for now.
4. **C linkage for functions callers declare as C.** `FindMemcardFile` is defined with C++ linkage and called as `extern "C"` from
   `ReadSaveSlot`; the port's link report aliases it, but `extern "C"` on the definition would remove the alias.

## What the port can offer back

- `port/tools/width_debt.py --game sly2` and `stage_sly2.py --check` list the remaining cast sites and which units fail for what; both run
  against a plain checkout.
- The host header versions of your helpers are portable C over the PS2 vector-float model (`port/common/ps2_float.h`).
