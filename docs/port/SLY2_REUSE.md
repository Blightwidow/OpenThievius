# What the Sly 2 port reuses from the Sly 1 port and OpenRAC

The Sly 2 host services (`port/sly2/host`) were first written without checking `port/runtime`, `port/platform` and
`port/common`. This is the audit afterwards: for each piece, what is shared, what duplicated work and was folded in, and what
cannot be shared because of how the two ports address memory.

The deciding difference: the Sly 1 runtime is built for guest memory. Its services take EE addresses (`guest_address`,
`ThreadParam` and `SemaParam` blocks in guest RAM) and sit under hostgen-translated code. The Sly 2 port is route A:
native 64-bit pointers, the matched C compiled for the host. A service that dereferences guest addresses cannot serve it;
a service that only does host work (files, windows, audio, input, float arithmetic, drawing) can.

| Piece | Where | Sly 2 status |
|---|---|---|
| Disc image reader (cooked ISO, raw 2352 Mode 1/2, raw with pregap, ISO 9660 lookup) | `runtime/disc_reader.cpp` | **Shared.** Was in `disc_image.cpp` mixed with guest RAM and Sly 1's extracted-resource catalog. Split out; `disc_image.cpp` keeps the guest copy and the catalog (as a read override), `cd_services.cpp` uses the reader. Sly 2 gained pregap images. |
| Pad (DualShock 2 state, actuators, bindings) | `platform/pad.*`, `platform/sly_input.*` | **Shared** through `openrac::platform::Pad` (`pad_source.cpp`). |
| Float arithmetic | `common/ps2_float.h` | **Shared** (the host helpers' model). |
| Memory card | none in Sly 1 | Sly 2 only (`memcard_services`). |
| Threads, semaphores, interrupts | `runtime/kernel.cpp`, `game/sly1-us/native/*` (`sly1_create_thread`, `sly1_wait_sema` ...) | **Not shareable as is**: they take guest addresses. `port/sly2/host/kernel.cpp` is the native-pointer equivalent (a token scheduler that switches only at kernel calls, so the matched C's unsynchronised accesses stay deterministic). The scheduling ideas are the same; revisit if Sly 1 moves to native pointers. |
| SIF, IOP boot, DMA completion | `runtime/sif.cpp`, `dma.cpp` | **Not shareable**: copy guest RAM spans. Sly 2 answers "no IOP" at the SIF primitives and replaces the IOP at its client APIs. |
| EE/VU register state, `ee.h` | `runtime/ee.cpp` | Not needed: hostgen's output only. |
| Window, clock, frame pacing, GL context | `platform/window.*`, `clock.*`, `gpu_driver.*` | **To reuse** for Sly 2's display and 60 Hz loop. Not wired yet. |
| Sound output (48 kHz stereo SDL stream, push or pull) | `platform/audio.*` | **To reuse** for the `snd_*` boundary. Sly 1 has no sound-library replacement yet, so there is nothing to share but the output. |
| GS packets to pixels | `runtime/gs_stream.cpp` (GIF framing), `gs_dma.cpp`, `renderer/direct.*`, `texture_*` | **To reuse** for the `sceGs*`/DMA boundary: the renderer consumes GIF packets from a FIFO, which does not depend on addressing. The DMA tag walkers (`vif1_dma.cpp`, `gs_dma.cpp`) read guest RAM and need a pointer version. |
| VU1 display list translation | `runtime/vu1_native.cpp` | Sly 1 display lists; Sly 2's differ. Derive from Sly 2's own code. |
| Crash reports, log, env, stats, json | `common/*` | **To reuse** as the launcher is built. |

## Order this implies

1. Sound: build the `snd_*` calls on `platform::Audio` and nothing else.
2. Display: window, clock and the GS FIFO into `renderer/direct`, with a pointer version of the DMA tag walk.
3. Leave the kernel and SIF models separate until route A reaches Sly 1.
