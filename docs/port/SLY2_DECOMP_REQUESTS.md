# What the Sly 2 port would like typed in sly2-decomp

A note for the sly2-decomp team, from the 64-bit host port (PR #3). Everything here is a request, in order of what it unblocks; none is
needed to keep matching. Figures are against sly2-decomp `bd46a37`.

## Where the port stands

The port compiles a staged copy of your matched C for the host (route A: native 64-bit pointers) and replaces what the console provides
(`port/sly2/host`). 4,634 of 4,705 staged units compile clean for x86-64 (the rest are mostly pointer-to-int casts, below). Your own `DMAS`,
`func_00241728`, `SwapGsBuffers`, the SDK's DMA and GS setup, the memory card code, the printf core and the sound wrappers run on the host
against its services, and a window shows a frame per vertical blank. What stops the game's own start-up (`StartupGs`, the allocator, the
first frame) from running is the typing below. Today the port works around each item with a rewrite in `port/tools/stage_sly2.py` that applies
only to the exact retail text; each rewrite does nothing once the source changes, so none of this blocks you.

## Requests

1. **Pointers that pass through ints** (the 63 units that do not compile: `sly2.py`/`width_debt.py` list the sites). Typing the field or the
   argument as a pointer, or as `sptr`/`uptr` where it is an address, is the main route-A work. The ones that block the first frame:
   - the allocator (`memcard-memory/memcard_memory_1ae150.cpp`: `PvAllocSwImpl__Fi` returns `s32`, `func_001AE168` takes the base from
     `(sptr)&D_0047220F` and the top from the literal `0x02000000`, its cursors are `s32`; its stubs `malloc` and `free` return 0 and nothing and
     would replace the C library's on a host). The port types it with a set of edits today and runs the game's allocator on a host heap;
     typing it in the source (and giving its state a definition in the data) would remove them;
   - `McRead`/`McWrite`/`FindMemcardFile` (the buffer, the result and the path as `s32`; `McWrite` is `void` and relies on `$v0`);
   - `snd_SoundIsStillPlaying_CB` and `snd_SendIOPCommand21` (a callback and its argument as ints);
   - `DMAS_DetachCopy` (`*ppqw = (unsigned)dmas->pbBase`) and `func_00241728` (the first tag as `s32`).
2. **`GIFS` and `DMAS` as one class with a real vtable.** `gifs/__4GIFS_file.cpp` reads its object through padded structs that assume 4-byte pointers
   (`cur` at `0xC`, the vtable pointer written by hand at `0x18`) and calls `Reserve` virtually; on a 64-bit host the pointers are 8 bytes and
   the compiler's own vtable pointer sits at offset 0, which nobody sets. `DMAS` (in `dmas/StartupDma_file.cpp`) has true pointer fields, so
   the two disagree. Declaring the members (`pbMax`, `pbBase`, `pbCnt`, `pbCur`, ...) with real types, and `GIFS : DMAS` with the virtual
   in one place, would let `BuildClearGifs`, `StartupGs` and every packet builder run.
3. **An address macro for the DMA, and one for the registers.** Two small header macros, the identity on the console, would replace the port's
   rewrites and make the intent visible:
   - `DMA_ADDRESS(p)` where a pointer goes into a DMA tag or a transfer call (`AddDmaRefs`, `AddDmaCall`, the chain addresses of display-list
     records, `func_00241728`; also `SaveSprBuf`'s argument list and the `| 0x20000000` uncached alias in `SaveSprBuf` and `CMpeg_Start`). A
     DMA tag holds 31 bits, so a 64-bit pointer cannot go in; the port translates at that boundary with a table of registered regions.
   - `EE_REGISTER(type, address)` for the 185 casts of constants in `0x10000000`-`0x12001FFF` (`*(volatile u32 *)0x1000F590`...): a host cannot
     map those addresses, so the port points them into a block of host memory. On the console the macro is the same cast.
4. **Data typed to its use.** The data files hold addresses and function pointers as `unsigned int` (for example the sound client's callback
   tables in `data/sdk.cpp`, `D_002C46A4` as a function pointer, and the DMA channel table `D_002C6710`, which also carries four words of an
   unrelated string). On a 64-bit host the code reads them as pointers. The port splits the channel table by hand today; typing the data
   where the code reads it would remove that. About 2,400 `D_`/`B_`/`g_` symbols have no definition in the staged tree yet (the port zero-fills
   placeholders for its tests).
5. **Semaphore parameter labels.** `NewSema_file.cpp` writes the maximum count at `+4` and the initial count at `+8`, which is the EE's
   layout; `sdk/fun_00235388.cpp`, `sdk/sceSifBindRpc.cpp` and `sdk/fun_002394b8.c` name `+4` `initCount` and `+8` `maxCount`. The values they
   store (`SceKerneltopThread`: 0xFF at `+4`, 0 at `+8`; the bind semaphore: 1 at `+4`, 0 at `+8`) are max-then-initial too. The port's kernel
   model followed the labels at first and a semaphore the game made empty started full.

## Smaller things

- `VBlankS_Interrupt__Fi` and `ResetGs__Fv` are in `blockers.tsv` as blockers with C, but their C is plain once `MemoryBarrier` and
  `EnableInterrupts` have host versions, which they do. The port stages them as plain.
- `fun_00232520.cpp` defines `snd_SendIOPCommand21`, while `MANIFEST.tsv` and its caller (`fun_00232500.cpp`) call it `func_00232520`.
- `MemoryBarrier()`/`EnableInterrupts()` at the end of an interrupt handler read well; the same for a short note where a function relies
  on a register left behind (`McWrite`).

## Things that already helped

`calls.tsv`, `host_syntax.tsv`, the shared helpers with `inline_functions.tsv`, the fixed `sizeof` padding, and the helper-covered
classification. The port warns when you add a helper it has no host version of (`stage_sly2.py`), and the four from `bd46a37` are covered.

## What the port can offer back

- `port/tools/width_debt.py --game sly2` and `stage_sly2.py --check` list the remaining cast sites and which units fail for what; both run
  against a plain checkout.
- The host header versions of your helpers are portable C over the PS2 vector-float model (`port/common/ps2_float.h`) and can be reused if you
  want a host-side check of the helper contracts.
- If you adopt `DMA_ADDRESS`/`EE_REGISTER`, the matching rewrites in `stage_sly2.py` can be deleted, which is the aim.
