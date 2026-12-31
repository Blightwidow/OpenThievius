<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Sly 1 native graphics handoff history

This file contains part of the dated experiment log. Start with [SLY_GRAPHICS_HANDOFF.md](SLY_GRAPHICS_HANDOFF.md) for current status and next steps; open history only for evidence behind a decision. Findings may be superseded, and the split files are not strictly chronological. Artifact names refer to local, ignored outputs and are not included in the repository. `local-artifacts/` is a portable placeholder for an original workstation output root, not a directory supplied by a fresh checkout.

## Native VU1 particle instruction support (2026-11-29)

The bounded hidden native run stopped in VU1 entry `0x110` at PC `0x157`,
where the US retail microcode disassembly identifies `ESIN P, vf21w`. After
adding the generic scalar EFU operations to the port runtime, it advanced to
PC `0x191`, `ESQRT P, vf22y`; that operation is now covered by the same
instruction family. The uploaded program matches Sly1-NX's chunk hash
`1AE4A8D6` and its `Particles` entry. This adapts instruction semantics into
our native runtime; it does not route graphics through Sly1-NX's VU1/GS
renderer. The matching decompilation sources remain untouched.

The next bounded run passed entry `0x110` and reached a separate budget stop at
entry `0x26d`, PC `0x28c`, after its scoped 16,384-instruction allowance.
Sly1-NX maps this address in chunk `7B92AF0F` to `Outlines`, which projects
vertices and writes GS packets. Since native OpenGL is the target, do not add
that VU/GS renderer handler to the native display path. At the stop VI8=145
and VI9=1; keep the limit finite and trace the live loop only if it affects
native game progress. The build and trace are in
`local-artifacts/native-vu26d-budget-20261129/`. No current capture from this
run demonstrates a graphics improvement or playability.

An earlier exact-signature handler for Sly1-NX's `MatrixAt14` microprogram at
entry `0x318` also removes the prior VU budget stop at that entry. It matches
the six uploaded instruction pairs and executes the matrix in port runtime
code only. Its capture still shows the known malformed Paris roof and
distorted Sly:
`local-artifacts/native-vu318-handler-20261128/frame-07.png`.

## Native OpenGL scene upload (2026-11-28)

The regular native scene pass formerly called `glBufferData` once per mesh
draw, including repeated material passes over the same vertex data. It now
packs the completed scene snapshot and uploads the unchanged vertex stream
once per pass, then draws each mesh at its offset. Diagnostic modes that
expand or scale vertices retain their existing per-draw path. The bounded
headless Paris capture recorded one 627,480-byte upload for 463 meshes and
17,430 vertices. Compared with the prior frame, about 0.21% of pixels differ;
the image remains visually the same, with the known oversized roof, distorted
Sly, and mostly gray buildings. This is a reduction in buffer upload calls,
not a measured frame-rate result. The build and run are in
`local-artifacts/native-batched-upload-20261128/`.

The next graphics work remains geometry/topology and player pose correctness,
followed by the native OpenGL model-lighting/material path. Do not infer that
this performance change fixes any of those visual blockers.

> Dated entries below are a chronological evidence log. They may preserve
> superseded hypotheses and next steps; use the latest checkpoint at the top
> for current status.

### Native pad setup and queue trace (2026-11-28)

The native SDL pad report was already reaching Sly, but the port adapter
returned 7 for the current DualShock ID and 0 for the extended ID. That kept
the matched pad state machine at step 1, where `PollPadInput` does not decode
the sticks. Comparing against the pinned
[sly1-nx pad implementation](https://github.com/SlyC00per/sly1-nx/blob/2a7524a47c6fdbf1584469c7d33aaa7731bed17c/port/platform/pad.cpp)
showed that both IDs should be 7 and the analog-mode request should complete
locally. The port-only replacements in `func_002042C8.cpp` now do that without
changing `sly1-decomp`. The game reaches pad step 2 and decodes injected left
stick X `0xff` as `1.0` in the global pad record.

The player still receives `g_blankPadRecord`: `g_padRouting` is 0 while
`g_padSelectFlags` is `0x6`. The control trace identifies the active item as
queue index 5, kind 6, target object 2435. Across the longer run Sly's position
moved from roughly `(-4353, 9221, 171)` to `(-3789, 9121, 120)` toward the
target. Keep this separated from controller response because the queue
currently owns movement and masks the record passed to `ControlPlayer`.

Before the 80-second run could verify queue completion, native VU1 packet
processing stopped at PC `0x28b` during an `MSCAL` submission, stream offset
`0x11e470`. The client then exited with SIGSEGV. The window had already shown
the native OpenGL Paris frame with a dominant malformed roof and broken Sly;
this run used the native launcher, not a PS2 emulator. Keep the native OpenGL
renderer as the display path. Diagnose the guest-side packet submitted at the
fault before changing its instruction budget or treating the VU1/GS diagnostic
renderer as a fix. Details and artifacts:
[`PLAYABLE_TODO.md`](PLAYABLE_TODO.md#current-checkpoint-2026-11-28),
`local-artifacts/native-pad-playability-20261128/run.log`, and
`local-artifacts/native-pad-playability-20261128/frame-07.png`.

### Restore collider mesh world transforms in the native port (2026-11-22)

The previous port-only `func_001B8820` copied source mesh bytes into the
destination without transforming them. This function is still an `ASM_FUNC`
in the decomp, and `ComputeColliderWorldFrame` calls it to populate the
world-space collision mesh. Sly's probe vertex therefore remained local at
`(0, 0, -40)` while the player center was `(-4314, 9489, 119)`. In
`ApplyPlayerDefaultSteering`, that pivot arm combined with angular acceleration
to produce horizontal forces near `(1,897,876, 862,863)`.

The separate port backfill now applies rotation and translation to mesh
vertices and face points, rotates face normals, and recalculates each plane
offset from its indexed transformed vertex. The decomp checkout is unchanged.
A bounded hidden run against the configured US ELF and ISO confirms the probe
stays about 40 units below the center and those forces fall to single digits.
The timeout exit was expected. This fixes the diagnosed drift cause, but the
native OpenGL image still has the large roof artifact and Sly is in a T-pose;
the port is not yet playable.

Latest capture:
`local-artifacts/native-player-motion-fixed-20261122/frame-07.png`.
Trace:
`local-artifacts/native-player-motion-fixed-20261122/run.log`.
Next verify movement and input against PCSX2 over a longer interval, then
investigate the remaining roof geometry and animation pose separately.

### Correct the player-motion trace target (2026-11-22)

The previous TODO's proposed “class 0x14 update” was based on a mistaken class
assignment. Decomp `class_descriptors.cpp` identifies class 0x14 as
`TintBlendCollider`; the player is class 0x07. The matching player path is slot
73 `ControlPlayer` in `player.cpp`: it calls `DrivePlayerFromEntryQueue` when
an entry queue is active. Queue kind 6 computes a heading toward its target and
sets stick level. In state 1, `ControlPlayer` calls `SetPlayerBlendWeights`,
which sums animation motion into `headingVelocity` (`player_request.cpp`).

The new trace shows normal game-clock dt (about 0.02 s), transient horizontal
acceleration as large as `-793367, 987609`, and zero pending move at the sampled
frame boundaries. At frame 300, Sly is near `(411,-732,-4602)` with velocity
`(240,-195,-5)` while target 2435 remains at `(-3603,9087,86)`; at frame 500
Sly is still drifting away. This rules out a bad frame delta and a still-queued
`+0x490` move, but does not locate the velocity write. Trace the player update
and collision/impulse path where `v150` or `v170` changes before changing matched
game code or native OpenGL transforms. Run log and native OpenGL frames:
`local-artifacts/native-player-motion-trace-20261122/`.

### Recheck full-frame vertical scale (2026-11-22)

A fresh hidden native OpenGL capture set `OPENRAC_SLY_WORLD_SCREEN_TO_CLIP_Y_SCALE=1`
to compare against the default `0.5` mapping. The test doubled vertical clip
scale as expected: Sly and nearby surfaces occupy more vertical space, but the
large roof still dominates and Sly's shape remains broken. It does not resolve
the renderer blocker. Keep the default `0.5` conversion for the two-field host
frame and leave the full-scale value diagnostic-only. Capture and run log:
`local-artifacts/native-gl-y-scale-check-20261122/y-full/`.

### Identify the moving Paris camera state (2026-11-22)

With the hidden menu driver, `OPENRAC_TRACE_CAMERA=1` logged camera position
`(-4129.6, 9129.7, 104.2)` at game frame 140 and `(9034.7, 6867.6, 104.2)` at
frame 500. No scheduled direction input was sent until host present 500. From
frame 180 onward, the one logged view-projection row stayed effectively
constant while camera position advanced steadily; the trace did not log the
other matrix rows. The world view is moving automatically during this run; it
may be the Paris opening sequence, but the trace alone does not identify the
active sequence. The prior D-pad screenshot run cannot attribute its visual
changes to input because it did not control for this camera path. First match
the current game state and camera point to the supplied PCSX2 reference, then
investigate mesh placement at a comparable point. Do not patch camera values
based on unmatched frames. Trace: `/tmp/sly-native-camera-input-20261122.log`.

### Build-tree correction and latest visible frame (2026-11-22)

The ordinary `build/port/wave55-sdl32` cache was stale: decomp snapshot
`8f7a85a3`, native Sly OpenGL renderer OFF, and VU NDC diagnostic renderer ON.
I reconfigured it against decomp `6d12fbc8` with native OpenGL ON and VU NDC
OFF, then rebuilt `port_native_sdl_host32`. A hidden run against the US ELF and
ISO reached UI state 3 and captured eight post-world frames. Frame 7 shows the
Paris sky, buildings, rooftops, and Sly in a recognizable pose, but the camera
composition/geometry is badly wrong: a roof fills most of the foreground and
Sly floats high at the right edge with broken geometry. This is visible native
game output, not a playable scene. Image and log:
`/tmp/sly-native-default-build-20261122/frame-07.png` and
`/tmp/sly-native-default-build-20261122.log`. The run ended at its deliberate
15-second timeout (137). Check cached renderer options when switching build
trees; changing the default does not rewrite existing cache entries.

### Capture the native world after drawing (2026-11-22)

`OPENRAC_DUMP_NATIVE_WORLD_FRAME` used to read the framebuffer before the
native world pass, so its files could be black even when the presented frame
contained the level. The capture now happens after the native OpenGL world and
packet passes, honors `OPENRAC_DUMP_NATIVE_WORLD_FRAME_DIR`, and reports
`stage=after-world`. A hidden host32 run using the configured US image reached
UI state 3 and saved eight nonblack frames. The last frame shows sky,
buildings, and a large malformed roof; the newer corrected-build frame also
shows Sly high at the right edge with broken geometry. This fixes capture
timing, not the rendered scene. Keep work on the native OpenGL path; do not
switch to the PlayStation VU renderer. The run log and captures are under
`/tmp/sly-native-postdraw-20261122/`.

The same run traced roof source `0x00a13300`; its captured material state
reports `prim=0`. That state alone does not prove the effective geometry
primitive because the matched mesh builder passes the strip through a later
VU program. Do not switch the OpenGL primitive mode from this value. The roof
geometry and camera-space mismatch remain unresolved.

### Trace native facade neighbor submissions (2026-11-22)

A hidden host32 run reached Paris gameplay with
`OPENRAC_NATIVE_SLY_WORLD_RENDERER=ON` and
`OPENRAC_NATIVE_VU_NDC_RENDERER=OFF`. Filtering the native OpenGL present by
owner `0x00a80820` and source `0x00a14110` found four facade submissions at
requests `0x005e5980`, `0x005e5e00`, `0x005e5c00`, and `0x005e5f80`. Each has a
different run-local part pointer, 16 or 30 vertices, and the same TEX0. Their
projected bounds cluster into two separated pairs; this confirms the wall
source appears in multiple placements, but does not explain the gaps or prove
that the draws are neighbors in world space.

A transform audit for request `0x005e5980` records model translation
`(-34333.1, 4856.23, -236.803)`, the part matrix at the same address and values,
and request/part-local position `(-26023.2, 33707.1, -3479.46)`. This does not
show a malformed native matrix, but one request cannot validate the placement
of the other facade pieces. A combined vertex/matrix trace maps four draws to
these world-space bounds (x, y, z):

* `0x005e5980`, 16 vertices: `[-27956,-24090]`, `[31769,35645]`, `[-4489,-2470]`
* `0x005e5e00`, 30 vertices: `[-28061,-24093]`, `[31801,35493]`, `[-2405,-362]`
* `0x005e5c00`, 16 vertices: `[-27986,-24806]`, `[21766,24451]`, `[-4461,-1579]`
* `0x005e5f80`, 30 vertices: `[-27959,-24808]`, `[21811,24317]`, `[-1486,1429]`

Within each pair, the x/y bounds overlap and the z intervals nearly abut
(gaps of 65 and 93 units). For these four draws, the source coordinates and
model transforms therefore compose into two plausible facade sections; this
does not explain the full frame's overlapping roof and open gaps. The captured
16-vertex sequence repeats position indices between faces, consistent with
the existing strip-with-connectors interpretation. Keep the global native
OpenGL topology and transform conventions unchanged. Next identify the draws
at the visible roof/facade gaps and determine whether they are absent from the
native mesh snapshot or rejected/occluded after submission.

The bounded run used the configured US ISO and process-local menu controls; it
did not send desktop input. The timeout exit was expected. Logs and capture:
`local-artifacts/native-gl-facade-neighbors-20261122/owner-source.log`,
`local-artifacts/native-gl-facade-neighbors-20261122/transform.log`,
`local-artifacts/native-gl-facade-neighbors-20261122/vertex-stream.log`,
`local-artifacts/native-gl-facade-neighbors-20261122/combined.log`, and
`local-artifacts/native-gl-facade-neighbors-20261122/frame.png`.

### Honor GS texture minification in native OpenGL (2026-11-22)

The native world renderer previously forced `GL_NEAREST` for every texture's
minification filter. The facade material uses TEX1 `0x61`, whose MMIN field is
1 (linear) and whose MXL is zero; it also requests linear magnification. The
native OpenGL path now maps the linear MMIN modes (1, 4 and 5) to `GL_LINEAR`,
matching the existing DirectRenderer's single-level filter choice. The host32
SDL target rebuilt, and a bounded native OpenGL run reached the Paris scene
and captured frames. The scene remains distorted; this corrects texture
sampling only and does not explain its geometry or composition.

Build settings were `OPENRAC_NATIVE_SLY_WORLD_RENDERER=ON` and
`OPENRAC_NATIVE_VU_NDC_RENDERER=OFF`. Build warnings remain in staged retail
units; linking completed successfully. Capture and run log:
`local-artifacts/native-linear-min-filter-20261122/`.

### Identify the native OpenGL facade source (2026-11-22)

The white walls in the full native OpenGL scene are submitted from source mesh
`0x00a14110`. Isolating this source produces the expected windowed facade
surfaces; the output is still only a diagnostic source-only view, not a full
building. Its native draw uses a 128x128 texture with TEX0
`0x20040e45dd40aa40`, TEX1 `0x61`, CLAMP `0`, ALPHA `0x44`, and TEST
`0x717eb`. The UV range extends beyond 0..1, so repeat addressing agrees with
the observed inputs. Do not change UV scaling or wrap based on the isolated
facades.

The representative source mesh has 16- and 30-vertex submissions. The
request's row-vector transformed centroid is about 48 units from its queued
origin, supporting the current transform convention for that draw only. The
retail `BuildStripMeshPacket` implementation emits positions and UVs in
`VertexRefs` order, then queues each `FrameSource`; the latter's stride is a
per-frame quadword count, not a primitive boundary. Repeated position
references in the submitted sequence are therefore not evidence for splitting
the draw. An opt-in split diagnostic changes panel edges but does not restore
scene continuity; keep it disabled.

This narrows the visual blocker: the native OpenGL path receives and samples a
real facade draw, and this representative transform is plausible. The full
scene still has detached, overbright facades, so continue at native draw-state
and scene composition level. Do not route display through the PlayStation VU
renderer. Run-local traces and captures:
`local-artifacts/native-gl-building-source-a14110-20261122/`.

### Isolate a native OpenGL roof draw (2026-11-22)

The native GL submission record now carries the guest owner and model-part
addresses. `OPENRAC_TRACE_SLY_GL_UV_OWNER` and
`OPENRAC_TRACE_SLY_GL_UV_PART` can be combined with the request filter, so a
reused stack request no longer mixes unrelated parts. The host32 target
rebuilt successfully.

A visible run isolated request `0x005e5000`, owner `0x00a80820`, part
`0x00bd5250`. It contains two source meshes, each submitted in three material
passes. Source `0x00a13940` uses normalized UVs and resolves to PSMT4 texture
TBP `0x29e0` (128x128). The dumped palette conversions show a stone roof
texture. Rendering this source alone through native OpenGL produces a textured
roof fragment at the lower left of the frame; it does not reproduce the white
wall facades in the full scene. This confirms that texture lookup and GL
sampling work for this source, while the isolated piece remains incomplete.

Do not tune the texture conversion from this draw. Next identify the source,
owner and part covering one of the white wall faces, then isolate that same
draw and compare its native inputs. Logs and local captures:
`local-artifacts/native-gl-draw-identity-20261122/retry/run.log`,
`local-artifacts/native-gl-facade-texture-audit-20261122/textures.png`, and
`local-artifacts/native-gl-isolated-facade-20261122/frame-02.png`.

### Trace one architectural mesh on the native OpenGL path (2026-11-22)

The scene-mesh trace now applies owner, part and source filters before its
four-record cap; this avoids losing the requested draw when unrelated meshes
arrive first. A startup-filtered run identified source `0x00a14070`, kind 0,
with 29 vertices, under owner `0x00a80820` / part `0x00bd7fd0` in that run.
Its three material passes use the same geometry and different texture palette
addresses. Source and part addresses are run-local; do not treat them as stable
asset identifiers.

Isolating that source through native OpenGL shows several detached angular
shapes. They remain when solid-color mode bypasses texture sampling, so texture
conversion is not the cause of those shapes. A transform audit puts the
transformed mesh centroid about 872 game units from the request origin, within
the part's 2,592-unit radius; this does not prove that the transform matches
retail, but it gives no evidence of a gross translation error. All 29 vertices
project inside clip space, close to the far depth range. Repeated source
vertex references occur at indices 8, 14 and 22; the opt-in strip-splitting
hypothesis changes the draw but does not make the isolated geometry coherent.
Keep that experiment disabled by default.

This is an architectural-mesh candidate, not yet a confirmed source for the
white facades. Next map a clearly visible facade in the normal full scene to
its current owner/part/source, then compare its source references, UV/material
passes and matrix against the matching draw. All experiments kept native
OpenGL as the display renderer; source filtering, solid-color and strip
splitting were process-local diagnostics, and none changes the default
configuration. Evidence:
`local-artifacts/native-gl-facade-owner-trace-20261122/startup/run.log`,
`local-artifacts/native-gl-facade-transform-20261122/run.log`,
`local-artifacts/native-gl-isolated-facade-candidate-20261122/frame-10.png`,
`local-artifacts/native-gl-solid-facade-candidate-20261122/frame-10.png`, and
`local-artifacts/native-gl-firstpass-facade-20261122/frame-10.png`.

### Recheck the current native OpenGL scene and UV trace (2026-11-22)

The current host32 build has `OPENRAC_NATIVE_SLY_WORLD_RENDERER=ON` and
`OPENRAC_NATIVE_VU_NDC_RENDERER=OFF`. A fresh visible run used the existing
process-local save selection and the configured US disc from
`local Sly 1 disc directory/`. It reached Paris world `0x870cf0`,
advanced to roughly 800 game frames, and accepted 2,443/2,443 graphics DMA
submissions. The captured native OpenGL frame still shows disconnected white
facades and a dark ground; it is not a playable milestone.

The original request-only trace for `0x005e5000` reported normalized UVs but
mixed different source meshes and parts because that request address is
reused. The follow-up above adds stable owner/part filters and isolates one
actual source. Do not use the original mixed trace as evidence for a texture
change. No renderer output behavior changed during this trace work.

Run log and capture:
`local-artifacts/native-gl-frame-source-check-20261122/run.log` and
`local-artifacts/native-gl-frame-source-check-20261122/frame-07.png`.

### Correct the port-only camera value-tree backfill (2026-11-22)

Keep rendering on native OpenGL. The active Paris world (`0x00870cf0`) has a
468-node value tree and 26 area masks. A path trace exposed a bug in the
port-only `func_001EEBB0` backfill: it treated the tree as a one-way chain and
usually followed `above`, even when the point selected `below`. For the
startup camera point, the correct tree walk reaches tagged leaf 1 and expands
it through the value table to camera mask `0x01000021`; the old backfill
returned zero. The normal scene queue now uses `views=0x01000021` rather than
the all-areas reset value. On a fresh run, the 1,910-part queue records 767
area-mask rejects, 1,091 plane rejects and 52 queued parts. As the camera
moves outside the tree's populated leaves, lookups can return zero and the
matched camera logic retains the last nonzero mask.

The native C and host32 port backfills now follow the selected `below` or
`above` child and expand a tagged leaf through the value table. They remain in
the port and are separate from the unchanged `sly1-decomp` ASM declaration.
An opt-in `OPENRAC_NATIVE_IGNORE_AREA_MASK=1` comparison still bypasses only
the area test in the staged `point_graph.cpp`; plane and fade culling and the
native OpenGL renderer remain active. It produces a fuller Paris street view
than the normal area-cull capture, but is diagnostic and is not the default.
The scene still has detached or incomplete buildings and is not playable.

Trace and capture files:
`local-artifacts/native-present-mesh-trace-20261122/value-tree-fixed-default/`,
`local-artifacts/native-present-mesh-trace-20261122/value-tree-path/`, and
`local-artifacts/native-present-mesh-trace-20261122/area-mask-bypass/`.

### Scene submissions disappear before OpenGL (2026-11-22)

A new opt-in trace in `port/runtime/sdl_renderer.cpp` logs per-mesh clip bounds
for four selected native OpenGL scene presents:
`OPENRAC_TRACE_SLY_PRESENT_MESHES=1` and
`OPENRAC_TRACE_SLY_PRESENT_MESHES_START=N`. It reports the guest draw request,
source mesh, instance, projected and in-clip vertex counts, texture key, and
NDC bounds. One normal startup run with the existing process-local save choice
showed many Paris level meshes with valid clip bounds at scene sample 503.
Another run showed only three backdrop meshes at scene sample 700; the city
meshes had already been culled before the OpenGL renderer received them. See
`local-artifacts/native-present-mesh-trace-20261122/final-baseline-500/run.log`,
`local-artifacts/native-present-mesh-trace-20261122/run.log`, and the frame
captures in the same directory.

The camera trace in
`local-artifacts/native-present-mesh-trace-20261122/baseline/run.log` shows
`areaMask=0x0fffffff` from the Paris world transition through at least game
frame 780 while the camera moves across the level. This points upstream to
the game's area visibility selection, not OpenGL clipping or draw submission.
Earlier value-tree tracing on a separate level showed lookups returning zero;
that result does not establish the current world's tree contents. Inspect the
active world's value-tree lookup and area mask before changing GL projection,
mesh topology, or draw state. Keep display rendering on native OpenGL. A
temporary attempt to force the mask during this startup path crashed when the
write first took effect; that override was removed and is not part of the
port.

### Native level rendering after the transform backfill (2026-11-22)

Stay on the native OpenGL renderer. A bounded hidden run with the existing
process-local save-prompt selection reached world `0x870cf0` / UI state 3 and
advanced beyond 490 game frames. It no longer stops at missing function
`func_00158630` (`ComputeChainedWorldFrame`): the native port now supplies a
separate C transform-chain backfill at
`port/game/sly1-us/native/func_00158630.cpp`. This is not a VU renderer change
or a change to sly1-decomp. Replace the backfill if/when the decomp provides a
C implementation.

The native capture now contains visible sky, water, building and rooftop
geometry. The buildings are still detached and badly composed, with missing
surface detail; this is not yet a playable scene. Next trace the inputs to the
native OpenGL draw path and correct object placement/scene assembly while
preserving the renderer choice. Build log:
`local-artifacts/native-updated-decomp-20261122/chained-frame-backfill.log`.
Captured frame:
`local-artifacts/native-updated-decomp-20261122/chained-frame-capture/frame-01.png`.

### Correct the native OpenGL screen Y origin (2026-11-22)

The host renderer converts the retail 640x224 GS screen field into OpenGL
clip space. The direct 2D renderer already maps top-origin GS Y to OpenGL with
a negative Y scale. I added `OPENRAC_SLY_WORLD_SCREEN_TO_CLIP_Y_FLIP` as a
native OpenGL comparison, then captured the same gameplay state with and
without it. Positive Y leaves the facades above the starry ground; negative Y
puts the sky above the facades and roof foreground, matching the orientation
in the supplied PCSX2 capture at
`/tmp/sly-reference-yflip/reference30.png` and
`/tmp/sly-reference-yflip/reference38.png`. This provides both a coordinate
convention basis and a visual reference. The native OpenGL renderer now flips
Y by default; setting the option to `0` restores the former positive-Y path.
The host32 target rebuilt successfully (194/194 decomp units, 85/85 port
backfills, 98 missing-function traps). A fresh run with no Y override logs
`clip_y_sign=-1` and reproduces the corrected orientation. It still has
disconnected facades and no confirmed playable character, so this is a
vertical-orientation correction, not a playable milestone. Default capture:
`local-artifacts/native-yflip-ab-20261122/default-fixed/sly1-native-frame-63.ppm`;
positive-Y capture:
`local-artifacts/native-transform-followup-gameplay-20261122/sly1-native-frame-63.ppm`;
explicit flip A/B:
`local-artifacts/native-yflip-ab-20261122/compare.png`.
Both launcher runs used SDL offscreen and ended at their planned 12-second
timeout (137); no launcher remained running. No VU renderer or matched game
code changed.

### Native OpenGL coverage and transform follow-up (2026-11-22)

Two fresh bounded offscreen runs used the current host32 build with the native
OpenGL world renderer enabled and the VU NDC renderer disabled. The first
targeted request `0x005e4f00`: its three mesh centroids, after the existing
row-vector model transform, are 149, 267, and 1,325 units from the game's
queued part position; all are within the part radius of 2,402. The alternate
column-vector interpretation misses that position by about 14,500 units. The
submitted model matrix is the same as the part matrix. This supports the
current per-object matrix convention for this draw, without proving every
object transform.

The same run captured the native camera matrix. Using its rounded trace values,
the player target point and the `0x005e4f00` facade centroid both project near
the center of the view (NDC approximately `(0.07,-0.01)` and `(0.01,0.04)`).
This is consistent with the camera aiming into the scene; it is not a precise
reference-image match. A gameplay-latched capture still shows detached
façades, so do not change the global projection or camera matrix on this
evidence. Frame and transform log:
`local-artifacts/native-transform-followup-gameplay-20261122/`.

A separate native OpenGL coverage trace sampled the stable gameplay scene.
Request `0x005e4f00` has 70, 29, and 23 visible triangles across its three
submitted strips, with substantial central coverage. Request `0x005e5000` has
14 of 14 strip triangles visible. The earlier extreme clip-space candidates
`0x005e4800` and `0x005e4880` contribute only narrow left-edge coverage in
the sampled frame. The renderer is rasterizing these central scene meshes;
their current appearance cannot be explained by the draws being wholly
clipped or rejected. The capture still visibly contains disconnected
façades. Next compare the native OpenGL mesh composition and neighboring scene
draws around these requests, keeping the sampled vertex order and per-draw
transforms intact until a mismatch is demonstrated. Do not add or tune a
PlayStation VU renderer or change matched game code. Coverage log and frames:
`local-artifacts/native-coverage-followup-20261122/`.

### Reconfirm backdrop versus scene geometry (2026-11-22)

A fresh bounded host32 run used the native OpenGL renderer and skipped only
backdrop draw requests `0x005e5380`, `0x005e5300`, and `0x005e5280`. The
resulting frame loses the starfield while the detached textured facades remain
in the same suspended layout. The run still reaches Paris world `0x870cf0`
with `ui_state=3`; the renderer reports three skipped requests. This confirms
the backdrop produces the background but is not the source of the broken
building placement. Keep the established native projection scale and backdrop
path unchanged. Next trace the ordinary scene draws' object transforms and
their relationship to the shared camera in a stable gameplay state, beginning
with the visible building requests already identified below. Keep all visual
work in the host OpenGL renderer; no PlayStation VU renderer or matched game
code changed. Capture and log:
`local-artifacts/native-quad4-check/backdrop-skip-current/`.

### Reject four-reference splitting for the clipped building (2026-11-22)

Kept this experiment on the host OpenGL draw inputs. A filtered capture of
request `0x005e5000` with its default ordered triangle strip shows the existing
clipped slab. A temporary opt-in diagnostic drew each four `VertexRefs` as a
separate four-vertex strip; the same draw collapsed to a thin line. That
disagrees with the four-independent-quads hypothesis, so I removed the
diagnostic code and left default submission unchanged. Do not use this split
rule for other meshes without evidence. The comparison does not explain the
full-scene fragmentation. Images and logs:
`local-artifacts/native-quad4-check/`. After removing the experiment, I
rebuilt the clean host32 target and captured the full native OpenGL scene; it
shows textured façades and the player target, with large detached fragments
still visible at
`local-artifacts/native-quad4-check/full-scene/sly1-native-frame-00.ppm`.
Native OpenGL only; no VU renderer or matched game code changed.

The completed decomp's `BuildStripMeshPacket` copies the `n` positions in
`VertexRefs` order, then loops `mesh->strips[]` to queue `FrameSource` data.
`FrameSource.stride` counts quadwords per frame; it is not a vertex span or a
four-vertex boundary. This supports keeping the ordered stream intact and
confirms that material/source records are not geometry partitions. It does not
prove the VU program's final primitive assembly for every mesh. A later native
capture at host presents 220–223 remains visually stable with 165 world draws,
so the fragments are not a transition-frame artifact. The supplied PCSX2
video reaches the title scene and is not an identical gameplay camera for
pixel comparison. The earlier Paris traces reported 312–315 world draws;
verify the active world/route before treating those counts as comparable.
Settled frames and trace: `local-artifacts/native-quad4-check/settled2/`.

### Native OpenGL depth trace for a visible building (2026-11-22)

Kept this check in the host OpenGL renderer. A fresh bounded hidden run of the
configured US ELF and Documents ISO traced visible Paris building request
`0x005e5000` (source mesh `0x00a14110`). Its GS TEST state has ZTE enabled and
`ztst=3` (GREATER). At the OpenGL submission boundary, the depth function is
`GL_GREATER`, clear depth is 0, and the depth range is 0..1. The uploaded
projection places this draw at window depth 0.00746..0.01396. This is
consistent with the reversed-depth comparison and confirms that the draw is
not rejected by a clear-depth mismatch. Do not change this native depth
mapping based on the current evidence. The geometry remains fragmented; this
trace does not explain the full-scene distortion. Inspect the selected retail
output packet's PRIM and emitted vertex order only as diagnostic evidence,
then implement any proven primitive assembly in the native OpenGL path. Do not
use that packet to render through a PlayStation VU path. No matched game code
changed. The host32 build succeeded; the hidden run ended at its planned
12-second timeout (137) with no launcher left running. Trace:
`/tmp/sly-native-depth-audit-20261122/run.log`.

### Keep topology work on the native OpenGL inputs (2026-11-22)

A fresh bounded run of the current host32 build traced accepted GIF appends
after index 3000, reaching the state-driven menu's world-load page. The trace
contains 3,875 VU XGKICK appends, 147 VIF DIRECT appends, and 74 GIF DMA-chain
appends. Only 18 of the sampled VU XGKICK summaries contain XYZ writes, with
one or two coordinates per append; the summaries do not expose a complete
world triangle batch to use as a direct topology oracle. The native OpenGL
renderer instead submits from the game-built `VertexRefs` position stream and
the captured model/camera transforms. Continue validating that host input and
its primitive assembly there; do not use the VU path to draw the scene. No
renderer or matched game code changed. The run ended at its planned 12-second
timeout (137), with no launcher left running. Trace:
`/tmp/sly-native-primitives-20261122/run.log`.

### Keep graphics work on native OpenGL (2026-11-22)

The target is the port-owned OpenGL renderer. The host32 build runs the
recompiled game logic to gather mesh and material inputs, then submits those
inputs to OpenGL; it does not use the PlayStation VU renderer for the displayed
world. Keep future graphics fixes in that native path and in port-owned
adapters/shaders. Do not add a VU renderer as an alternate way to draw the
scene.

Corrected the optional `OPENRAC_TRACE_NATIVE_LIGHTS=1` probe to distinguish
`PartHeaderBatch.lightCount` (the strongest-light mode) from the two
`CollectLightsForSphere` counts, and to inspect the stack-based selected-light
list. In the opening gameplay capture, the first 48 model requests report
`selected=0`; several are marked `lit=1` and have strongest mode 0. This
capture therefore does not identify selected dynamic lights as the cause of
the distorted geometry. Keep this probe diagnostic-only; it is not a renderer
fix. Its log is `/tmp/sly-native-gameplay-latched-20261122/lights-corrected.log`.
No matched game function or PlayStation VU renderer code changed.

### Recheck the native projection against the presented frame (2026-11-22)

Two fresh hidden runs of the configured US ELF and Documents ISO reached
gameplay and confirmed 312 native OpenGL world draws. The default presented
frame still shows detached building faces, a stretched floor, and a fragmented
Sly. A post-render framebuffer capture is
`/tmp/sly-native-opengl-present-audit-20261122/sly1-native-frame-63.ppm`.

The outlier trace for static request `0x005e4980` reports an identity model
matrix and world-space vertices around x=-4.6k..-3.7k, y=9.6k..10.5k. Before
screen-to-clip conversion, the projection trace counted 73 of 85 vertices
inside clip space. The actual uploaded matrix with the default conversion has
zero of 83 positive-W vertices inside; that mismatch explains why the earlier
pre-upload bounds were misleading. See
`/tmp/sly-native-opengl-outlier-audit-20261122/run.log`.

Repeating the run with `OPENRAC_SLY_WORLD_RAW_SCREEN_MATRIX=1` changes the view
scale, but the floor still stretches toward the camera and level pieces remain
detached. Its presented frame is
`/tmp/sly-native-opengl-rawscreen-audit-20261122/sly1-native-frame-63.ppm`.
This rules out either global screen-scale setting as a complete fix. The next
step is to trace the retail camera/projection fields and coordinate space for
the identity-model static draws, then validate the exact uploaded matrix
against the reference view. Keep renderer changes in native OpenGL and do not
implement the PlayStation VU renderer. Both captures ended at their planned
18-second timeout (137); no launcher remained running.

**Coverage follow-up:** an isolated native GL run of `0x005e4980` reports zero
visible triangles for all four submitted strips. It is not drawing the
fragments in the frame, so stop using it as the primary projection target. A
full coverage ranking reports 322 submissions with visible triangles. The
largest non-backdrop building surfaces are requests `0x005e5000`, `0x005e4c80`,
and `0x005e4f00`. Request `0x005e5000` uses source `0x00a14110` with 16 vertices;
14 triangles survive clipping with NDC area 0.784. Its uploaded transform and
vertex bounds are in
`/tmp/sly-native-opengl-building-matrix-20261122/run.log`; the full ranking and
zero-coverage audit are in `/tmp/sly-native-opengl-visible-ranking-20261122/run.log`
and `/tmp/sly-native-opengl-static-coverage-20261122/run.log`. Continue by
checking those visible source strips and their per-draw coordinates.

### Audit the visible buildings' native OpenGL inputs (2026-11-22)

A fresh hidden run traced source mesh `0x00a14110` through the matched C mesh
builder and native GL submission. Its source positions are selected through
`VertexRefs.pos` from the per-part `vecs` array. The sampled strip has one
frame source and uses frame 0. Visible Paris building requests `0x005e4c80`,
`0x005e4f00`, and `0x005e5000` are kind 0, with zero morph targets and zero
skin weights. Missing host-side skinning or morphing therefore does not
explain these static fragments. The native bridge applies each draw's model
matrix and the camera view-projection matrix to the captured positions.

Next compare those matrices and the owner's/part's coordinate origin with the
same placed object in the reference view. Keep the fix in the port-owned
OpenGL path. Trace: `/tmp/sly-native-gl-deformation-audit-20261122/run.log`.

### Check native UV input for a visible building (2026-11-22)

Added the opt-in `OPENRAC_TRACE_SLY_GL_UV_REQUEST` trace to the native OpenGL
submission path. For request `0x005e5000`, source mesh `0x00a14110` has 16
vertices, supplies UVs in the 0..1 range (with a small wrap past the edge),
and resolves to a 128x128 texture. Its `FrameSource` state packet contains
TEST, ALPHA, TEX0, TEX1, and CLAMP, but no PRIM register. The reported FST=0
is the adapter's default when PRIM is absent, not confirmed retail state. The
frame shows the building texture, which supports normalized ST coordinates
but is not sufficient evidence to treat FST as recovered.

Added `OPENRAC_SLY_WORLD_FST_OVERRIDE=0|1` as a native OpenGL-only comparison
for draws whose PRIM state is absent. It leaves valid captured PRIM values
alone and does not change the default. Paired hidden captures of this isolated
draw retain its textured pixels with FST=0 and make it black with FST=1. This
supports the existing host fallback for this draw; it still does not recover
the missing retail PRIM value. The captures are
`/tmp/sly-native-fst-compare-20261122/fst0/frame.png` and
`/tmp/sly-native-fst-compare-20261122/fst1/frame.png`. A paired isolated
strip-restart experiment also compared the current single strip with the
existing restart-splitting heuristic. The split image has a notch and removes
part of the polygon; without a confirmed boundary convention, do not enable it
by default. The evidence is in
`/tmp/sly-native-strip-topology-20261122/baseline/frame63.png` and
`/tmp/sly-native-strip-topology-20261122/split-capture/frame63.png`.

The captured positions still pass through the static mesh builder and native
OpenGL transform path. Continue by matching this ordered vertex sequence and
its draw transform to the same object in the reference gameplay view. Keep the
investigation and any fix in the native OpenGL adapter/shader. Do not implement
or tune the PlayStation VU renderer. The UV trace and frame are in
`/tmp/sly-native-uv-audit-20261122/run.log` and
`/tmp/sly-native-uv-audit-20261122/sly1-native-frame-02.png`.

### Recover the player silhouette in the native target (2026-11-22)

The player target's framebuffer is complete and the native OpenGL coverage
trace reports 30 meshes with visible strip triangles. The default 64x64 target
was black because its material resolves at TBP `0x2e24` to an 8x8 upload with
zero alpha in every texel. The host renderer now uses one neutral flat color
for render-target meshes that sample a fully transparent texture. This is a
port-only fallback; it does not change texture data, matched game code, or the
PlayStation VU renderer.

The target dump now contains a gray player silhouette at
`/tmp/sly-native-player-target-fallback-20261122/sly1-native-target-24c0-00.ppm`.
The full gameplay frame at
`/tmp/sly-native-player-fallback-frame-20261122/sly1-native-frame-63.ppm`
shows only a small change around the player; the player shape and surrounding
level geometry are still fragmented. The original 8x8 upload was dumped at
`/tmp/sly-native-player-texture-dump-20261122/texture_2e24_0.ppm` and
`texture_2e24_0.pgm`. `OPENRAC_TRACE_SLY_TARGET_COVERAGE=1` is an opt-in
extension of the native OpenGL triangle-coverage trace for this target pass.
The host32 target rebuilt successfully and the hidden US gameplay capture
reached `ui_state=3`; it ended at its planned 14-second timeout (137), with no
launcher left running.

### Compare transforms for the suspended building draws (2026-11-22)

Kept the investigation in the host OpenGL renderer. Two fresh hidden runs of
the configured US ELF and Documents ISO reached the save prompt, selected Yes,
and captured native draw matrices for requests `0x005e4c80` and `0x005e4f00`.
Both reuse source mesh `0x00a14070`, but submit different vertex counts (29 and
75) and distinct model transforms. Their camera view-projection matrices are
the same within small camera-update differences between runs. The logged
matrices are finite and the renderer's uploaded matrices include the expected
PS2 screen-to-OpenGL scaling.

This does not prove either object transform or the source vertex order is
correct. It gives no basis for changing the global camera, matrix convention,
or strip topology: the next comparison should match each native draw's source
vertex order and per-object transform to the same gameplay view. The traces
are in `/tmp/sly-native-matrix-check-20261122/4c80.log` and
`/tmp/sly-native-matrix-check-20261122/4f00.log`. Both bounded launcher runs
ended at their planned 10-second timeout (137); no launcher remained running.
No matched game function or PlayStation VU renderer code changed.

### Isolate the upper-center native GL draw and its depth state (2026-11-22)

Kept the investigation on the host OpenGL renderer. A fresh gameplay capture
again shows textured building faces suspended above the starry backdrop, with
Sly fragmented near the right edge. Player request `0x005e5400` projects as
many small center/right pieces; static request `0x005e4c80` occupies the
upper-center area.

The first visual reading of the isolated `0x005e4c80` captures as “black in
strip mode” was wrong. Pixel inspection shows the normal strip, expanded
triangle-list diagnostic, depth-disabled diagnostic, and depth-ALWAYS
diagnostic all render the same solid polygon (about 58,663 pixels; at most a
one-pixel placement difference between runs). Keep the default strip path.

Added opt-in `OPENRAC_TRACE_SLY_GL_DEPTH_REQUEST=<request>` to log the active
GL depth function, clear value, range, and projected mesh depth for one native
request. On `0x005e4c80`, clear depth is 0 and the meshes use GS GREATER / GEQUAL
with window depth around 0.0074–0.0148. The isolated polygon still appears
when depth comparison is disabled or forced to GL_ALWAYS, so this draw's
topology and depth convention are not the current explanation for the full
scene's bad composition. `OPENRAC_SLY_WORLD_DEPTH_ALWAYS=1` is a port-only
diagnostic; it keeps depth writes enabled while forcing GL_ALWAYS. Leave it off
by default.

The next graphics investigation should move up from this single mesh: compare
the per-request model and view-projection matrices for the connected static
draws that form the suspended buildings, then check their combined placement
against the reference gameplay view. Keep the player render-target pass as a
separate issue. Captures and trace:
`/tmp/sly-native-gl-current-20261122/after07.png`,
`/tmp/sly-native-gl-isolate-20261122/after07.png`,
`/tmp/sly-native-gl-strip-20261122/after07.png`,
`/tmp/sly-native-gl-nodepth-20261122/after07.png`,
`/tmp/sly-native-gl-depth-always-20261122/after07.png`,
`/tmp/sly-native-gl-depth-disabled-final-20261122/after07.png`, and
`/tmp/sly-native-gl-depth-trace-final-20261122/run.log`. Hidden launches ended
at their planned timeouts; no launcher remained running. The host32 target
rebuilt successfully (194/194 decomp C++ units and 85/85 port backfills). No
VU renderer or matched game function changed.

### Inspect the player's native render-target pass (2026-11-22)

The gameplay player is submitted as 30 kind-5 meshes by a class-0x61
`TextureRenderObject`, targeting a 64x64 texture at TBP `0x24c0`. The native
OpenGL target framebuffer is complete, has the expected 64x64 viewport, accepts
all 30 meshes, and reports no GL errors. However, the captured target remains
black even with solid-color geometry and depth testing disabled. This moves
the next investigation to the target transform/rasterization path; the player
data is not missing from OpenGL.

I added an opt-in trace under `OPENRAC_TRACE_SLY_RENDER_TARGETS=1` that logs
the framebuffer, viewport, completeness, accepted mesh count, and GL error
state around the target pass. An MVP transpose diagnostic changes a point
capture from zero colored pixels to 122, but its solid-color mesh capture fills
the whole target. That is not a valid fix. Keep the default matrix and host
skinning behavior unchanged until the target transform and strip boundaries
are reconciled with the matched `DrawPlacedObjectParts` path.

Evidence: `/tmp/sly-native-gl-target-state-20261122/`,
`/tmp/sly-native-gl-target-mvp1-20261122/`, and
`/tmp/sly-native-gl-target-mvp1-solid-20261122/`. The SDL host32 launcher
rebuilt successfully; bounded runs ended at their 10-second timeout (137).
No decompilation or PlayStation VU renderer code changed.

### Recheck player skin inputs in the current world (2026-11-22)

A hidden native host32 run reached gameplay world `0x870cf0` after the existing
save-prompt selection. The player-tree owner has 31 attachment records; every
record's final matrix was finite and near-orthonormal in this capture (largest
reported basis-length, basis-dot, or determinant error was below `3e-6`). An
opt-in `OPENRAC_SLY_WORLD_SKIN=1` run changed the player geometry, but the
character remained fragmented and the scene stayed distorted. Keep host
skinning diagnostic-only. The older report of corrupted final matrices came
from world `0x88d5b0`; it does not describe this gameplay capture.

Next isolate the player-tree meshes individually and compare their submitted
native vertices and bounds with the corresponding skin-off draw in the same
world. Heap-backed source addresses change between launches. Evidence and
side-by-side frames are under
`/tmp/sly-native-player-skin-current-20261122/` and
`/tmp/sly-native-player-matrix-current-20261122/`. The bounded runs ended at
their planned 12-second timeout (137). No decompilation or PlayStation VU
renderer code changed.

### Map both PS2 fields to the host frame (2026-11-22)

The native OpenGL window renders a full frame, but the retail camera's clip
scale is based on the 224-line height of one PS2 field. Normalize X by
`4096/640` as before, and normalize Y by `4096/448` so both interlaced fields
fit the host frame. The prior `4096/224` mapping expanded clip Y twice as far
and clipped upper portions of ordinary scene draws. The new default applies a
0.5 Y multiplier after the field normalization; set
`OPENRAC_SLY_WORLD_SCREEN_TO_CLIP_Y_SCALE=1` to compare the previous mapping.

A bounded hidden capture with the existing save-prompt selection confirms
that an upper building draw (`0x005e4f00`) no longer reaches the top clip plane
under the 0.5 setting. The full scene still has fragmented buildings and a
displaced character, so this fixes the host's field-to-frame scale but does
not finish the renderer. Capture:
`/tmp/sly-native-y-scale-20261122/` and
`/tmp/sly-native-gl-isolate-20261122/4f00-yhalf.png`. The change affects only
the native OpenGL projection; matched game code and the PlayStation VU
renderer are untouched.

### Rank native draws by clipped triangle coverage (2026-11-22)

Added two opt-in host OpenGL diagnostics: `OPENRAC_TRACE_SLY_GL_COVERAGE=1`
reports each selected mesh's clipped triangle count, accumulated NDC area,
and bounds; `OPENRAC_TRACE_SLY_GL_OUTLIER_VERTICES=1` adds exact uploaded
vertex attributes for outlier draws. They run only in the native OpenGL world
pass and do not change the PlayStation VU renderer or matched game functions.
`OPENRAC_TRACE_SLY_GL_COVERAGE_START=N` skips the first N submitted scene meshes
before collecting its bounded coverage report, allowing the same probe to
sample gameplay after boot-time/title draws.

A bounded hidden host32 capture with the US ELF and ISO, followed by the
existing process-local save-prompt selection, ranked 47 draw requests. The
largest raw accumulated areas came from requests `0x005e5380`, `0x005e5300`,
and `0x005e5280`. The area sum counts overlapping triangles repeatedly, so it
is a ranking aid rather than an estimate of unique screen pixels. Isolating
`0x005e5380` with flat color fills the window; skipping it removes the starry
backdrop but leaves the fragmented building geometry. It is therefore not a
confirmed corruption source. Isolating `0x005e4f00` shows a broad upper-screen
shape, consistent with the building cluster in the full frame, but does not
establish whether its transform or source geometry is wrong.

The matched full-scene capture still shows textured buildings broken into
floating pieces and Sly displaced near the upper-right. Continue by comparing
the exact native model/view-projection inputs for the building requests and
player against one fixed gameplay camera state; do not tune the backdrop or
global MVP convention from the coverage score alone. Logs and images are
local at `/tmp/sly-native-gl-coverage-gameplay-20261122/` and
`/tmp/sly-native-gl-isolate-20261122/`. The launcher build succeeded, and both
captures ended at their planned timeout (137). No game data or captures are
tracked.

### Recheck of the former class-4 slab candidate (2026-11-22)

Kept the investigation on the host OpenGL renderer. A fresh hidden run of the
configured US ELF and ISO forced world `0x88d5b0`, queued 393 native meshes,
and isolated current class-4 request `0x005e4980` to its first material pass
with flat color. In this run the selected draw is source `0x00a2b978`, has 51
vertices, and reaches uploaded OpenGL NDC bounds `x=0.020..0.964`,
`y=-0.315..-0.218`. Its image is a narrow strip along the lower screen, not the
large right-side slab described in the older 2026-11-21 section below. Thus
that earlier draw attribution is not reproduced by the current capture; do
not use request `0x005e4980` as the slab fix target without matching the same
gameplay state and source mesh first.

The trace also confirms why the native uploaded bounds matter: the pre-upload
diagnostic reports raw bounds before the default PS2-screen-to-OpenGL scaling,
while `[native sly uploaded bounds]` reports the matrix actually sent to the
shader. Capture and log:
`/tmp/sly-native-request-5e4980-normalized-20261122/`. The bounded run ended at
its planned 10-second timeout (137). No source code changed. Next identify the
draws dominating the full normalized native frame and compare their actual
uploaded matrices and geometry. Keep the work in the native OpenGL path; the
PlayStation VU renderer remains out of scope.

### Native OpenGL outlier trace and matrix-mode comparison (2026-11-22)

Added opt-in `OPENRAC_TRACE_SLY_GL_OUTLIERS=1` to the host renderer. It logs
each non-render-target draw once when its actual uploaded matrix projects any
positive-W vertex beyond twice the OpenGL clip volume, including request,
source mesh, bounds, and uploaded matrix. It avoids the old 256-entry list cap
without dumping every ordinary mesh. A fresh whole-scene capture found
candidate outliers in requests `0x005e4700`, `0x005e4800`, `0x005e4880`,
`0x005e5680`, `0x005e5700`, and `0x005e5780`. The largest bounds include
source `0x00a29c40` / `0x00a2a168` on `0x005e4800` (NDC x up to 193 and y down
to -54), and source `0x00a2a488` on `0x005e4880` (x up to 612, y up to 101).
The complete run log and post-render frames are under
`/tmp/sly-native-gl-outliers-20261122/`.

These are candidates, not proof of visible corruption: some projected points
may belong to triangles that are degenerate or clipped away. The default
matrix mode 0 remains the most coherent of the four tested modes. Modes 1 and
2 make large wedge-shaped projections, and mode 3 makes radial fans; none
fixes the steady-frame pre-upload aggregate, which remains approximately
`x=-57..82`, `y=-19..5`; the outlier trace reports coordinates after the
actual OpenGL scaling. Keep mode 0 and inspect the ordered native input
vertices and triangle coverage for the current `0x005e4800` / `0x005e4880`
candidates before changing matrix or topology behavior. The four hidden runs
and frames are under `/tmp/sly-native-mvp-mode-{0,1,2,3}-20261122/`. The trace
is port-only and does not touch the decompilation or PlayStation VU renderer.

### Normalize the native OpenGL camera projection (2026-11-22)

The retail camera projection is scaled for the PS2's 640x224 GS field: its
horizontal scale includes `640/4096` and its vertical scale includes
`224/4096`. The host OpenGL path multiplies the corresponding clip outputs by
`4096/640` and `4096/224`; the later full-frame adjustment above halves the Y
component for the host's two-field output. This is enabled by default for world meshes;
`OPENRAC_SLY_WORLD_RAW_SCREEN_MATRIX=1` keeps the earlier unscaled path for
comparison. The existing `OPENRAC_SLY_WORLD_SCREEN_TO_CLIP` option still
forces normalization when needed for a diagnostic run.

A fresh bounded hidden capture using the default path shows a central
character-shaped mesh and textured level geometry. The level is still
severely distorted, washed cyan, and not playable. This capture combines the
decomp camera's field scaling with the current native texture records. Build
and capture:
`/tmp/sly-native-screen-default-build-20261122.log` and
`/tmp/sly-native-screen-default-20261122/frame07.png`. The run used the
configured US ELF and ISO and ended at its planned 10-second timeout (137).
The correction is in the host OpenGL renderer only; no game C, functional
backfill, or PlayStation VU renderer changed. Next isolate the remaining
stretched world meshes under this normalized view.

### Native OpenGL draw-input audit (2026-11-22)

Kept the graphics target on the host OpenGL renderer. A hidden forced-level
trace followed kind-0 mesh `0x00a2a488` from its retail `BuildStripMeshPacket`
inputs into the native GL submissions. Its three `FrameSource` entries each
contain an 8-qword GIF A+D packet with six GS register writes (TEST, ALPHA,
TEXFLUSH, TEX0, TEX1, and CLAMP); none contains PRIM. The three entries are
material/state passes over the same 85-reference position stream, not three
independent vertex lists. This confirms the native adapter's material-pass
association and rules out recovering primitive topology from these packets.

The main scene still has stretched ordinary level meshes after isolating the
camera-following backdrop. The native bridge currently submits each captured
reference sequence as one `GL_TRIANGLE_STRIP`, and the captured FrameSource
packets do not prove that topology. Next use the corresponding retail output
packet's PRIM and vertex stream only as diagnostic evidence, then implement
the proven topology in the host OpenGL path. Do not add or expand the PS2 VU
renderer. The hidden trace used the configured US ELF and ISO and ended at its
12-second timeout (137); no repository or decompilation source was changed.
Evidence: `/tmp/sly-native-frame-source-audit-20261122/run.log`.

### Isolated native mesh bounds (2026-11-22)

Kept the investigation on the host OpenGL renderer. The filtered post-render
capture of source mesh `0x00a29c18` shows a narrow band near the lower edge;
source `0x00a29c40` contributes a distant structure at the right edge, while
`0x00a2a488` is the sky batch. For request `0x005e4700`, the first
`0x00a29c18` material pass has 85 vertices, all projected and inside the clip
volume (`x=-0.048..0.172`, `y=-0.054..-0.008`, `z=-0.980..-0.970`). That
rules out this mesh being clipped away, but does not validate its topology or
explain the broad missing/stretched scene. Captures are under
`/tmp/sly-native-source-9c18-20261122/`; bounds are in
`/tmp/sly-native-source-bounds-9c18-20261122/run-fixed.log`.

Fixed `OPENRAC_TRACE_SLY_PER_MESH_BOUNDS`: it previously marked itself done
after the empty render-target pass, before world meshes were drawn. The
corrected bounded hidden run ended at its planned timeout (137). A temporary
expanded mesh-list trace crashed and was reverted; only its source addresses
were used to select the isolated batches. No VU renderer or decompilation code
was changed. Next capture a draw whose isolated output actually contains the
central terrain/landmark, then compare its host-transformed bounds and mesh
references before changing renderer math.

The selected OpenGL bounds trace now also prints the exact draw's MVP, model,
and view-projection arrays. In the US forced-level capture, kind-0 source
`0x00a29c18` on request `0x005e4700` uses an identity model matrix and all 85
vertices are inside clip bounds; this is a narrow lower-screen batch, not the
large right-side slab. Source `0x00a2a168` on request `0x005e4800` reaches NDC
x `9.29` with only 18/85 vertices inside. Applying the existing
screen-to-clip scale to request `0x005e4800` produces a fully black isolated
capture. In hindsight, that request-only view hid the rest of the level and
only showed that the selected draws were off-screen after normalization; it
did not test the full-scene transform. The full-scene result is recorded
above. Matrix trace:
`/tmp/sly-native-source-bounds-9c18-20261122/matrix.log`; source vertex trace:
`/tmp/sly-native-source-bounds-9c18-20261122/a168-verts.log`; rejected
request-only capture:
`/tmp/sly-native-request-5e4800-clip-20261122/frame07.png`. Continue by
comparing the offending `0x005e4800` mesh's ordered positions against a
matching gameplay view, now using the normalized native camera matrix.

### Native OpenGL visibility check (2026-11-21)

The host32 frame boundary now publishes immutable packet and world-mesh
snapshots after the guest calls `SubmitRenderFrame`. In a forced-level hidden
capture, guest frame 4 repeatedly presented one 393-mesh snapshot; the earlier
30/393 trace was the render-target pass followed by the main-scene pass, not
the presenter dropping half of a frame.

The native OpenGL renderer was skipping each mesh whose texture lookup returned
the placeholder. This capture had 39 scene materials, only 3 uploaded, and 36
missing, so most of the world never reached rasterization and the output was
black. The port now renders unresolved-texture meshes as stable per-instance
flat-color geometry and keeps their missing-texture accounting. The hidden
capture shows a sky/ground horizon and distant surfaces; a small central
object is too tiny to identify. The scene is still distorted and untextured.
This visibility fallback does not mean game textures or the level renderer
are correct.

The fallback is in `port/runtime/sdl_renderer.cpp`; it does not change matched
decompilation functions or functional backfills. Set
`OPENRAC_SKIP_MISSING_TEXTURE_MESH=1` to restore the previous skip behavior, or
`OPENRAC_SHOW_PLACEHOLDER_MESH=1` to display the checker texture. Build log:
`/tmp/sly-native-gl-final-build-20261121.log`; capture:
`/tmp/sly-native-gl-final-20261121/`. The target built successfully and the
bounded hidden launch ended at its planned timeout (exit 137); no process was
left running. Next trace why most native mesh TEX0/CLUT lookups do not resolve
against the frame's GS uploads, then replace the color fallback with actual
game textures. Keep graphics work on host OpenGL; do not implement the PS2 VU
renderer.

### Current direction after comparing the supplied reference (2026-11-21)

**Renderer decision:** focus on the native host OpenGL renderer. The PlayStation
VU/GIF path is useful only as a source of retail draw data and optional tracing;
do not spend the next graphics task trying to implement or emulate the VU
renderer. Keep fixes in the port-owned host renderer/runtime, separate from
decompiled game C and functional backfills.

**Live image-record bridge (2026-11-21):** a hidden host32 run using the
`wave55-sdl32-world32-20261121` build (native Sly OpenGL renderer ON, VU NDC
renderer OFF) reached opening world `0x870cf0` and presented 312-315 native
meshes per frame. Texture-pool misses now query the exact live image record by
TBP and PSM and the palette record by CBP, copy those guest-owned bytes into
the existing GS texture upload/conversion path, and cache the resulting
OpenGL texture. This is port-only; no decomp function or PS2 VU renderer was
changed. The capture loaded 18 exact image records; all 71 distinct logged
scene materials resolved without the placeholder. The output is a stable gray
sky/ground with purple stretched surfaces, still not recognizable or playable.
A dumped 64x128 PSMT4 source texture decodes as a purple-toned atlas, so its
palette/color interpretation still needs comparison against retail. Do not
match textures by dimensions alone. Capture and trace:
`/tmp/sly-native-asset-bridge-final-20261121/` and
`/tmp/sly-native-texture-audit-20261121/`.

**Capture correction:** `OPENRAC_DUMP_NATIVE_WORLD_FRAME` saves before the
normal main-scene OpenGL pass, so its black images are not a renderer result.
Use `OPENRAC_DUMP_NATIVE_FRAMES` with
`OPENRAC_DUMP_NATIVE_FRAME_DIR=<directory>` to inspect the post-render
framebuffer. The corrected capture above used that path and showed actual,
though badly distorted, native OpenGL output.

**Next native-renderer work:** verify PSMT4/PSMT8 palette layout and color
conversion against the captured retail reference, then isolate the broad
stretched geometry by draw request and compare its submitted vertices and
per-request transforms. Do not guess global camera matrices without a matching
isolated-draw capture. Keep the default client and test captures visible to
the user when doing foreground checks; hidden runs are for controlled
diagnostics only.

**Initial native texture source audit (2026-11-21; superseded by the bridge above):** the 2D/native upload pool contains
115 upload ranges in the current world trace, ending at GS block `0x2087`, while
some native scene materials request higher blocks such as `0x26a0`. The live
decomp tables are a possible native asset source: `ImageRecord` holds the source
image bytes and its computed GS TEX0 word, and `PaletteRecord` holds the palette
bytes and TEX0 bits. An opt-in host32 trace now checks those tables at native GL
texture misses (`OPENRAC_TRACE_SLY_IMAGE_RECORDS=1`, optionally filter with
`OPENRAC_TRACE_TEXTURE_MISS_TBP=0x26a0`). It also reports records matching the
missing texture's dimensions and pixel format. Hidden startup reached no-card
page 7 and the next world-load state (page 255, UI state 8); the image table grew
from 61 records to 390 and the palette table from 63 to 905. At that point, the
table had many 128x128 PSMT4 records, but none had assigned TBP `0x26a0`; the
current capture also did not reach the native world mesh-submit hook, so it did
not prove a source-record match for that material. Do not assign a candidate
texture by size alone. At that point the follow-up was to correlate missing
material keys with live records before adding a native OpenGL upload adapter;
the port-only adapter is now in place and verified by the capture above. Trace
logs: `/tmp/sly-native-image-records-20261121/`.

**Fresh native capture (2026-11-21):** rebuilt `port_native_sdl_host32`
successfully (194 matched units, 85 port-only backfills; 98 indirect/fallback
entries, direct-call frontier 790/791). A hidden US level probe reached world
`0x88d5b0`; the steady OpenGL scene queued 282 unique meshes, used 71 uploaded
textures, and projected 11,504 vertices, 11,419 inside clip bounds. Its saved
image remains gray sky/ground with disconnected purple surfaces. A second
hidden run drove the no-card menu and reached opening world `0x870cf0`,
`ui_state=3`; movie playback was disabled, so it did not reach the title or
normal gameplay. Captures:
`/tmp/sly-native-current-20261121/` and
`/tmp/sly-native-gameplay-current-20261121/`.

**Material packet boundary:** a live capture of kind-5 mesh
`0x00a2d9a8` shows one frame source with TEST, ALPHA, TEX0, TEX1, and CLAMP
register writes; there is no PRIM write in that packet. Keep native primitive
selection tied to the model-strip draw input rather than inventing it from
material state. Continue isolating real OpenGL draws and their input vertices,
matrices, and textures. The existing full-scene clip bounds show that most
vertices are in view; they do not establish that the resulting shapes are
correct. Packet trace: `/tmp/sly-native-prim-audit-20261121/run.log`.

**Camera-following backdrop isolation (2026-11-21):** an unscaled native GL
bounds trace attributes the large gray/blue surfaces in the Paris image to
three draw requests (`0x005e5380`, `0x005e5300`, `0x005e5280`) owned by the same
class `0x54` camera-positioned object. A port-only opt-in filter,
`OPENRAC_DEBUG_SLY_WORLD_SKIP_REQUEST`, accepts comma-separated request
addresses. Skipping `0x005e5380` removes the largest gray area; skipping all
three removes the broad backdrop, but still leaves disconnected white/purple
geometry on black. Therefore these draws contribute to the malformed image,
but are not the sole cause. Next isolate ordinary class-4 level requests and
compare their captured vertices, GL strip runs, and material state. This filter
is diagnostic only and does not alter game data, decomp functions, or the
default renderer. Captures and traces:
`/tmp/sly-native-skip-camera-request-20261121/`,
`/tmp/sly-native-skip-class54-20261121/`,
`/tmp/sly-native-individual-bounds-20261121/run.log`.

**Backdrop outlier matrix audit (2026-11-21):** the largest NDC outlier is
request `0x005e5380`, source mesh `0x00a0fd90`: 106 vertices, local bounds
`(-48063,-49970,-50000)..(48063,49970,50000)`, and projected bounds reaching
about `(-148,-6)..(2.25,90)`. Its owning class is the same camera-positioned
class `0x54` object; the model origin follows camera X/Y and remains at Z
`-3350`. This is consistent with an intentional distant background mesh, not
an ordinary level mesh accidentally receiving a huge model scale. Keep it
isolated when auditing scene bounds; do not “fix” it by applying the ordinary
world clip or scale to every request. Skipping it removes the broad gray area,
but the remaining native scene still has disconnected geometry. Evidence:
`/tmp/sly-native-gl-outlier-audit-20261121/run.log` and
`/tmp/sly-native-backdrop-matrix-20261121/run.log`.

**Class-4 native mesh isolation (2026-11-21):** request `0x005e4980` is a
class-4 `PlacedObject`, not collision-only geometry; the decomp documents its
draw override as queuing visible model parts. Its main mesh (`0x00a0eb48`, 85
vertices) has an identity request matrix and positions already in world space
(`-4618..-3721`, `9645..10540`, `-215..1441`). It projects to NDC
`x=0.18..1.81`, `y=-1.03..0.10`; isolating the request produces the right-side
slab/streak. Solid-color first-pass rendering retains the same silhouette, and
an earlier strip-versus-expanded-triangle capture was pixel-identical for this
source. This rules out texture color and GL strip assembly as the cause of this
draw's shape. Do not change strip handling or suppress class 4 on this basis;
the remaining question is whether this large nearby level surface is expected
at the current camera pose or whether its submitted geometry is incomplete.
Capture and trace: `/tmp/sly-native-request-5e4980-isolated-20261121/`,
`/tmp/sly-native-request-5e4980-solid-20261121/run.log`, and
`/tmp/sly-valid-strip-list-20261117/`.

**Per-request clip-scale experiment (2026-11-21):** the renderer accepts
`OPENRAC_SLY_WORLD_SCREEN_TO_CLIP_REQUEST=<address>` to apply the existing
screen conversion to one native draw request while leaving other meshes
unscaled. With host skinning and morphing enabled, applying it to player
request `0x005e5400` makes the character visible in the full Paris capture,
while the level retains its unscaled placement. The character lands too high
and right, and the surrounding scene remains distorted. This confirms the
player and static level need separate transform handling; the pixel scaling
alone is insufficient. Keep this option diagnostic, then compare camera target
and focus inputs to retail before implementing a player-specific native
transform. Capture: `/tmp/sly-native-player-only-clip-skin-20261121/`.

**Live deformation inputs (2026-11-21):** a host-side trace at the Paris model
submission boundary found kind-0 meshes with two morph targets and other
kind-0 meshes with two to four vertex skin weights. The native bridge currently
copies base positions and skin weights. Its optional OpenGL deformation path
now applies captured morph position deltas using the placed object's current
channel values, before optional skeletal transforms. The capture checks target
indices against the target vertex count. A Paris capture confirms two channels
at `0.951409` each, and the bridge submits the morphed mesh. The full-scene
image is visually unchanged and remains stretched, so morph loss is not the
cause of the broad terrain distortion. Keep this host-only path opt-in; continue
with the larger static geometry and camera-space errors. No matched game source
or VU renderer changed. Trace and frames:
`/tmp/sly-native-morph-checked-20261121/` and
`/tmp/sly-native-morph-baseline-20261121/`.

**Correction to the strip-boundary experiment (2026-11-21):** the prior
interpretation of `VertexRefs.flags` bit 7 as a triangle-strip start was
incorrect. The matched `BuildStripMeshPacket` and `BuildLitStripMeshPacket`
write one of two fog-bias values to the vertex W component based on that bit.
`FrameSource` records provide frame-strided VU data transfers; they do not
define GL primitive ranges. The host renderer no longer splits on bit 7 and
no longer carries those flags into its GL mesh queue. Its repeated-index split
remains an opt-in hypothesis, not a confirmed retail boundary rule.

A fresh hidden Paris capture after removing the false splits shows more
continuous building faces and fewer large black gaps than the earlier flagged
capture. It remains severely distorted and does not establish final primitive
grouping or playability. The host32 build succeeded; the 15-second hidden run
used the Documents US ISO and cached US ELF and ended at its expected timeout.
See `/tmp/sly-native-opengl-strip-compare-20261121.png` and
`/tmp/sly-native-opengl-no-fog-splits-20261121.log`. Continue on native OpenGL
draw grouping, transforms and materials; do not implement the PlayStation VU
renderer.

**Player/camera comparison (2026-11-21):** a fresh native camera trace shows
the camera transition into Paris and then settle near `(-3913, 9097, 104)` by
host frame 80. For request `0x005e5400`, the current model-times-view-projection
mode projects mesh draws across NDC x `0.28..0.95`, y `-0.49..0.57` with host
skinning on. Disabling host skinning gives nearly the same bounds
(`0.20..0.94`, `-0.49..0.56`); skinning is not the source of the player offset.
The transposed matrix mode instead sends vertices as far as 42 NDC units
offscreen, so keep the current matrix convention. The follow-up below checks
the camera target, player origin, and exact GL upload before changing clip
conversion. Logs and captures:
`/tmp/sly-native-camera-current-20261121.log`,
`/tmp/sly-native-player-mvp0-20261121/`,
`/tmp/sly-native-player-mvp1-20261121/`, and
`/tmp/sly-native-player-raw-skin-20261121/`.

**Host OpenGL camera and player projection (2026-11-21):** the follow-up used
`wave55-sdl32-world32-20261121` with
`OPENRAC_NATIVE_SLY_WORLD_RENDERER=ON` and
`OPENRAC_NATIVE_VU_NDC_RENDERER=OFF`. Do not use the default
`wave55-sdl32` cache for host-renderer conclusions: it has the Sly overlay off
and the VU NDC diagnostic on. The opt-in
`OPENRAC_TRACE_SLY_CAMERA_TARGET=1` trace confirms `g_player` (class 7, id 5)
is the current camera target; draw owner id 91 shares its world position.
Near host frame 80, the camera is at `(-3914, 9097, 104)` and the player is
near `(-4351, 9426, 168)`. With `OPENRAC_SLY_WORLD_SCREEN_TO_CLIP=1` and host
skinning enabled, the exact uploaded first mesh of request `0x005e5400` lands
at NDC x `0.496..0.592`, y `-0.443..-0.374`. Without clip scaling it is only
x `0.070..0.093`, y `-0.025..-0.020`. Clip scaling makes the character
recognizable near the right edge, but the surrounding buildings remain
severely stretched. The camera tracks the player; do not alter camera
placement from that frame alone. Compare the target/focus projection and
static world model origins against a matching gameplay reference, then isolate
the host geometry transform responsible for the oversized surfaces. Evidence:
`/tmp/sly-native-opengl-matrix-audit-20261121/run.log`,
`/tmp/sly-native-opengl-clipscreen-matrix-20261121/run.log`, and
`/tmp/sly-native-opengl-clipscreen-20261121/frame02.png`.

**Host strip comparison (2026-11-21):** a bounded offscreen capture forced
catalog key `0x0100` (logged as entry 3) and isolated request `0x005e4700`.
With solid colors and depth disabled, point mode shows the request's captured
vertices across the lower image; normal native GL strip mode connects those
vertices into a broad surface. This narrows the observed coverage to the
request's projected geometry, but it does not establish that this one surface
is incorrect. Keep the topology unchanged until the other contributors and
the matched reference view are compared. Images:
`/tmp/sly-native-points-stealthy-approach-20261121/after.png` and
`/tmp/sly-native-strip-solid-stealthy-approach-20261121/after.png`. Source
mesh addresses are heap-backed and may change between launches; match the
forced level and capture phase before comparing addresses.

**Native skeletal draw experiment (2026-11-21):** the matched part builder
provides per-vertex weights, mesh bone indices, and a PartSkin palette of final
matrices. An opt-in `OPENRAC_SLY_WORLD_SKIN` path now applies those inputs on
the host before OpenGL submission. The corrected clip mapping now shows an
identifiable character shape in a source-isolated frame, but the host skinning
path still needs comparison against raw vertices and animation checks. Keep
the option disabled by default. Capture:
`/tmp/sly-native-player-clipscale-fixed-20261121/`.

The native overlay is still a diagnostic prototype, not a graphics milestone.
Its forced-Paris captures used the wrong path for the supplied startup video.
The tested save prompt is page 7 in Splash world `0x6abdd0`; selecting Yes
continues into gameplay world `0x870cf0`, just like selecting No. It does not
lead to the title. A new opt-in `OPENRAC_TEST_SELECT_SAVE_YES=1` waits until
page 7 is active and holds Up+Cross, avoiding host-frame timing guesses. That
capture confirms prompt dismissal only. The latest native OpenGL capture has
purple/white texture color after material-state support, but Paris surfaces
remain severely distorted. Do not describe it as correct game graphics.

An approved hidden run with the configured US ELF and ISO verified this route.
The capture is `/tmp/sly-native-title-yes-20261121/contact.png`; its log is
`/tmp/sly-native-title-yes-20261121/run.log`. Next trace which Splash-owned
scene/object is supposed to produce the opening title sequence, then add its
Sly-specific host rendering. A follow-up trace found the sampled Splash list
entry is a class-81, id-513 root with no children or model parts and the
retail hidden flag set; its matched `ApplyPlacedObjectTransform` returns before
model draw dispatch. That explains why this object produces no Splash mesh
submission and does not indicate that OpenGL dropped an active model. After
the process-local Yes input reaches Paris, the bridge receives 282 steady
meshes and 71 textures. The initial image was distorted gray terrain. A host
frame trace projects 11,504 vertices, with 11,419 inside clip bounds. Splitting
triangle strips at repeated restart vertices exposes more surfaces but does
not produce a recognizable scene. A follow-up host material pass carries GS
ALPHA and TEST state; it adds visible texture color, while a depth-disabled
comparison remains nearly unchanged. Keep the title route and Paris
host-renderer work distinct; do not tune or implement the VU renderer to solve
the host GL geometry problem.

**Static source ownership trace (2026-11-21):** the cyan source mesh
`0x00a2a488` is submitted by draw requests owned by classes 4 and 31. Both
class descriptors inherit `Collider`, but `DrawCollider` dispatches to
`DrawPlacedObject`; class ancestry alone is not enough to discard their meshes
as invisible collision data. Class 4 is `PlacedObject`, whose draw override
queues static level geometry. The source mesh is kind 0 and its matching
draw records report lit, unskinned, zero bones; its skin record also has zero
weights. Skin deformation is therefore not the source of this mesh's
distortion. Its class-4 request matrix is identity in the captured draw, while
the host applies the camera view-projection matrix.

The opt-in `OPENRAC_TRACE_MODEL_MESH_SOURCE=0x00a2a488` connects a captured
source mesh to its owner, draw request, mesh kind, bone count, and lit/skinned
flags. It is implemented only in `port/sly1/native_host32/main.cpp`; no
matched decompilation source or VU renderer was changed. A fresh bounded host32
capture reproduced the two owner classes and their unskinned state:
`/tmp/sly-native-a2a488-owner-clean-20261121.log`. Continue the native OpenGL
investigation with geometry and camera-space inputs for this static mesh, and
keep skinning work focused on draws that actually report skinning.

**Native OpenGL paired-frame correction (2026-11-21):** the first image in a
world-frame pair is taken before the host `render_world_meshes` pass; it was
black and cannot establish whether that pass drew. The after-pass capture
shows source `0x00a2a488` as a narrow cyan sliver displaced to the right.
With `OPENRAC_DEBUG_SLY_WORLD_SOLID_COLORS=1`, the same sliver becomes purple
and retains its bounds. This isolates the observed shape from texture/material
color and confirms that the selected native GL draws reach rasterization. The
request-filtered clip trace has six unique request/material instances, three
with projectable geometry, and extreme NDC maxima (x=95.6, y=5.5). Investigate
the captured vertex layout and the model/view-projection composition on this
static unskinned draw before adjusting material behavior. Run logs are
`/tmp/sly-native-static-request-20261121/run.log` and
`/tmp/sly-native-mesh-solid-20261121/run.log`; captures are alongside them.

**Native pass attribution and uploaded matrix (2026-11-21):** for terrain
source `0x00a29c40`, request `0x005e4800`, I compared a normal selected draw
against a no-match request filter. The control still enters the native GL
pass and clears depth, but skips every selected draw; the paired output differs
on 6,547 pixels, confirming that the broad slab comes from this GL request.
The selected pass has 75 request/material draws, with 42 positive-W draws and
771 vertices inside clip bounds. The existing restart-split experiment is
pixel-identical within one pixel for this capture, so restart topology is not
the cause here. The small `0x00a2a488` mesh's input positions match the source
builder's `vecs[VertexRefs.pos]` copy; no input scaling fix is supported by
that evidence. I added the unset-by-default
`OPENRAC_TRACE_SLY_GL_MESH_BOUNDS` trace, which measures each selected mesh
after the exact matrix mode chosen for shader upload. Use this trace to narrow
the remaining oversized surfaces to their responsible draw instances. Build
and capture logs: `/tmp/sly-native-uploaded-bounds-20261121/run.log`,
`/tmp/sly-native-full-uploaded-bounds-20261121/run.log`, and
`/tmp/sly-native-terrain-split-20261121/run.log`.

**Camera-to-OpenGL clip experiment (2026-11-21):** the first
`OPENRAC_SLY_WORLD_SCREEN_TO_CLIP` implementation scaled contiguous row-major
matrix entries. Since the host shader interprets that matrix as its transpose,
those were not the clip-X and clip-Y outputs. Its horizon-band capture was
therefore a bad matrix experiment, not evidence against the conversion. The
option now scales entries 0/4/8/12 for clip X by `4096/640` and 1/5/9/13 for
clip Y by `4096/224`, leaving depth and W untouched. Keep it disabled by
default until corrected isolated-player and full-scene captures validate the
PS2 viewport center and interlace behavior. The isolated player now projects
to `x=-0.24..0.15`, `y=-0.19..0.45` and is visibly recognizable; the full
scene fills the viewport but still has badly distorted, strongly cyan
surfaces. The restart-split diagnostic changes 174,176 pixels (25.2%) and
exposes more lower-scene surfaces, but the image remains wrong and the
restart convention is unconfirmed. Captures:
`/tmp/sly-native-player-clipscale-fixed-20261121/` and
`/tmp/sly-native-full-clipscale-fixed-20261121/`; split comparison:
`/tmp/sly-native-full-clipscale-split-20261121/`.

**2026-11-21 host topology check:** the port now retains each source
`VertexRefs.pos` index and can use those indices for its opt-in strip-restart
split. A 106-vertex mesh (`0x00a0fd90`) repeats references at candidate run
starts; its source packet carries TEST, ALPHA, DIMX, TEX0, TEX1, and CLAMP,
not a GS PRIM selector. The indexed split produced the same distorted scene
as the earlier coordinate-based split, so coordinate equality is not the main
source of the bad geometry. The split remains diagnostic and opt-in. Continue
on the host OpenGL path by checking per-draw transforms and lighting. Evidence:
`/tmp/sly-native-prim-trace-20261121.log`,
`/tmp/sly-native-vertex-order-20261121.log`, and
`/tmp/sly-native-gl-refsplit-20261121/`.

**2026-11-21 transform/light audit:** the decomp places the part model at
request `+0x10` and the camera's combined view/projection at `Camera+0x100`.
`BuildViewProjectionMatrix` constructs projection times view; the host uses
the row-vector model times view/projection product and passes it to GLSL so
the column-major interpretation supplies the corresponding transpose. The
sampled player matrices are finite, so a basic matrix-order error is not
supported. A port-only hook after the game's light selection reports mode 3,
zero selected lights for sampled lit environment parts, and mode 4/count zero
for the player. The default host mesh path still does not reproduce the game's
lit-vertex results or skin deformation. Continue implementing those on the
host OpenGL side; do not implement the VU renderer. Traces:
`/tmp/sly-native-transform-audit-20261121.log` and
`/tmp/sly-native-light-trace-20261121.log`.

Evidence: `/tmp/sly-splash-native-mesh-check-20261121/run.log` and
`/tmp/sly-native-gl-current-20261121/contact.png` with
`/tmp/sly-native-gl-current-20261121/run.log`.

**2026-11-21 native material pass:** the host OpenGL submission now preserves
GS `ALPHA_1/2` alongside the already captured `TEST_1/2`. It uses the shared
blend translator, texture alpha scale, alpha-test comparisons, and alpha-fail
framebuffer/depth masks. This stays entirely in the port's host renderer; no
PlayStation VU renderer work was added. The hidden capture changed from mostly
gray to visibly textured purple/white, while the geometry remained badly
distorted. A depth-disabled comparison looked nearly identical, ruling out
depth as the main issue. This is a material-state improvement only, not a
playable graphics result. Capture and trace:
`/tmp/sly-native-gl-alpha-20261121/contact.png` and
`/tmp/sly-native-gl-alpha-20261121/run.log`. Next investigate draw topology,
per-draw camera/vertex transforms, and offscreen texture targets on the native
OpenGL path.

The user's 62.8-second PCSX2 video is the PAL startup sequence: legal cards,
Sucker Punch logo, Paris rooftop intro, then the animated title screen with
Start/Select prompts. It does not show player-controlled gameplay. The native
build uses the US ELF and ISO, so compare scene order and composition while
allowing localized text and branding to differ. The immediate visual target is
therefore the missing startup/title scene, not the gameplay player mesh.
Reference stills are saved in `/tmp/sly-reference-frames/`.

OpenRAC's transferable precedent is its game-specific host renderer: derive
scene, model, camera, and material inputs from that game's code and assets, then
draw them with the host GPU. Do not transplant Ratchet scene logic or research
into Sly. Keep the already working GIF DirectRenderer for 2D/menu packets and
trace the retail startup path that should produce the reference sequence.

The native launcher currently reaches the memory-card flow and, with the
approved offscreen menu driver, advances into a loaded gameplay world. This
proves the guest runs; it does not reproduce the reference. The next concrete
step is to identify the legal/logo/rooftop/title transition and the data path
for its first missing scene, then build a Sly-owned host render path in `port/`
for anything not represented by the existing 2D packets.

A fresh default-renderer trace with process-local Up at frame 120 and Cross at
frame 180 invoked the opening PSS resource (`0x344`) and decoded all 409 frames
through the opt-in FFmpeg bridge. After the clip returned, VU1 again tried to
XGKICK from qword 469, although the GIFtag is at qword 468; strict packet
validation rejected it. This route differs from the Cross-only shortcut that
loads Paris. It confirms movie decode and guest continuation, not native PSS
presentation through the game's IPU/GS path, rooftop/title graphics, or
playable 3D. The FFmpeg bridge presents movie frames outside that path. The
hidden framebuffer capture from this run was partial and is not a reliable
visible-window check.

### Fresh-start state trace (2026-11-21)

The Splash CountdownNotifier reaches mode 2 through its authored start script,
not a saved completion flag or `CompleteCountdownNotifier`. On the configured
US ELF/ISO it starts with object id `0x54c`, flag index 1, save indices level 0
/ entry 2, and `TestFlagTableBit` false. Event 0 runs on that notifier and
writes integer 2 through property descriptor type `0x1049`, flags `0x42`,
setter slot `+0xcc` (`SetCountdownNotifierState`). Its graph is id `0x25f`
(four states, seven edges, unarmed, no script scope). The notifier receives a
`0x14` callback before its host link is set, then further state notifications
after linking it. This is not yet proven to control the missing legal/logo/
rooftop/title visuals; do not force its state or arm the graph. The next visual
step is to trace the active Splash scene/animation and its render submissions.
The focused diagnostic is available with
`OPENRAC_NATIVE_NOTIFIER_TRACE=ON` and launcher `--trace`. Logs:
`/tmp/sly-splash-notifier-transition-traced-20261121.log`,
`/tmp/sly-splash-flag-origin-20261121.log`,
`/tmp/sly-splash-completion-callback-20261121.log`, and
`/tmp/sly-splash-start-property-20261121.log`.

The supplied recording was rechecked at 1-fps intervals. It begins with the
Sony legal card, then shows the owl/moon, Sucker Punch Productions sign, a
roughly 30-second Paris rooftop sequence with Sly, and the “Sly Raccoon” title
with Start/Select prompts from about the 50-second mark. The contact sheet is
`/tmp/sly-reference-inspect-20261121/reference-1fps.png`. This makes the
startup scene itself the next comparison target; the gameplay-world test
route intentionally steps past the title and cannot validate this milestone.

The current decomp gives a useful boundary for the investigation. Its startup
initializer list runs `RunResetGameSession`; the key passed by that reset
matches keyed entry ID 2, `Splash`. Entry ID 3 is `Paris France`, matching the
world reached after the test menu sequence. `RunMainLoop` processes
`g_moviePlayer.queued` only when a movie has been queued. The 16 named movie
entries are bonus/level clips and credits, not the opening rooftop sequence.
That sequence is therefore likely supplied by the Splash startup/world path,
not the generic MPEG movie player (inference from the decomp and recording).
Confirm the world/state that owns it before changing movie playback. The
current default card backfills report an empty formatted card unless
`OPENRAC_NO_MEMCARD` is set. A no-input trace remains in Splash world
`0x6abdd0`, UI state 5, page 7: the “Create a Sly Cooper Save File?” choice
(card state/target 3, memory gate 2). This is distinct from the older page-3
no-card warning. One process-local Cross at frame 120 selects the visible
“No” choice and loads Paris world `0x870cf0` (UI state 3, 2,426 sectors,
`movie=0`); it bypasses the title. The optional FFmpeg movie bridge has
separate evidence for decoding the opening resource, but the default native
movie path does not show it. Logs and captures are `/tmp/sly-menu-drive-default-20261121.log`,
`/tmp/sly-menu-gameplay-default-20261121.log`, and
`/tmp/sly-menu-gameplay-default-20261121/contact.png` (57 consecutive frames).
The fresh no-input card-state trace and image are in
`/tmp/sly-save-choice-trace-20261121/run.log` and
`/tmp/sly-default-card-state-20261121/frame05.png`.

The normal DirectRenderer diagnostic decodes host draw batches with 6, 12, 36
or 48 vertices. Those vertices are triangles after host conversion, but this
does not prove the source GS primitive was a 3D triangle: GS sprites are also
expanded to host triangles. I corrected `gs_stream.cpp` to apply
PRMODECONT.AC when choosing PRIM or PRMODE, matching the live DirectRenderer.
A hidden run through the approved menu route then found 743 summarized GIF
calls: 568 VIF DIRECT and 175 VU XGKICK. VIF DIRECT produced 12,424 sprite XYZ
writes; VU output produced 182 point writes and 5 sprite writes. Neither path
produced any triangle-list or triangle-strip writes in this trace. This run
did not save a frame, so the black output is established by the separate
default-renderer captures above, not by this census run. The trace narrows the
next investigation to scene/mesh packet generation before host rendering, but
does not prove that every path to a scene triangle is absent. The old claim
that all VU kicks used point mode was wrong, and host-triangle counts alone
were misleading. Trace: `/tmp/sly-effective-prim-menu-capture-20261121.log`.

A fresh default hidden run confirms Splash world `0x6abdd0` remains at UI state
5, page 7 (create-save prompt), with `movie=0`. One process-local Cross at host
frame 120 dismisses the prompt and loads world `0x870cf0`; the guest reports
2,426 sectors read and UI state 3. The **default renderer OFF** captures after
this transition are black. The distorted gray geometry was from a separate
run with the opt-in `OPENRAC_NATIVE_SLY_WORLD_RENDERER=ON`; it is not default
client output. Neither run reaches the reference title. This narrows the
immediate behavior but does not establish why the retail startup sequence is
skipped. Default evidence is in `/tmp/sly-default-after-card-20261121.log` and
`/tmp/sly-default-after-card-20261121/contact.png`; opt-in evidence is in
`/tmp/sly-startup-after-card-20261121.log` and its `contact.png`.

A newer opt-in VU NDC run disabled the reconstructed model queue and captured
1,360 VU position writes, but the isolated points are sparse and the
post-continue output is a gray/black block. The run also reaches the 16 MiB GIF
queue limit. This does not establish valid mesh grouping or usable graphics;
the renderer remains incomplete. A speculative kind-5 `GL_TRIANGLES` branch
was removed because the active model's vertex counts and image do not support
that topology. Kind is retained only in the port-side capture trace. Evidence:
`/tmp/sly-vu-ndc-fresh-20261121/run.log`, `vu.png`, and `frame63.png`.

### Opt-in scene-mesh state trace (not the current visual milestone)

A follow-up source dump filtered to mesh `0x00a0fd90` found one 8-qword
packed A+D packet: it writes GS state (`TEST1`, `DIMX`, `ALPHA1`, `FOGCOL`,
`TEX0_1`, `TEX1_1`, and `CLAMP1`). This is material state, not vertex or index
data, so it does not explain the missing player/world topology. The renderer
resolves its texture as a non-placeholder 1024x128 upload, but an isolated
normal-material capture of this source produced three uniform-gray 960x720
frames. That result is limited to the opt-in gameplay renderer and does not
change the startup/title target above. Trace and captures:
`/tmp/sly-frame-source-data-20261121.log` and
`/tmp/sly-single-mesh-material-20261121/`.

### Gameplay player experiment (not the current visual milestone)

A prior trace reached world `0x870cf0`; child `0x5b` queues 38 meshes and 47
strips. The gameplay player child is owner `0x016d2fa0` / request `0x005e5400`;
its first lit kind-0 mesh uses source `0x00a115a0`. A solid-color player-only
capture remains a fleck. On 960x720 captures, matrix mode 0 gives about 22x9
pixels when the experimental host bone transform is enabled, and about 37x12
pixels with it disabled. Matrix mode 1 produces screen-filling clipped
polygons. The camera is active, about 502 units from the part origin, zoom
`1.1`, with request/part fades `1`. These results do not establish correct
strip topology or transform; no renderer default was changed.

A source audit found that the experiment misused the data: `StripHeader::count`
selects per-vertex morph-key weights for `g_skinWeightProgram`, while the
`PartMesh` bone palette is a separate structure. The port-only host transform
that applied morph values to bone matrices was removed. The capture still
retains morph weights and key indices for diagnostics; no matched function in
`sly1-decomp` changed. Do not revive that transform without deriving the
actual morph and bone paths separately.

Build and capture evidence from 2026-11-21 used the configured Documents US
ISO (`local US retail ISO`), cached `SCUS_971.98`, and a hidden native window. The 8-second runs ended by their deliberate timeout (exit 137); no process was left running. Images: `/tmp/sly-player-mvp0-20261121/sly1-native-frame-20.png`, `/tmp/sly-player-mvp1-20261121/sly1-native-frame-20.png`, and `/tmp/sly-player-raw-mvp0-20261121/sly1-native-frame-20.png`. Logs are in the matching `/tmp/sly-player-*-20261121.log` files.

### Player hierarchy and draw-route trace (2026-11-21)

The opt-in `OPENRAC_TRACE_PLAYER` now records the player on the first active
gameplay frame rather than waiting until frame 340. On the configured Documents
US ISO and cached US ELF, the approved offscreen menu driver reached world
`0x870cf0`; `g_player` is class 7 and its own `drawPartCount`, `drawParts`, and
`partStates` are zero. A bounded walk of its children found 12 model-bearing
descendants with one or two parts each, through depth six. The rig and the two
foot/link objects have no model parts, while the data is present elsewhere in
the player tree. This rules out the earlier broad assumption that the player
tree has no model data.

The existing class-4 `QueueModelPartDraws` trace, filtered to player-tree
owners, produced no entries. That was a blind spot: the descendants use the
separate `QueuePlacedObjectModelParts` callback in `placed_object.cpp`, not the
class-4 `QueueModelPartDraws` path. The follow-up trace instrumented the former
in the staged host source and showed the player tree entering it repeatedly.
Class-2 child id `0x5b` at `0x016d2fa0` has two parts and reaches
`DrawModelPart`; one part describes 38 meshes and the other 47 strips. Multiple
other player descendants also reach `DrawModelPart`. The first object itself
still has zero parts, but model data and draw requests are present beneath it.

The same capture shows VIF1 submission 102 immediately after those player
draw requests. A narrowly filtered follow-up at submission 102, VIF offset
`0x1790`, confirms PC `0x68` executes `XGKICK VI6` with VI6=469. The GIF parser
is idle (`active=0`, `remaining=0`) at that point, so the invalid tag is not a
continuation in the host parser. Qword 468 holds the GIFtag and qword 469
starts its payload. PC `0x6e` later executes `XGKICK VI7` with VI7=35; that
packet is accepted but contributes no triangle geometry. The
[PS2 VU User's Manual](https://docs.alexrp.com/mips/ee_vu.pdf) specifies that
GIF treats the supplied VI value as the leading GIFtag address. Since the
loaded VU words match retail, do not decrement the address or relax validation.
Next identify why the retail program first kicks from its payload and where
the leading tag at qword 468 is meant to be consumed. Evidence:
`/tmp/sly-player-render-route-20261121/run.log` and
`/tmp/sly-player-xgkick-state-20261121/run.log`. Both runs were offscreen
against the configured Documents US ISO, ended at deliberate timeouts (137),
and left no launcher running. No matched decomp source changed. The earlier
hierarchy and class-4-only captures are retained for historical context.

### VU accumulator flag semantics (2026-11-21)

Comparing the native translator with OpenRAC's standalone VU interpreter found
that native accumulator operations changed ACC without updating MAC/status
flags. The loaded Sly lit-batch programs use accumulator instructions such as
MADDAbc, MULAx, and MULA, followed by lower instructions that can branch on
those flags. Native translation also omitted the accumulator Q/I forms ADDA,
MADDA, SUBA, and MSUBA. The port runtime now updates flags for the implemented
ACC operations and handles those Q/I variants. This leaves matched Sly game
functions untouched and makes the native VU subset closer to the reference
interpreter.

The host32 target rebuilt successfully (194 Sly units, 85 port backfills). A
trace-heavy run saturated the 16 MiB GIF queue, so it is excluded from visual
comparison. A separate low-overhead offscreen run used the Documents US ISO
and a process-local Cross at native frame 120; all 64 captured post-transition
frames were pure black. This is a confirmed VU semantic fix, not a complete
graphics fix. Next continue the lit program audit and determine where the
first complete triangle packet should be emitted. Evidence:
`/tmp/sly-acc-flags-fix-capture-20261121.log`,
`/tmp/sly-acc-flags-fix-frames-20261121/`, and OpenRAC's
`tools/interpreter/src/ps2/vu.cpp` `upper_special_body` implementation.

A second low-overhead run enabled only the accepted-packet census. It observed
627 packets: 144 from VU XGKICK and 483 from VIF DIRECT. All 144 VU kicks
selected `PRIM=0` (point mode). The direct traffic was mostly sprites, plus
`PRIM=0x200` state writes. No triangle-list or triangle-strip mode appeared.
This shows the corrected flag handling did not yet produce the missing mesh
packet. Keep the next step at the VU microprogram/packet handoff and identify
why the lit batch lacks a triangle draw. The run used the Documents US ISO and
one process-local Cross press at frame 250, ended at its timeout, and left no
launcher process. Log:
`/tmp/sly-acc-flags-packet-census-20261121.log`.

The VU disassembly of lit entry `0x356` also shows flag-dependent code at PC
913: `FSAND vi11, 0x002` reads the status bits after accumulator math. The native
`update_float_flags` path was replacing bits 4-11 rather than preserving them
while merging current and sticky arithmetic flags. It now follows OpenRAC's
`status_latest & 0xFF0` update. The host32 build passed again (194 Sly units,
85 port backfills). A subsequent low-overhead census saw 618 packets (137 VU
kicks and 481 direct); VU kicks remained point-mode only, with no triangle
draw. A separate frame capture again verified all 64 post-transition images
were pure black. This narrows the native output issue but does not fix it.
Evidence: `/tmp/sly-acc-status-census-20261121.log`,
`/tmp/sly-acc-status-frame-capture-20261121.log`, and
`/tmp/sly-acc-status-frames-20261121/`.

### Reusing OpenRAC's PSS movie path (2026-11-21)

I checked current OpenRAC source (`911f007`). Its separate `port/media` module
contains a PSS demuxer, SPU ADPCM decoder, MPEG-2 video decoder, and RGBA frame
conversion. Its native movie host reads a sector range from the configured
disc image, paces decoded frames by audio, and presents them through the host
frontend; it does not require GS or VU emulation. This is a potential reuse
path once Sly's startup movie request and matching PSS sector range are known.

The matched Sly `KeyIdOfMovie` calculation gives movie key 0 as sector
`0x4fff`, length `0x05530004` bytes. The decomp's title table calls key 0
`The Secret Police File`; it is not identified as the publisher/rooftop intro
in the supplied video. A read-only 64-byte peek at that address in the
configured US ISO starts with MPEG-2 PSS pack/system headers and includes the
video (`0xE0`) and private audio (`0xBD`) stream codes. This confirms that key
0 is PSS, not that it is the requested intro or that OpenRAC's decoder accepts
Sly. More importantly, the existing startup trace says Splash queues no movie
and never calls `PlayMovie`; adding a decoder bridge alone will not repair the
current startup path. First identify the retail startup request and sector
range corresponding to the reference video. Then check that exact Sly stream
against OpenRAC's media module, which is documented as verified for RAC1, not
Sly. Any host movie connection remains a separate port-only backfill. The
missing live title/world graphics remain a distinct issue.

### Interpreting the decomp's 100% code figure (2026-11-21)

The current US progress report has 4,807 of 4,807 functions and 1,112,400 of
1,112,400 code bytes matched. That is EE game code. The VU1 microprograms are
tracked separately as `data/vutext`: all 21,840 bytes match, but the unit has
zero functions because those bytes have not been semantically disassembled.
The matched C names `g_litBatchProgram` (`0x288`),
`g_litBatchSecondProgram` (`0x1210`), `g_litBatchThirdProgram` (`0x1ab0`),
and `g_litBatchFinishProgram` (`0x10`) from their call sites. They are VU
micro-memory addresses, not decompiled C routines.

This clarifies the graphics blocker: the matched EE builder supplies the VIF
stream and invokes the VU programs, but correctness of their native execution
is not established by the code-match percentage. VIF MSCAL uses instruction
PCs, so byte addresses `0x288`, `0x1210`, `0x1ab0`, and `0x10` run at PCs
`0x51`, `0x242`, `0x356`, and `0x2`. New hidden native runs dumped the loaded
instruction ranges at those entries: 13, 40, 125, and 27 instructions. The
filtered XGKICK trace still reports point/line output without any triangle
PRIM. Next compare the native interpreter's instruction effects and VU memory
writes with these loaded words, then follow the resulting GIF tags and GS
register writes. The runs used the Documents US ISO and one process-local
Cross at frame 120; each ended at its deliberate timeout, and no launcher
remains. Logs: `/tmp/sly-lit-vu-program-pc51-20261121.log`,
`/tmp/sly-lit-vu-program-pc242-20261121.log`,
`/tmp/sly-lit-vu-program-pc356-20261121.log`, and
`/tmp/sly-lit-vu-program-pc2-20261121.log`. Fixes belong in the native
VU/runtime layer or a separately identified port backfill; the matched game
functions and strict GS parser stay unchanged until a concrete discrepancy is
found.

### Provenance-complete VU XYZ census (2026-11-21)

The earlier conclusion that the matched lit-batch XGKICK at `0x59cb0` was
state-only was too strong: its traced VU stores changed only the GIF tag, but
the packet body already contained XYZ records. I changed the opt-in
`OPENRAC_TRACE_GS_XYZ=1` path to attach submission, VIF command offset, and VU
entry to every VU XGKICK, rather than only to kicks selected by an existing
filter. This is port-only diagnostics; it does not change packet handling.

A fresh bounded offscreen run used the Documents US ISO and one process-local
Cross at native frame 250. Its 139 VU XYZ summaries identify five active
producers. The GS parser saw no triangle-list or triangle-strip PRIM (3 or 4):

| VIF offset / VU entry | Calls | XYZ2 / XYZF2 writes | Drawing-enabled point / line writes |
| --- | ---: | ---: | ---: |
| `0x4fcf0` / `0x2` | 2 | 90 / 0 | 2 / 2 |
| `0x59cb0` / `0x2` | 7 | 290 / 7 | 5 / 12 |
| `0x59d80` / `0x2` | 1 | 41 / 2 | 0 / 2 |
| `0x71220` / `0x6da` | 124 | 1,595 / 3 | 123 / 126 |
| `0x712f0` / `0x6da` | 5 | 49 / 0 | 5 / 5 |

The raw XYZ totals include writes to disabled-draw register variants (`0x84`
and `0x85`); the last column counts only writes that the native parser treats
as point or line vertices. Across those packets it counted 135 point writes
and 147 line writes, with no triangle vertices. In particular, the matched
`BuildLitStripMeshPacket` finish entry at `0x59cb0` does reach the GS parser,
but its emitted drawing primitives are points and lines. This shifts the
current blocker upstream of SDL drawing: determine why the VU/GIF stream
selects point/line PRIM values or lacks complete triangle batches. Do not
change the GS parser or enable the distorted source-mesh overlay as a fix.

Evidence: `/tmp/sly-gs-point-origin-20261121.log` and
`/tmp/sly-gs-point-summary-20261121.log`. The launches ended at their bounded
timeout (137); no launcher remains. The captured PCSX2 reference video shows
the intro and title/menu, not gameplay geometry, so it cannot provide the
triangle-level comparison needed for the next step.

The raw kick at `0x59cb0` sharpens that boundary. Its GIFtag is
`0x100040000000804f` with `NLOOP=79`, `EOP=1`, `PRE=1`, `PRIM=0`, `FLG=0`
(PACKED), and `NREG=1`; the register descriptor is `A+D` (`0xE`). The body
contains float-shaped VU position records, while the tag tells the GS to
interpret each qword as a value plus a GS register address. A separate
submission trace shows entry `0x356` writing qword 36 as a four-float vector
after the input UNPACK, and entry `0x2` only updates the GIFtag loop count
before the kick. The address bytes and tag do not describe a triangle vertex
stream. This points to a packet construction/hand-off gap, not a rasterizer
drop. Do not infer that the retail renderer intentionally draws this mesh as
points or lines; establish whether another packet stage is absent from the
native path or the VU output needs a distinct port-only conversion.

Evidence for the packet body: `/tmp/sly-lit-raw-kicks-20261121.log`,
`/tmp/sly-lit-submission-stores-20261121.log`, and
`/tmp/sly-lit-vif-vu-writes-20261121.log`. The store and raw-kick captures
were separate launches, so use them to establish the format and stage, not to
claim byte-for-byte identity of one body's vertex values. The combined store
trace is bounded and capped at 40,000 VU writes.

### Native stack DMA addresses and post-Continue census (2026-11-21)

The port-only GIF DMA bridge received a chain root on the host32 Linux thread
stack (for example `0xdb6a3a2c`), but `guest_address()` folded it into an EE
RAM alias. That made the parser read unrelated bytes and reject 14 chains in a
bounded pre-fix run. The direct host32 address path now preserves mapped
addresses in `0xB0000000..0xEFFFFFFF`; `guest_span()` still checks those host
pages with `mincore()`. Guest RAM aliases, scratchpad, and port-heap addresses
keep their existing handling. This is a port runtime correction, not a
replacement for retail DMA behavior.

The rebuilt default host32 target ran with the Documents US ISO and one
process-local Cross at native frame 120. The game left the unformatted-card
page and reached active frames in world `0x870cf0`; the renderer reported zero
rejected GIF DMA chains. A post-input census captured 91 accepted PATH3 chains
with XYZ writes. Their PRIM values were points, lines, or sprites; none wrote
triangle-list or triangle-strip vertices. Ten post-input gameplay-frame dumps
remain pure black (one color). The stack fix removes false DMA rejections but
does not fix live-world graphics.

Evidence: `/tmp/sly-stack-dma-check-20261121.log`,
`/tmp/sly-accepted-gif-after-stack-fix-20261121.log`, and
`/tmp/sly-stack-dma-frames-20261121/sly1-native-frame-09.ppm`. Each launcher
run used SDL's offscreen driver and ended at its deliberate timeout (137).
The accepted-packet trace is capped at 4,096 summaries. Continue from the
VU1/XGKICK-to-GS boundary; do not change GIF validation or infer world
triangles from the recovered PATH3 traffic.

### PCSX2 reference supplied by the user (2026-11-21)

The 62.8-second clip is useful for startup and title-screen comparison. It
shows the Sony Computer Entertainment Europe card, the Sucker Punch card, a
moonlit Paris rooftop intro, then the animated title/menu with Sly and the
Start/Select prompts. It does not show a playable level. The native port has a
port-only `PlayMovie` no-op, but the current startup trace has not tied that
call to each scene in the clip. Treat the opening sequence as missing from
native output without assuming every rooftop shot is movie footage or live
rendering. The title/menu is a useful visual checkpoint, and a separate
gameplay clip is needed for an in-level comparison.

A fresh forced-level trace rechecked the qword-469 warning at VU entry `0x5f`.
UNPACK at stream offset 5916 writes the valid GIFtag to qword 468 and the first
A+D value/register pair to qword 469. VI6 is incremented from 468 to 469 before
the XGKICK at PC `0x68`, which therefore starts inside the packet body and is
correctly rejected. The later kick at PC `0x6e`, qword 35, passes validation.
The earlier retry from qword 468 produced no visible frame. This is not the
missing world geometry; leave GIF validation and the VU pointers unchanged and
follow the actual vertex-producing stage. Logs:
`/tmp/sly-vu-rejected-kick-pcs-20261121.log` and
`/tmp/sly-vu-kick-state-20261121.log`. The bounded offscreen launch used the
Documents US ISO and cached `SCUS_971.98` ELF, sent no input, and ended at its
deliberate timeout.

I rebuilt the default host32 target and ran it hidden with the configured
Documents US ISO. The low-overhead run reached the unformatted-card page
(`page=7`, `ui_state=5`); its opt-in menu driver then left that page and the
game continued to report frames in world `0x870cf0`. This confirms the
previous default-path startup checkpoint. A separate fresh build with
`OPENRAC_NATIVE_SLY_WORLD_RENDERER=ON` stopped before even reaching the card
page (`game_frames=0`, `ui_state=0`), so it is not a usable comparison build
and its captures are discarded. Keep the experimental source-mesh renderer
off while diagnosing retail VIF/VU1/GIF output. A frame-dump run also caused
invalid oversized GIF-chain warnings after menu input; do not treat that
instrumented run as evidence of an ordinary-run regression.

The current blocker remains recognizable live-rendered title/world geometry.
The reference video clarifies that the missing opening cards alone are the
known movie backfill, while the title/menu and any later live scene still need
the native graphics path to work. The source-mesh overlay cannot stand in for
that path because its topology and transforms remain approximate.

### Post-reference graphics check (2026-11-21)

I ran the native host32 launcher hidden against
`local Sly 1 disc directory/Sly Cooper and the Thievius Raccoonus
(USA).iso`, with one process-local Cross at native frame 120. It moved from
the unformatted-card page (`world=0x6abdd0`, `ui_state=5`) into active gameplay
(`world=0x870cf0`, `ui_state=3`) and read the selected level data. This
confirms that the configured Documents image is the one used for the recent
visual check.

The 4,096-line accepted-kick trace filled its cap during startup/resource
processing and is not a complete gameplay census. Within that cap, VU1 XGKICK
packets include no `XYZ2` or `XYZF2` writes. Do not present this capped sample
as proof about every later world draw. The separate frame captures after the
same Cross press are still solid black. The next useful step is to make the
accepted-kick tracer filterable by source and VU submission (or move its
counter so gameplay packets are retained), then compare packet summaries and
published vertex counts at the active-world frame against a captured
PCSX2 gameplay frame. The supplied clip only reaches the title/menu and does
not provide that in-level comparison.

Evidence: `/tmp/sly-ref-video-check-20261121.log` (hidden launcher run; ended
at its deliberate timeout) and the existing post-stack-fix captures in
`/tmp/sly-stack-dma-frames-20261121/`. No repository game data or frame dumps
were added.

### Focused post-Continue VU packet boundary (2026-11-21)

I rebuilt the host32 launcher after adding the opt-in VIF trace selector
`OPENRAC_TRACE_VU1_XGKICK_DATA_SUBMISSION=<id>`. It narrows the existing
`OPENRAC_TRACE_VU1_XGKICK_DATA` qword trace to one VIF submission. The selector
was verified on submission 142; it reports source UNPACK values without
changing guest memory or packet handling.

A separate trace of submission 142 at VIF offset `0x4fcf0` (VU entry `0x2`)
captured its accepted 1,408-byte XGKICK. The tag is PACKED A+D, `NLOOP=87`,
with one A+D register. Across its 87 qwords, the observed A+D address bytes
include PRIM (`0x00`) but no XYZ2 (`0x05`) or XYZF2 (`0x04`); there are 44 PRIM
writes. The VU store trace for this call shows only qword 35's tag changing
from 15 to 87 loops at PC `0x0e`; it does not write the payload range. This
particular packet is not the missing world triangle batch, even though some
PRIM values select triangle-strip mode.

The adjacent entry `0x6da` call at VIF offset `0x71220` emits a separate
`NLOOP=17`, five-register A+D packet and one XYZ2 write with value
`0x0000000100000003` (x=3, y=1); that tag's PRE PRIM selects point mode. It is
an isolated point draw, not terrain. The captured gameplay frames remain
black. These two targeted calls therefore do not justify a GIF parser change
or a claim that the complete VU path has been audited.

### Matched lit-batch finish boundary (2026-11-21)

A separate offscreen run injected one process-local Cross at native frame 250
and selected the matched lit batch entries `0x51`, `0x242`, `0x356`, and `0x2`.
This is the `BuildLitStripMeshPacket` path, distinct from the unlit `0x34a` /
`0x5f` sequence above. At VIF submission 272, entry `0x2` at stream offset
`0x59cb0` changes only GIF qword 35: the A+D tag loop count grows from 63 to
79 at PC `0x0e`. That store trace did not inspect packet contents consumed by
the resulting XGKICK. The later provenance-complete census above shows this
offset does carry XYZ records, in point/line modes. This earlier store trace
alone cannot classify the packet as state-only or establish its full output.
The live scene remains black, and no parser change is supported. This
paragraph's original claim that the point writes did not match the finish
offset was based on a provenance filter that hid nonmatching packets. The
provenance-complete census at the top of this handoff supersedes that claim:
it identifies point/line writes at the matched offsets, but still finds no
triangle primitives.

Evidence: `/tmp/sly-lit-matched-miscal-sequence-20261121.log`,
`/tmp/sly-lit-finish-offset-precise-20261121.log`, and
`/tmp/sly-lit-one-finish-kick-20261121.log`. Each run used the Documents US
ISO, offscreen SDL, and a process-local Cross at native frame 250; each ended
at its deliberate 12–14 second timeout. The exact finish trace used stable
MSCAL offset `0x59cb0`; VIF submission numbers varied between launches.

Keep the submission-142 trace above separate from the matched lit-batch path
and its `0x59cb0` finish call. For the active lit path, inspect why the
matched packets select point/line primitives and determine where the first
complete triangle batch should be produced. Preserve strict GIF checks.
Submission-142 logs:
`/tmp/sly-vu-entry2-world-batch-20261121.log`,
`/tmp/sly-vu-current-offset-20261121.log`,
`/tmp/sly-vu-entry2-store-focus-20261121.log`, and
`/tmp/sly-vif-input-filter-check-20261121.log`. Runs used the Documents US
ISO, offscreen SDL, and the authorized process-local Cross input; each ended
at its deliberate timeout. The trace hook is disabled unless explicitly set.

### Reference clip timeline and strip-source boundary (2026-11-21)

I rechecked the full 62.8-second PCSX2 reference at three-second intervals.
Approximate checkpoints are: the Sony Computer Entertainment Europe card at
9 seconds; the moonlit Sucker Punch production card at 15–18 seconds; Paris
rooftop establishing shots around 21–24 seconds; Sly moving across the roofs
from about 27 seconds; and the animated title/menu from about 48 seconds.
The first sampled frame is the emulator's desktop/game-list view, and several
early frames are black while the game starts; those are not the native
rendering target. Rooftop movement belongs to the intro cinematic, not
player-controlled gameplay. This clip provides visual checkpoints for boot,
intro, and title only; a gameplay capture is still needed for a level
comparison.

The matched decomp contains the full `PlayMovie` implementation, but the
native build overrides it with
`port/game/sly1-us/native/func_0018F198.cpp`, which returns immediately until a
host movie decoder exists. This may explain missing reference footage, but
the trace has not identified the intro's movie key or established that each
observed scene is played through this function. Keep that attribution open.
The decomp checkout was fetched on 2026-11-21 and remains at `8f7a85a3`; there
is no newer startup or movie source to import.

A rebuilt host32 capture on 2026-11-21 rendered the save-file prompt, then the
test driver's Cross/Up/Cross sequence moved from page 7 to `ui_state=3` with
world `0x870cf0`; subsequent frame dumps are black. This confirms a live-world
rendering blocker separate from the intentionally skipped movie. A trace with
all per-draw diagnostics enabled saturated the queue at 16 MiB and produced
invalid decoded GS state, so those values are tracing artifacts and must not
be used to infer retail state. The lower-overhead capture and prompt frames are
in `/tmp/sly-reference-compare-20261121/`; the saturated trace is
`/tmp/sly-target-trace-20261121/run.log`.

The opt-in Direct draw-state trace now includes render target, texture source,
frame-source/snapshot flags, depth-write, framebuffer mask, and its
display-write decision. It is useful for bounded diagnosis, but avoid enabling
all per-draw output during long startup runs because it slows presentation
enough to overflow the packet queue.

The decomp source also clarifies a renderer assumption: `StripMesh::strips`
contains `FrameSource` records. `BuildStripMeshPacket` and
`BuildLitStripMeshPacket` loop over those records and pass each to
`QueueMeshStrip`, which copies the frame-selected source block to its VU
destination. These records describe VU input/data transfers; they are not
triangle boundaries. Do not derive GL primitive breaks from
`mesh->nstrips`/`FrameSource` count. `VertexRefs` remains the ordered vertex
input, and its flag bit 7 is fog behavior, so the rendered topology must be
established from the VU program's output or other direct draw evidence before
changing the port-only renderer.

Source: the sibling `../sly1-decomp` checkout, in
`include/strip_mesh.h`, `src/main/placed_object_model.cpp`
(`BuildStripMeshPacket`, `BuildLitStripMeshPacket`), and
`src/main/texture_upload.cpp` (`QueueMeshStrip`). The clip and extracted
frames remain outside the repo.

### Repeated VIF DIRECT packet is not rooftop geometry (2026-11-20)

I added an opt-in `OPENRAC_TRACE_VIF_DIRECT_OFFSET=<stream-offset>` diagnostic
to dump one matching VIF DIRECT packet (up to 64 qwords) and identify the DMA
segment containing it. A hidden forced-level run at `OPENRAC_BOOT_LEVEL=0x0100`
captured the repeated packet at stream offset 87068: submission 5, 36 QWC. Its
GIF tag selects PRIM `0x316` (sprite primitive 6) and contains twelve XYZF2
writes, six sprite pairs. The decoded endpoint coordinates lie along y=0
(mostly x=0 to 1024, with two pairs x=8 to 1032), so this packet is not a
complete rooftop triangle draw. It is not evidence for changing mesh topology.

The packet begins 12 bytes into DMA segment 4 (`data=0x01bc9270`, `tag=0x004c6170`,
37 QWC). This identifies its source buffer, but not yet the EE function that
prepared it or the sprite's role. Keep tracing that producer only if needed to
explain stray sprite output. This packet alone does not identify why world
geometry is absent; trace the EE-side mesh submission and VU output
independently.

Evidence: `/tmp/sly-vif-direct-coordinates-20261120/source-run.log`. The host32
SDL target rebuilt with 194/194 decomp units and 85/85 port backfills. The
hidden run used `locally extracted US boot ELF` and
`local US retail ISO`,
with no input.

### Player bone trace recheck (2026-11-20, 23:24 CET)

I enabled the existing opt-in trace at the exact `skin->bones[k].m` VIF
UNPACK in `DrawModelPart`. It logged 16 writes from skin `0x0187683c`, the
same allocation used by the player's 30 kind-5 meshes. The unique sampled
indices were 1, 2, 3, 4, 5, 7, 8, 9, and 29; all matrices were finite and had
ordinary rotation bases, with maximum absolute values between about 10 and 40.
For example, index 3's VIF matrix exactly matches the earlier attachment-final
matrix for index 3, and index 5 is likewise a normal rotation rather than the
previously reported rank-1 matrix of magnitude 1.4e8.

This same-skin, source-level trace supersedes the later-morning reports below
of a rank-1 bone palette and corruption at the VIF source. Those reports were
not reproduced on the current build and must not motivate a pose fix. They do
not explain why the player is absent from the native frame; the retail VU1/GIF
path remains the graphics blocker. The `0x516` stop is the known 4,096-cycle
safety limit; a separate entry-specific 65,536-cycle trace passes it and emits
XYZ writes. Do not raise the global limit or treat its `0xffffffff` sentinel
as a retail instruction. The next step is a faithful port-only native renderer
for one confirmed draw kind, grounded in its matched packet builder and VU
output semantics. Do not alter matched decomp source or GIF validation based
on this bone trace.

Evidence: `/tmp/sly-bone-unpack-20261120.log` (16 bounded matrix writes),
`/tmp/sly-player-bones-20261120.log` (same skin, owner, and attachment-final
matrices), and `/tmp/sly-vu-stop-context-20261120e.log` (VU stop at `0x516`).
The hidden native run used the configured Documents US ISO and cached ELF,
sent no input, and ended at its deliberate eight-second timeout (137).

### Runtime VU helper coverage (2026-11-21)

The earlier microcode dump ended at each program's E-bit and missed
subroutines reached through `JALR`. I added the opt-in
`OPENRAC_TRACE_VU1_PC_WORDS=0x4a9,0x5ef` trace, which dumps up to 64 loaded
instruction pairs the first time each selected PC executes. A bounded hidden
host32 run with the Documents US ISO confirmed both are live: PC `0x4a9` ran
under entry `0x5f`, and PC `0x5ef` ran under entry `0x2`. This proves the
helpers are part of actual scene processing; it does not yet prove either
contains the black-frame cause. Decode their captured words and compare every
executed opcode and side effect against the native translator before changing
the renderer. Keep this diagnostic opt-in and any behavior fix in the port
runtime, separate from matched decomp functions.

Evidence: `/tmp/sly-vu-helper-pcs-20261121.log`. The captured PCSX2 video is
62.76 seconds and ends at the title/menu; it remains a startup reference and
does not supply an in-level frame for geometry comparison.

### Post-startup accepted-packet capture (2026-11-21)

I added the optional `OPENRAC_TRACE_ACCEPTED_KICK_XYZ_SKIP=N` setting to move
the 4,096-packet summary window beyond startup. In one hidden run, the window
covered accepted packet indices 4096-8191 after the test driver reached
`ui_state=3`. Most VU1 XGKICK appends in that window had no XYZ writes; the
small number with XYZ came from one- or two-coordinate packets at VIF offset
`0x71220`, entry `0x6da`. VIF DIRECT and GIF DMA output in the retained window
was mostly sprite-sized.

A raw packet dump of active submission 140 at offset `0x71220` showed one
XYZ2 and one XYZF2 A+D register write in a 17-loop GIF tag with PRE point mode.
The lit packet at offset `0x59cb0` was cross-checked in the same run by the
summary and raw bytes: its 79 A+D loops contain GS state writes and no XYZ2 or
XYZF2. One earlier independent trace counted one XYZ2 for that offset, but it
did not reproduce in two later active submissions; do not treat that single
count as a world draw.

The existing `OPENRAC_TRACE_SLY_VU_POSITIONS` output is a broad scratch-store
trace, not a final clip-space trace. At VU PC `0x6d7`, qwords 38-83 carried
world-scale values and `w=0x4b008ff0`. The separate
`OPENRAC_CAPTURE_VU_NDC` path filters for `w==1`; keep that distinction when
using the source-mesh diagnostic.

The scene still reaches world state without a recognizable world mesh. The
next task is to follow the VIF submission expected to carry the live world
vertices through its VU output and compare the exact output bytes; there is
not yet evidence for a GS primitive or topology backfill. Evidence:
`/tmp/sly-poststartup-kick-context-20261121.log`,
`/tmp/sly-world-scratch-position-check-20261121.log`,
`/tmp/sly-lit-strip-kick-dump-20261121.log`,
`/tmp/sly-active-packet-census-crosscheck-20261121.log`, and
`/tmp/sly-active-world-71220-crosscheck-20261121.log`. Raw kicks are in
`/tmp/sly1-vu1-kick-*.bin` and must stay out of the repository.

### Lit-strip normal diagnostic (2026-11-20, 23:14 CET)

The matched builder hook now passes `nrms` into the port capture helper. With
`OPENRAC_DEBUG_SLY_WORLD_NORMAL_COLORS=1`, kind-0 vertices encode their normal
components as RGB and bypass texture sampling. This is a port-only diagnostic;
the default mesh colors and normal GS renderer are unchanged. The callback
uses each `VertexRefs.nrm` index and the captured normal array, matching the
lookup used in `BuildLitStripMeshPacket`.

The isolated source `0x00a2a488` shows a broad sky-like plane in normal colors.
With all meshes enabled, more narrow colored geometry appears at the horizon,
but the frame remains unlike the PCSX2 rooftop/title reference. The test
confirms that kind-0 normals reach the host overlay. It does not reproduce the
lighting calculations in `g_litBatchProgram`, nor does it explain the missing
rooftops. Next, trace the kind-0 lit VU inputs and reproduce their lighting in
port-only code; keep the unforced startup/title capture as the visual gate.

Evidence: `/tmp/sly-lit-normal-colors-20261120/run.log`,
`sly1-native-frame-07.png`, `/tmp/sly-all-normal-colors-20261120/run.log`,
and `sly1-native-frame-07.png`. Both hidden runs used the configured US ISO
and cached ELF, ended at their deliberate six-second timeout (137), and sent
no input. The host32 build succeeded; the decomp checkout was unchanged.

### PCSX2 startup reference comparison (2026-11-20, 23:07 CET)

The user-provided 62.8-second PCSX2 clip shows the publisher/developer cards,
the opening Sucker Punch/Paris rooftop cinematic, then the title menu. The
last part has Sly on the roof with a night sky, moon, lit windows, and layered
city buildings. It does not include a playable level, so it is a reference for
startup, the intro, and the title scene rather than gameplay.

An unforced hidden native run lasted 55 seconds and captured the later frames.
It remained on a grayscale radial scene with a flat yellow foreground; no
title logo, menu, moon, skyline, or recognizable rooftop scene appeared. The
native startup therefore has not reached the reference's title screen. The
separate forced-level overlay captures are not scene-for-scene comparisons.
Evidence: `/tmp/sly-reference-late-native-20261120/run.log` and
`contact.png`.

The decomp source identifies an actionable difference in the host mesh
overlay: kind 0 uses `BuildLitStripMeshPacket`, which sends positions, normals,
colors, and UVs through the lit VU path. Kinds 5/6/7/8/10 use the unlit
`BuildStripMeshPacket` path. The current host overlay captures position,
tint, and UV but does not carry normals or reproduce the lit VU path. Trace
and implement that behavior in port-only code, then compare the native
startup/title image against the reference. Do not change matched decomp
source. The reference video and extracted frames remain outside the repository.

### Stale VBO in direct mesh draw paths (2026-11-20, 23:00 CET)

The previous section's CPU/GL projection discrepancy was caused by the
diagnostic point path calling `glDrawArrays` before uploading the current mesh
to the VBO. The direct player-triangle path had the same omission. Both now
upload `mesh.vertices` before drawing. The triangle and point diagnostics
remain opt-in; matched decompilation source is unchanged.

After rebuilding, the isolated player triangle capture contains a small white
shape near screen center (117 nonblack pixels at 640x448). Its 30 submissions
and 1,495 vertices lie inside the view. The bounds and visible output now
agree; the previous 6x6-point capture was stale VBO data and should not guide
matrix or scale work. Evidence: `/tmp/sly-player-vbo2-20261120/run.log` and
`sly1-native-frame-07.png`.

A second hidden capture enabled all queued meshes in solid-color mode. It
shows a broad, flat horizon/terrain image, while projected bounds include
large outliers (for example X to 624 NDC and Y to 48). This confirms that
geometry is reaching the opt-in GL renderer but exposes a real scene-wide
projection/topology problem. Next, isolate which mesh submissions create the
oversized bounds and determine their matrix mode and primitive grouping before
changing scale or topology. The normal GS path is still separate and does not
yet show a confirmed playable scene. Evidence: `/tmp/sly-world-all-solid-20261120/run.log`
and `sly1-native-frame-07.png`.

The corrected six-second hidden captures used the configured Documents US ISO
and cached US ELF, with no input. They intentionally ended with timeout status
137. The host32 SDL target rebuilt successfully; `sly1-decomp` was unchanged.

### Player batch and downstream GS trace (2026-11-20, 22:31 CET)

Hidden, bounded traces used the configured Documents US ISO and cached US ELF,
forced level entry `0x3`, and sent no input. The widest VIF capture follows 64
DMA segments after the first player source packet. It covers 30 consecutive
mesh blocks and then a 36-QWC VIF DIRECT packet immediately before the next
environment-mesh block. The DIRECT packet emits 12 XYZF2 writes with a sprite
primitive. A filtered GS input trace places its coordinates near the screen
origin. Its source ownership is still unknown, so this does not prove it is
Sly's model draw. The selected player's qword-35 XGKICK remains GS state only;
the qword-469 XGKICK is rejected, and neither kick alone identifies the final
player geometry.

Next, identify what produces the downstream DIRECT packet and whether it
belongs to the player, then trace the player geometry through its final GS
draw. Keep the optional host overlay separate from this retail VIF/VU1/GS
path. Evidence: `/tmp/sly-player-follow-20261120/run.log`,
`/tmp/sly-player-batch-20261120/run.log`, and
`/tmp/sly-player-gs-values-20261120/run.log`. The captures ended at their
deliberate timeouts (exit 137); the windows were hidden and no input was sent.

### Isolated player draw check (2026-11-20, 22:15 CET)

The local decomp `master` and GitHub `master` both point at `8f7a85a3`
(2026-11-14). No later decomp source is available to reuse.

I added `OPENRAC_SLY_WORLD_ONLY_SOURCE=<guest-address>` as an unset-by-default
filter in the port-only mesh renderer. This isolates one captured source mesh
from scene depth and neighboring meshes. I also corrected solid-color debug
mode to skip texture resolution entirely; before the correction, the path
could still discard a mesh whose texture was missing.

With player source `0x00a2d9a8` isolated, the host submitted 30 draws. Skinning
was active and all sampled transformed coordinates were finite. Normal
triangle-list mode yielded a black post-HUD frame. Solid-color mode plus the
existing repeated-vertex split produced only 107 colored pixels in a 33x8
rectangle. Expanding strip triangles and scaling the vertices by 8 produced
an oversized wedge and a small fragment. This rules out scene occlusion and
missing textures as the only cause. The host path is receiving source
vertices, but its kind-5 topology/transform still differs from the game.

The host overlay captures the player before its own draw, and the retail VIF
stream also sends the player through VU1. The 17:32 trace maps the first player
packet to entries `0x401`, `0x34a`, and `0x5f`; its accepted qword-35 kick carries
GS state, not XYZ2/XYZF2 vertices, and the qword-469 kick is rejected. The
22:31 follow-up above found a later DIRECT packet but has not tied it to Sly.
The player-only solid captures test the overlay only. They do not establish
what the ordinary VU1/GS path displays. Keep the filter and solid-color path
opt-in; do not ship the guessed scale or topology as a fix.

Evidence: `/tmp/sly-player-only-20261120/run.log`,
`/tmp/sly-player-solid-fixed-20261120/run.log`,
`/tmp/sly-player-scaled-20261120/run.log`, and the displayed capture
`/tmp/sly-player-scaled-20261120/after-hud-07.png`. The three hidden runs each
used the configured Documents US ISO and cached ELF and ended at an intentional
12-second timeout, without input. Host32 build succeeded with 194/194 staged
units and 85/85 port backfills. `python3 tools/proprietary.py` reports zero
problems. No decomp source changed.

### Player skinning adapter follow-up (2026-11-20, 22:10 CET)

A hidden, 12-second native run enabled the port-only player skinning adapter
and its trace. The adapter ran for 12 logged parts of player source
`0x00a2d9a8`, transforming each part's 104-or-fewer vertices with four weights
and the captured bone palette. The sampled outputs are finite. The captured
post-HUD frame still shows the distorted grayscale corridor and no recognizable
player, so finite host-side skinning does not resolve the rendering blocker.

The initial frame dump is black because it is taken before the world draw;
the paired post-HUD frame is the meaningful capture. It confirms the client is
rendering the corridor in this run, so the black pre-draw capture should not be
read as a startup regression. The run also repeats the VU1 warning that the
qword-469 kick is rejected, while the accepted qword-35 kick remains a
state-only A+D packet for the selected mesh. This does not prove the rejected
kick causes the missing player.

Next, trace the selected strip builder's transformed position and strip-record
outputs through their consumption by the downstream GIF/GS draw path. Keep the
skin adapter experimental, keep GIF validation unchanged, and do not alter
matched source. Evidence: `/tmp/sly-skinning-check-20261120/run.log`,
`/tmp/sly-skinning-check-20261120/sly1-native-world-07.ppm` (pre-world black),
and `/tmp/sly1-native-world-after-hud-07.ppm` (post-HUD corridor capture).
The run used the configured Documents US ISO and cached US ELF, no input, and
ended at the deliberate timeout (137).

### Matched strip-packet boundary (2026-11-20, 17:50 CET)

A targeted VIF command/MSCAL trace of environment mesh packet `0x0140d410`
confirms this stream segment is the preparation packet emitted by matched
`BuildStripMeshPacket`, not the final vertex-batch draw. In submission 5,
DMA segment 66 spans `[87840,91440)` (QWC 225). Its commands are:

| Stream offset | VIF operation | VU destination / result |
| ---: | --- | --- |
| 87840 | V4-32 UNPACK, 3 vectors | Header at qword 11 |
| 87872 | V2-32 UNPACK, 106 vectors, cycle stride 3 | UVs at qword 36 |
| 89148 | V4-32 UNPACK, 106 vectors, cycle stride 3 | Positions at qword 38 |
| 90852 | MSCAL `0x318` | `g_flushBatchProgram` |
| 90856 | MSCAL `0x34a` | `g_unlitBatchProgram` |
| 90864 | V4-8 UNPACK, 106 vectors, cycle stride 3 | Colors at qword 37 |
| 91296 | V4-32 UNPACK, 8 vectors | Strip records at qword 354 |
| 91428 | MSCALF `0x5f` | `g_unlitBatchFinishProgram` |

This order and the header offsets match the decomp implementation. There is
no VIF DIRECT inside the selected segment. A 208-byte VIF DIRECT packet with
two XYZ2 writes appears elsewhere in the same DMA submission, outside this
mesh's `[87840,91440)` range. Its PRIM values `0x200` and `0x246` are valid GS
PRIM bitfields, but those two writes do not establish a complete triangle or
identify a relation to this mesh.

The matched inline `BuildStripMeshPacket` path writes the vertex arrays and
strip records, then invokes `g_unlitBatchProgram` (`0x34a`) and its finish
program (`0x5f`). A trace of the separate `BuildUnlitVertexPacket` function
produced no entries during this capture; that function serves a different
vertex-batch route and is not required for this mesh. The existing VU trace
already records entry `0x34a` writing transformed positions into VU memory.
Next, map those writes and the finish kick to the GIF packet seen by the
renderer. Do not change the renderer or GIF address validation based on the
unrelated DIRECT packet.

Evidence: `/tmp/sly-vif-command-map-mscal-20261120.log`,
`/tmp/sly-vu-source-trace-20261120.log`, and
`/tmp/sly-unlit-batch-trace-20261120.log`, using the configured Documents US
ISO and cached US ELF. The bounded runs ended at their deliberate timeouts
with no gameplay input. The separate batch trace had no entries, confirming
it did not run in this capture. No decompilation source changed.

### Player and environment kick decode (2026-11-20, 17:40 CET)

A follow-up foreground trace used the live environment mesh packet
`0x0140d410` (`source=0x00a2bdb0`, request `0x005e4b00`, 106 vertices),
which is VIF submission 5, segment 66, QWC 225, in stream window
`[87840,91440)`. The same overall VIF DMA submission also contains a 208-byte
VIF-direct packet with two XYZ2 writes, but it is outside this mesh segment's
stream window. Its PRIM values are valid GS PRIM bitfields; the trace does not
establish that the packet belongs to this mesh or forms a complete triangle.

The selected environment mesh's accepted VU1 XGKICK starts at qword 35 and
contains a 1760-byte packed A+D GIF packet (109 loops). It has 110 PRIM writes
but no XYZ2 or XYZF2 writes. The attempted qword-469 kick is still rejected:
it begins at qword 468's GIFtag payload and the strict parser reports
reserved bits. The selected player mesh's accepted qword-35 kick has the same
result: 1760 bytes and no XYZ2/XYZF2 writes. This is new, bounded evidence
that these two inspected mesh kicks carry GS state, not their drawable vertex
stream; it does not prove all level meshes behave this way or that the
rejected kick is causal.

Next, identify the separate `BuildUnlitVertexPacket` batch emitted for queued
strips and trace its finish output. Keep GIF validation unchanged until a
valid address interpretation is demonstrated. The log is
`/tmp/sly-environment-mesh-xgkick-20261120.log`; it used the configured
Documents US ISO and cached US ELF, with forced level entry `0x3`. The
8-second run ended at its deliberate timeout (137); no decompilation source
changed.

### Current player packet VU trace (2026-11-20, 17:32 CET)

A 12-second direct host32 run used the configured Documents US ISO and cached
US ELF. It booted straight to forced level entry `0x3` and presented the
experimental source-mesh overlay; it did not test the default memory-card flow
or capture a reference image. The first attempt reused the earlier DMA address
`0x016d5890`, which is absent from this run. The current packet address came
from the live mesh submit trace instead.

The player owner `0x01876610` still has 31 attachment records with finite,
orthonormal sampled matrices. Its first captured mesh is source `0x00a2d9a8`,
request `0xdaba2ce0`, mesh 0, packet `0x01878a90`, with 104 source vertices.
That packet is VIF submission 5, DMA segment 4, QWC 326; the selected stream
window is `[368,6336)`. With
`OPENRAC_TRACE_VU1_STORE_QWORD=36-307`, entry `0x401` rewrites 90 position
qwords from 38 through 305 at stride 3. For example, qword 38 changes from
`c10f03ab,c1a14abc,42a0d10d,4b0088a7` to
`4101f25b,412f4fa1,42708274,4b0088a7`. Entry `0x34a` then rewrites 181
qwords in the same range; qword 38 becomes
`c0b62427,c0f51d33,00000000,4b00cff0`. This establishes the live input and
intermediate transform data, but not the final GS vertex or a rendering fix.

In that packet, entry `0x5f` still XGKICKs from qword 469, whose contents are
the payload after the GIFtag at qword 468; the strict parser rejects it. A
later kick from qword 35 is accepted. The accepted-kick decode is now recorded
in the 17:40 section above: it contains GS state but no XYZ2/XYZF2 writes.
Keep GIF validation unchanged. Next, map the VIF DIRECT and accepted kick to
the matched strip builder's stream boundaries, then identify a complete
triangle from that producer through the native renderer.

Evidence: `/tmp/sly-current-accepted-kick-20261120.log` and
`/tmp/sly-current-dma-trace-20261120.log`. The launch used
`locally extracted US boot ELF` and
`local US retail ISO`.
The bounded process ended at its 12-second timeout (exit 137), not a confirmed
fault. No decompilation source changed.

### Material color check (2026-11-20, 17:18 CET)

The latest renderer-only comparison does not recover color. A corrected
first-material diagnostic selected request `0x005e4980`, draw index 9, pass 0
(`instance=0x5e49800000`) and ignored the other requests and passes. The first
texture packet uses TBP `0x2878`, CLUT `0x1e9b`, TFX modulate, TCC enabled,
`TEST=0x717eb`, and `FBMSK=0`. The final first-pass image is still grayscale.
The paired all-mesh captures show the known distorted gray scene; no
recognizable level or player appears. No graphics fix is claimed.

Earlier texture dumps for TBP `0x2878` showed color in the first two palette
conversions (CLUTs `0x1e9b` and `0x1e9c`) and grayscale in the third (`0x1e9d`).
All three packets share the same 58-vertex input. Since pass 0 alone remains
grayscale and its palette texture is colored, later passes overwriting color
is not sufficient to explain the image. The captured `FRAME.FBMSK=0` also
refutes the attempted color-mask theory; that renderer edit was removed.

Source comparison with `sly1-decomp` confirms `BuildStripMeshPacket` calls
`QueueMeshStrip` for each `FrameSource`. `QueueMeshStrip` reads
`AnimCursor.frame` at offset `+0x08`; `FrameLink.src` is a `FrameSource*`, not
an `AnimCursor*`. The native capture reads `cursor[2]` from the cursor passed
to the builder, as the matched function does. The runtime capture does not
prove whether that cursor is always the one used by the queued mesh strip, so
cursor selection remains unresolved. A separate first attempt used the wrong
pass filter and an early framebuffer snapshot; those images and conclusions
were discarded. The valid first-pass rerun was a
12-second foreground run on the configured Documents ISO and cached US ELF,
with one process-local Cross at native frame 300. It ended at the deliberate
timeout (137); no launcher remains. Its screenshots and logs are local under
`/tmp/sly-corridor-first-pass-fixed-20261120.log` and
`/tmp/sly1-native-world-after-hud-*.ppm`.

The next useful boundary is one triangle's final VU/GIF RGBA and alpha,
correlated with its `VertexRefs` tint, UV, decoded texture index, and palette
sample. That will separate an incorrect native GS texture function from
missing VU color/alpha inputs. Keep this in the optional port renderer and
leave matched source untouched until a real decomp discrepancy is proven.

### Render captured meshes even without GIF bytes (2026-11-20, 17:02 CET)

The present path cleared the framebuffer, then gated both the retail GIF
renderer and the port-only captured-mesh renderer on a nonempty GIF queue.
Those are independent inputs, so the captured meshes now render whenever the
mesh queue has entries, even if that frame has no GIF bytes. The optional
packet producer is also no longer nested under the retail packet draw.

The host32 SDL target rebuilt successfully. A bounded foreground run used the
configured Documents US ISO and cached US ELF, injected one process-local Cross
after 300 frames, and captured eight post-start frames. The trace reached a
384-mesh world frame; all eight saved frames were pixel-identical. This run did
not reproduce the reported flicker and does not verify the empty-GIF branch,
because the world frame also had GIF bytes. The image remains a distorted,
grayscale corridor without a recognizable player or HUD. This is a renderer
robustness fix, not a playable milestone. Log and images:
`/tmp/sly-empty-gif-flicker-fix-20261120/`.

### Strip flags and matrix choice after paired captures (2026-11-20, 16:48 CET)

The source for `BuildStripMeshPacket` confirms `VertexRefs.flags` bit 7 selects
the fog-bias value written with each vertex; it is not a strip-start marker.
The port capture now retains these bytes as `vertex_flags` and the experimental
GIF producer treats the sequence as a strip. This corrects the earlier
diagnostic that split strips on that bit. The producer also clips in
homogeneous space, writes centered GS `XYOFFSET` and resets `PRMODECONT`.

Paired captures with the same loaded scene compared matrix modes 0 and 3. Mode
0 (the precomputed row-major `model * viewProjection`, interpreted as a
column-major GLSL matrix) showed a textured corridor-like terrain. Mode 3
produced radial fans. The GL mesh path now defaults to mode 0, and the opt-in
GIF producer uses the same transform. The existing mode override remains for
comparison. This contradicts the older mode-3 conclusion recorded below.

The mode-0 capture is still distorted and lacks a recognizable player and HUD;
it is a visual advance, not a playable scene. The producer remains opt-in and
port-only. A host32 build completed, and bounded captures with the Documents
ISO and cached ELF ended at their intentional timeouts. Logs and images are
machine-local in `/tmp/sly-gl-mode0-textured-20261120/`,
`/tmp/sly-gl-reference-20261120/`, and `/tmp/sly-producer-mode0-20261120/`.

### VU kick trace after the attachment check (2026-11-20, 16:20 CET)

A bounded foreground run used the configured US ISO and cached ELF, with one
process-local Cross at native frame 300. It filtered the VU store trace to the
small packet area for submission 6 and captured VU completion, GIF parser
state, and GS writes for two representative MSCAL calls. Both VU programs
returned normally; neither hit the instruction allowance. The GIF parser was
idle before each kick, so carry-over parser state does not explain the packet
results.

At the selected call sites, the VU updates a GIFtag and clears marker fields in
the nearby packet area, but does not write transformed XYZ into that region.
One XGKICK begins inside an A+D payload and is rejected as an invalid GIFtag.
The other is accepted as an A+D state packet; its decoded writes do not form a
triangle draw. Other accepted VU kicks in the same run include isolated point
or line writes, while the relevant VIF DIRECT stream includes sprite output.
This narrows the black scene to the geometry production/packet assembly path;
it does not establish that a single rejected kick causes the black frame.

Next, trace one matched strip builder's inputs through the helper routines
that assemble its VU/GIF packet, and correlate the output with decoded GS
primitive writes. Do not shift XGKICK addresses or relax GIF validation based
on this capture. Keep any missing-producer implementation in a port-only
backfill that can later be replaced by matched decomp code. The ordinary
renderer remains black after Continue; this run did not test an image fix.

Capture logs are local at `/tmp/sly-gif-trace-20261120/` (`filtered.log` and
`source-writes.log`). Both bounded launcher runs ended at their intentional
timeouts; no game process remains.

### VU scratch-to-GIF boundary (2026-11-20)

A second bounded host32 capture used the configured Documents US ISO and cached
US ELF, with one process-local Cross at native frame 300. It filtered VU data
stores to qwords 35-40 for VIF submission 6. The retail VU stages write normal
float vertex fields in scratch: entry `0x401` transforms qword 38, and entry
`0x34a` carries UV records through qwords 36 and 39 while updating qword 38.
Entry `0x5f` updates the GIFtag at qword 35. The accepted tag is PACKED, one
register, A+D; its payload words still contain float vertex fields, so the A+D
address byte resolves to GS register `PRIM` rather than `XYZ2`/`XYZF2`. The
matching trace reports no triangle vertices for those packets. This agrees
with the earlier payload audit: retail VU output currently reaches scratch and
state-only XGKICKs, not a usable world-vertex packet in the native runtime.

The default path is still black after Continue. The immediate port task is a
separate, opt-in backfill that turns the captured retail vertex records and
material pass into valid GS vertex writes; it must stay outside matched decomp
source and replace cleanly if/when that producer is represented in decompiled
code. Do not tune the DirectRenderer or raise its GIF queue limit to compensate
for the missing producer. Capture log:
`/tmp/sly-xgkick-payload-source-20261120/run.log`.

### Visual and queue capture (2026-11-20, 15:37 CET)

The latest opt-in level capture uses the Documents US ISO and configured
cached ELF. With the entry-specific 65,536 instruction allowance, entry `0x2`
passes the former PC `0x516` budget stop, emits vertex writes, and queues
hundreds of world meshes after one isolated Cross input. The standard renderer
still captures black; only the experimental mesh overlay shows a distorted
grayscale corridor. A fresh host32 trace reconfirmed that the player has 31
attachment records with finite, orthonormal sampled matrices. It also filtered
one kind-0 level mesh (`0x00a2a488`) down to its source vertices and three
material passes. After input, the GIF queue reached its 16 MiB cap and rejected
additional packets. A lower-overhead queue audit did not reproduce that
saturation. With the experimental source-mesh overlay disabled, the default
renderer still captures black; detailed traces show only occasional small
Direct draws with off-screen bounds or transparent-looking state. The focused
source-write capture below localizes the missing geometry before Direct decode:
the accepted XGKICK carries float vertex fields under an A+D/PRIM tag. Do not
raise the queue cap or treat queued mesh count as evidence of rendered output.
Keep all port backfills out of matched decomp source.

### Focused player and strip trace (2026-11-20, 15:28 CET)

The attachment trace must run in the direct 32-bit SDL launcher, because its
hooks live in `port/sly1/native_host32/main.cpp`; the ordinary 64-bit
`build/port/sly1_native` hostgen launcher does not include them. The direct
release launcher rebuilt successfully from this branch. A first diagnostic
accidentally used the hostgen launcher and therefore did not exercise the
attachment trace; it is not evidence about the player draw. The corrected
30-second hidden capture used the configured Documents US ISO and cached boot
ELF, with one process-local Cross press at host frame 300.

That run found player owner `0x01876610`, skin/list `0x0187683c`, and 31
attachment records. The sampled local and final matrices remained finite,
orthonormal, and had determinant approximately 1 (maximum sampled row-dot
error approximately `1.62e-6`), consistent with the earlier attachment
capture. The filtered environment mesh `0x00a2a488` had 85 vertices in one
packet, three `FrameSource` material passes at `0x00a3b250`, `0x00a3b2d0`, and
`0x00a3b350`, each eight QWC wide. Its first pass supplied TEST/TEX0/FOGCOL-like
state; the next two supplied different TEX0 values and TEST state. This bounds
the mesh's material layout but does not yet show how those inputs become
accepted GS vertex writes.

After the isolated input, the shared GIF packet queue reached 16,776,544 of
16,777,216 bytes and rejected further 896-byte packets. This capture alone
does not distinguish a producer burst from a renderer that is failing to drain
the queue. Keep the cap unchanged until a producer/consumer timing trace shows
which side is responsible. The run log is
`/tmp/sly-player-attachment-host32-20261120/run.log`.

For a filtered layout trace, set both
`OPENRAC_TRACE_SLY_STRIP_LAYOUT=1` and
`OPENRAC_TRACE_SLY_STRIP_LAYOUT_SOURCE=0x00a2a488`; set
`OPENRAC_DUMP_SLY_MESH_VERTS` to that same address to print only its source
vertices. This filter is port-only instrumentation. No matched decomp source
was changed.

### GIF queue and current framebuffer check (2026-11-20, 15:34 CET)

A separate 15-second hidden capture enabled the existing GIF append and present
traces, with the same process-local Cross press at host frame 300. The queue was
drained at each present: normal frames consumed a few KB to about 20 KB, and
world frames consumed about 220-237 KB while the opt-in overlay submitted 384
meshes. No queue-full warning occurred. This does not reproduce the 16 MiB
saturation from the heavier attachment/vertex trace, so queue overflow is not a
persistent blocker. Instrumentation overhead may have contributed to the earlier
burst, but that has not been proven.

The dumped post-input frame still contains huge, stretched grayscale planes
with no recognizable player or textured level. The queue audit narrows the
current blocker back to the rendering path: reproduce Sly's VU1/GIF geometry,
material, and transform behavior in the default renderer. The world mesh count
and successful packet draining do not establish correct rendering. Capture log:
`/tmp/sly-gif-queue-drain-20261120/run.log`; latest frame:
`/tmp/sly-native-frame-check-20261120/frame-07.png`.

### Default GIF renderer output audit (2026-11-20, 15:37 CET)

A hidden host32 capture disabled the opt-in source-mesh overlay, injected one
Cross press at host frame 300, enabled Direct draw-state/bounds traces, and
dumped post-input frames. The captured frame is black. Across 598 Direct
submissions, only 21 decoded any vertices (486 total, including startup UI
traffic); large world-sized packet batches often decoded zero. The rare decoded
draws include bounds well outside clip space (for example
`(12.517,-11.079)..(12.520,-11.070)`) and zero-alpha vertex state. Another
36-vertex draw is confined to the upper-left clip edge. These draws do not
amount to a visible level.

In a separate run, the read-only GS stream parser summarized 64 VU1 XGKICK
fragments: 26 produced any native triangles, with 174 vertices total and at
most 12 from one fragment. That proves some fragments contain enough register
writes to form triangles in that parser, but it does not tie them to the Direct
renderer’s handful of draws or prove correct world geometry. The next step is
to correlate a single accepted XGKICK’s byte range and origin with the matching
Direct decode, then determine whether the discrepancy is packet concatenation,
GS state carry, or geometry that is actually off-screen/transparent. Do not
replace the normal renderer with the diagnostic GS vertex accumulator on this
evidence.

Logs and black capture are under
`/tmp/sly-direct-gif-path-20261120/run.log`,
`/tmp/sly-direct-draw-state-20261120/run.log`, and
`/tmp/sly-direct-draw-state-20261120/sly1-native-frame-03.ppm`. No matched
Sly source changed.

### Game image path check (2026-11-20)

The SafeHouse client configuration at
`~/.local/share/openthievius/config.json` selects the US image from
`~/Documents/PS2Games/Sly1/` and the cached US boot ELF at
`~/.local/share/openthievius/sly1/us/boot.elf`. That cached ELF matches the
port build's extracted `SCUS_971.98`. Earlier direct native VU diagnostic
commands recorded below used the copy under `~/pcsx2/Games/`; both US ISO
copies were checked and are byte-identical. Future direct diagnostics should
use the Documents path so their input matches the client configuration.

### VU entry-`0x2` geometry capture (2026-11-20)

I extended the opt-in entry-`0x2` trace to show VI3, VI4, and VI7 before and
after each instruction. This exposed that the short loop at PC `0x540` compares
VI12 to VI7 and exits normally; the call's larger workload is a series of
finite batches. A 65,536-cycle diagnostic run with frame and GIF-write capture
produced VU1 XGKICK packets containing XYZ2/XYZF2 writes. This corrects the
earlier conclusion that the active VU path had not emitted vertices.

The paired frame from that run needs a correction: this build had the
experimental native world renderer enabled. Its pre-HUD capture is black
because the overlay runs after the HUD pass; the gray stretched polygons in
the presented frame come from the experimental world-mesh overlay, not the
standard packet renderer. A separate run with that overlay suppressed captured
eight black frames from the standard renderer. Therefore the retail VU emits
vertex writes, but the normal renderer still does not produce the level image.

The world-stream comparison shows why entry `0x2` needs its own finite limit:
with a global 4,096 cap it stops at PC `0x516` during the level stream; with
the global override unset and an entry-local 65,536 cap it completes without
that stop. Keep the generic cap at 4,096, with 65,536 only for entry `0x2` and
16,384 for world setup entry `0x26d`. A one-shot Cross at native frame 250
reached the world path and queued hundreds of model meshes. The level overlay
shows a perspective corridor and road planes, but remains grayscale, contains
large clipped shapes, and has no recognizable player. The one-shot input is
implemented inside the game process and did not send a desktop key event.

The follow-up bounds trace identifies kind-6 meshes as the main extreme
projected outliers. A direct decomp read of `BuildStripMeshPacket` and
`BuildLitStripMeshPacket` confirms `VertexRefs.flags & 0x80` selects fog bias;
it is not a strip-restart marker. Enabling the old split-at-high-bit option did
not improve the frame. The adapter still needs retail vertex ordering,
transforms, texture/material handling, and clip-space behavior. The standard
renderer remains black when the overlay is disabled.

The opt-in VU-NDC diagnostic renderer now starts a new strip group when the
captured submission, MSCAL offset, or VU entry changes, as well as when the
qword sequence breaks. Its identity-MVP capture with screen-coordinate
conversion draws retail VU silhouettes, but still lacks reliable primitive
boundaries, material assignment, and lighting. This remains a diagnostic, not
the game's renderer.

Build: `cmake --build build/port/wave55-sdl32-release --target
port_native_sdl_host32 --parallel 4` succeeded (194 decomp units, 85 port-only
backfills). The bounded 15-second diagnostic used the Documents US ISO and
configured cached ELF, set `OPENRAC_VU1_CYCLE_LIMIT=65536`, and captured
accepted GIF writes with XYZ2/XYZF2. It ended at its intentional timeout (exit
137); no emulator or input was used. See
`/tmp/sly-vu-65536-capture-20261120/run.log`, the presented overlay frame
`/tmp/sly-vu-65536-capture-20261120/frame-07.png`, and the pre-HUD capture
`/tmp/sly-vu-65536-capture-20261120/world-07.png`.

The normal-cap comparison set `OPENRAC_VU1_CYCLE_LIMIT=4096` and used the same
one-shot Cross input. It stopped entry `0x2` at PC `0x516`; the normal
entry-local 65,536-cycle allowance avoids that stop on the same level path.
The global override is diagnostic only and overrides both entry-local limits.
After rebuilding with the entry-local limit, a 14-second run with the same
isolated Cross injection queued hundreds of world meshes and had no VU budget
stop. Its captured corridor is still grayscale and distorted, so this is
visible geometry progress, not a playable state. Log and contact sheet:
`/tmp/sly-entry2-65k-final-20261120/run.log` and
`/tmp/sly-entry2-65k-final-20261120/contact.png`.

### Refreshed player attachment trace (2026-11-20, 14:15 CET)

I reran the existing opt-in `OPENRAC_TRACE_SLY_ATTACHMENTS=1` trace in the
foreground against the current US ELF and ISO. It reached the player draw path
in world `0x88d5b0`; the owner has 31 attachment records, and the sampled
weighted targets are present. The local and final matrices shown in the trace
remain finite and orthonormal (row lengths approximately 1, determinant
approximately 1, maximum sampled row-dot error `1.62e-6`). The callback ABI
fix is holding; player attachment transforms are not the current blocker.

This used the `wave55-sdl32-release` binary with
`OPENRAC_NATIVE_SLY_WORLD_RENDERER=ON`, so any geometry visible in that window
belongs to the experimental overlay, not the ordinary game renderer. The run
also repeated the VU1 instruction-budget stop at submission 6, VIF offset
`0x6fbb0`, entry `0x2`, PC `0x516`; it did not establish a graphics fix. The
bounded process ended with status 1 after about 30 seconds. The trace output
was observed in the foreground session and was not saved as a separate log.

### Renderer strategy reset (2026-11-20)

OpenRAC's current port documentation describes a different endpoint from
completing a general VU interpreter: it implements a native renderer for each
game draw kind, studies VU programs to reproduce their output, and keeps the
shared VU/VIF/GS interpreter out of the final rendering path. We should use
that architecture here. Keep the current interpreter as a diagnostic tool,
but do not raise its global instruction budget to make a rendered scene the
goal. The actionable port task is to select one confirmed Sly draw kind and
implement a faithful, isolated native renderer from the matched packet builder
and that kind's VU output semantics. Keep it opt-in until its silhouette,
transforms, textures, and lighting match a reference capture.

References: [OpenRAC renderer design](https://github.com/OpenRAC/OpenRAC/blob/develop/docs/port/RENDERER.md),
[OpenRAC VU programs](https://github.com/OpenRAC/OpenRAC/blob/develop/docs/port/VU_PROGRAMS.md),
[OpenRAC native port overview](https://github.com/OpenRAC/OpenRAC/blob/develop/docs/port/README.md).

### Player bone matrices after the callback ABI fix (2026-11-20, 13:32 CET)

I extended the opt-in `OPENRAC_TRACE_SLY_ATTACHMENTS=1` player trace with basis
quality metrics, then ran the rebuilt native launcher once with the world-mesh
overlay disabled. The run reached world `0x88d5b0` and the player draw path. All
29 weighted attachment matrices sampled were finite and orthonormal: final
matrix row lengths were 0.999998–1.0, the largest absolute row dot product was
`1.62e-6`, determinants were 0.999997–1.0, and the largest basis component was
1.0. This confirms the earlier rank-1 player skeleton corruption is fixed by
the host callback ABI adapter described below; the old 142-million matrix
values do not recur.

This does not make the game render. The paired frame capture from the preceding
run shows the normal game output black before the optional world-mesh overlay;
that overlay draws stretched geometry and is not a faithful renderer. In this
run the native VU1 interpreter reaches its 4,096-instruction safety limit at
PC `0x516`; `0xffffffff` is the limit sentinel, not a retail instruction. A
separate kind-5 kick at qword 469 is rejected for reserved GIFtag bits. The
budget stop is in the active graphics-stream path; the qword-469 rejection is
not evidence of a valid world-vertex packet being lost. Keep tracing the
normal kind-0/6 path until a VU submission produces actual XYZ2/XYZF2 writes.

Evidence: `/tmp/sly-player-bones-20261120.log`. The run reached 95 game frames
and ended at its intentional 30-second timeout (exit 137), with no launcher
fault. The refreshed host32 build compiled all 194 staged decompilation units
and 85 port backfills. The decompilation checkout remains at `8f7a85a3`.

### Player pose callback host ABI (2026-11-20)

The rank-1 player attachment rotation came from a host calling-convention
mismatch, not from the matrix composition or the retail pose source. The
decompiled `CombineChildPoseRotations` definition places its arguments as
`(self, rotation, vector, time)`, but its method table installs it in the
`AttachGetRot` slot, whose host call order is `(self, time, rotation, vector)`.
That happened to follow the EE register convention in the original binary;
the native i386 build uses stack arguments, so the callback received shifted
arguments and left the rotation output unwritten.

`port/tools/compile_decomp_host32.py` now reorders only the staged host
definition. The decompilation source and its declarations are unchanged. A
bounded hidden native run with the player attachment trace showed the callback
writing a finite rotation with unit-length rows, and the player root no longer
appeared in the rank-1 world-frame trace. The 15-second run ended at its
intentional timeout without a fault. This localizes and removes the known
player pose corruption, but that hidden trace run does not verify the visible
rendered result or establish gameplay readiness.

Evidence: `/tmp/sly-pose-writer-20261120/run-abi-fix.log`. The first run also
exposed and fixed an unsafe pointer assumption in the diagnostic helper; its
fault was in the trace, not the game. The world-frame magnitude check now
examines only the nine rotation elements and ignores row padding.

### VU entry `0x2` budget stop (2026-11-20)

The stop at PC `0x516` is VU instruction-budget exhaustion, not a retail
`0xffffffff` upper instruction. That value is the translator's sentinel when
the loop ends at its 4,096-instruction limit. The earlier generic VIF message
incorrectly made it look like an unsupported opcode.

I moved the context report to the actual budget-exhaustion path and included
the VIF submission and stream offset. A bounded native run reproduced the
stop at submission 6, VIF offset `0x6fbb0`, entry `0x2`, after 4,096 cycles at
PC `0x516`. Its final instruction trace visits PCs `0x515` through `0x543`;
upper word `0x2ff` is the VU NOP encoding. Other entry-`0x2` submissions hit
the same safety limit at different PCs, confirming active loop execution.
The global instruction budget remains unchanged because earlier experiments
show that raising it only reaches more loops and can conceal additional
control-flow or initial-state problems. This trace makes no guest-state
changes and does not fix the missing graphics.

A fresh bounded trace now includes VI7, which the earlier trace omitted. The
branch at PC `0x540` is `IBNE VI7,VI12`, not a test for VI12 becoming zero. In
submission 6, VI7 is 22 and VI12 advances from 13 to 16, 19, then 22; when
they match, the branch falls through to the helper return at PC `0x543`. The
inner loop is finite and processes three entries. The previous estimate of
21,841 increments to wraparound was based on the missing VI7 value and is
retracted.

The whole entry-`0x2` call still reaches the configured 8,192-cycle limit in
this trace, while VI5/VI8 and the helper path advance through additional work.
This shows the call is doing multiple finite batches; it does not establish
that 8,192 cycles are enough for the full workload or that a larger limit will
emit a usable vertex packet. Keep the safety limit unchanged until we capture
the full call's completion and its resulting GIF writes.

I tried the existing `OPENRAC_VU1_CYCLE_LIMIT=200000` setting, bounded first to
15 seconds and then to 60 seconds. Neither run produced an observable
completion report or a VU budget warning before timeout, so the experiment is
inconclusive about eventual termination and does not justify changing the
default. The VIF failure report now distinguishes budget exhaustion from an
unsupported instruction; it no longer labels the `0xffffffff` sentinel as a
bad game opcode.

Build: `cmake --build build/port/wave55-sdl32-release --target
port_native_sdl_host32 --parallel 4` succeeded (194 decomp units, 85 port-only
backfills). A 12-second native launch used the Documents US ISO and cached ELF,
with `OPENRAC_VU1_CYCLE_LIMIT=8192`; it reproduced the finite inner-loop
values, reached the 8,192-cycle limit, and was ended by the intentional timeout
(exit 137). No emulator or input was used. Capture:
`/tmp/sly-vu-vi7-documents-20261120.log`. Earlier default-limit captures:
`/tmp/sly-vu-entry2-loop-20261120.log`,
`/tmp/sly-vu-program2-20261120.log`,
`/tmp/sly-vu-entry2-extended-budget-60s-20261120.log`, and
`/tmp/sly-vu-budget-stop-kind-20261120.log`.

### Attachment pose trace (2026-11-18)

I added the opt-in `OPENRAC_TRACE_SLY_ATTACHMENTS=1` trace at the native model
submission boundary and ran the renderer-enabled hidden launcher once. It
reached world `0x88d5b0` and the player mesh. The class-97 owner has 31
attachment records; all 29 weighted bone indices sampled have non-null target
pointers. The binder is therefore populating the skeleton, which rules out a
missing-target explanation for the distorted player.

The captured local matrices remain plausible (largest absolute component about
158), while the corresponding final matrices are already badly corrupted
before host skinning is applied (largest absolute component about 142 million).
This moves the blocker upstream of the host skinning adapter, into the guest
attachment pose update or the transforms it consumes. The trace does not yet
record those input transforms, so it does not identify which input or update
produces the first bad result. Next, capture the owner, parent, and target
transforms immediately before `UpdateAttachmentFrames` composes them, then
compare them with its output. Keep any corrective implementation in the port
backfills until the matching decomp C is available.

Evidence: `/tmp/sly-attachment-trace-20261118/run.log`. The run used the
renderer-enabled `wave55-sdl32-release` build, a hidden SDL window, and only
process-local test inputs; it was bounded to 30 seconds. It also logged the
independent VU1 stop at PC `0x526`, so that graphics-stream issue remains.

### Player skinning trace (2026-11-18; kind-0 route added 2026-11-21)

**Superseded:** the host transform described below was based on a mistaken
equivalence between strip morph-key weights and the part's bone palette. The
top-of-file 2026-11-21 audit supersedes any claim here that host skinning was
implemented or visually validated. The experiment has been removed.

The player reaches the native model draw path in world `0x88d5b0` as a class-97
owner with 30 kind-5 `PartMesh` entries. Each has four bone indices; the part
has no `PartStrip` entries. `BuildStripMeshPacket` supplies four per-vertex
weights, which are normalized in the captured samples. The capture hook had
discarded those weights, so the host renderer drew only base positions.

The old CPU path treated the per-vertex morph-key values and `PartMesh` bone
palette as a skinning pair, for kind 5 and later kind 0. That interpretation
was not supported by the matched builder and is now withdrawn. The matrix
captures remain useful as palette data, but their correspondence to vertices
must be derived from the actual morph and bone paths separately.

The same run still stops a separate VU1 stream at PC `0x526` on an all-ones
instruction. That is independent of this host-side skinning experiment. No
recognizable level or playable frame is confirmed.

Last checked: 2026-11-20, 13:32 CET. The refreshed host32 build uses the
sibling `sly1-decomp` checkout at `8f7a85a3` (`master`, matching `origin/master`).

### Superseded: rank-1 hierarchical propagation report (2026-11-20, 09:00 CET)

This diagnosis is superseded by the same-skin VIF-source recheck at the top of
this handoff. The current trace shows ordinary matrices at the exact source
used for UNPACK, including the previously cited indices 3, 4, and 5.

I analyzed all dumped bone matrices: bones 8 and 29 have row_cross=1.0 (valid
orthogonal rotations), while bones 1,2,3,4,5,7,9 are rank-1 (row_cross=0.0).
All bad bones share the SAME rotation direction (normalized ~(-0.35,0.26,-0.87)),
and their magnitudes grow geometrically: idx3 ~63, idx4 ~1.8e5, idx5 ~1.4e8.
Their translation vectors are proportional to that same direction. This is the
signature of a rank-1 matrix being composed down the pose hierarchy: once one
bone's m110 becomes rank-1, every descendant stays rank-1 and its scale
compounds (parent.m110 rotates the child pos into the same direction).

The matrix builders (func_00188850 BuildEulerRotationMatrix, func_00188A20) are
real translations, not stubs, so the root is a bad pose input (axis/angle or a
pose-source getRot returning a degenerate matrix) for one bone, then hierarchical
propagation. Decompiling the pose-source evaluation that produces the first rank-1
matrix is the concrete remaining task. No code changed this turn; checks pass.

### Superseded: bone corruption pattern and timing (2026-11-20, 08:00 CET)

The same-skin VIF-source recheck at the top of this handoff did not reproduce
these extreme values or rank-1 matrices.

I dumped the full 16-float bone matrices (OPENRAC_DUMP_BONE_ALL) and added a
time series (OPENRAC_BONE_TIMESERIES). Findings:
- The corrupted bone matrices are RANK-1: every row, including the translation
  row, is parallel to a single direction (e.g. bone idx 3 rows -1.65,1.25,-4.09
  / -6.36,4.79,-15.7 / 5.26,-3.96,13.0, translation -28,20,-64 — all parallel).
  A valid bone matrix has three orthogonal rotation rows.
- The corruption grows down the bone hierarchy: idx 3 max ~63, idx 4 ~1.8e5,
  idx 5 ~1.4e8, idx 7 ~2.3e7 — while leaf bones (idx 8 ~831, idx 29 ~657) are
  valid orthogonal rotations. This is a bad pose-axis/matrix composition, not
  random heap corruption.
- Time series for bone idx 5: it is ALREADY 1.4e8 at the first sample (frame 0)
  and does not grow over frames (then the region is reused). So the bad matrix
  is written at pose setup, not compounded per frame.

The bone palette fill is in ASM pose-evaluation code (func_00172EE0 and related,
with no decomp C), and the existing pose-rotation trace sites in pose_source.cpp
are not reached for this object. Reproducing/fixing the pose evaluation is a
large task requiring that ASM to be decompiled or backfilled. No state forced;
opt-in diagnostics, checks pass.

### Superseded: bone corruption at VIF source (2026-11-20, 07:00 CET)

The same-skin VIF-source recheck at the top of this handoff found ordinary
matrices at UNPACK. Treat the following report as a stale diagnostic result.

I added OPENRAC_TRACE_BONE_UNPACK at the exact VIF unpack of
`skin->bones[k].m` in DrawModelPart (placed_object_model.cpp:2109) — the matrix
the retail actually sends to the VU. It confirmed the bone matrices are corrupt
at the SOURCE, not just in the host adapter: sampled bone matrices have max
absolute components of 1.4e8, 2.3e7, 1.7e5 (a valid bone matrix is ~1e2),
while others are normal (~40-800). So the player's skin bone palette contains
garbage before any host processing. This definitively rules out the host
skinning adapter and the attachment compose path as the origin.

The bone palette is filled by pose evaluation (pose_source.cpp / ASM functions
like func_00172EE0 Player::pose) — not present as decomp C — via the axis-angle
and ramp values traced by the existing pose-rotation probe. Finding which pose
input produces the first bad bone needs tracing the pose evaluation into the
bone matrix writes, which is deeper ASM logic with no decomp C to instrument.

The attachment objects are class 79 (0x4F, descriptor D_00219260), standard
PlacedObjects whose transforms come from frame propagation; ComputePlacedObjectWorldFrame
and unscaleByParent both ruled out as the direct writers of the 1e6 rows.

No state forced; opt-in diagnostics, checks pass.

### unscaleByParent ruled out (2026-11-20, 06:00 CET)

I hypothesized the corrupted attachment rotations (rows ~1e6) came from the
`unscaleByParent` path in ApplyPlacedObjectTransform (placed_object.cpp:2040),
which divides the parent matrix diagonal by itself (`1.0f / m.r[i].i`) — a near
zero diagonal would explode. I added an opt-in OPENRAC_TRACE_UNSCALE at that
division and ran the launcher: the path was NEVER taken (0 traces) for the
player's attachments. So that hypothesis is ruled out.

I also dumped the attachment object's vtable: vt[0xc0] resolves to
func_001660A0 (UpdateLinkConstraint), consistent with FramedObjectVt.f. That
function does not write sub110/sub140, confirming the transform is set earlier
by the world-frame transform propagation (ApplyPlacedObjectTransform's m25/m24
chain) from pose/animation data, not by the per-attachment f method. The exact
writer of the bad rotation rows is still unidentified; finding it needs tracing
the transform assignment into the FramedObject sub110/sub140 fields during the
frame update. No state forced; checks pass.

### Attachment transform corruption localized (2026-11-20, 05:00 CET)

Building on the other agent's attachment/skinning trace (commit 6a00d81), I added
OPENRAC_TRACE_ATTACH_COMPOSE at the exact MultiplyMatrices call in
UpdateAttachmentFrames (placed_object_model.cpp:1633). It dumps the owner
inverse (e), the local pose (q10), and the attachment object's sub140/sub110
that BuildMatrixFromRotationAndTranslation reads to form c.

Decisive result: the owner transform (v140/m110 = translation 2179,-21570,740
and a valid rotation) and every local pose q10 (max component <= ~54) are
plausible. The corruption is entirely in the attachment objects' transforms
(obj.sub110 rotation rows): some are degenerate (zero rows) and some are scaled
~1e5 (e.g. rotation rows -857971,-28812,1.69e6 / -644977,-21659,1.27e6 /
-220217,-7395,434593, position 48172,-20024,-90022). Because BuildMatrix reads
only the first 3 rotation rows and the position, the garbage in later columns
of my 16-float dumps is not the cause; the first rows themselves are bad.

So the final bone matrix (m50) is corrupted BEFORE host skinning, by whatever
writes the FramedObject sub110/sub140 transforms (guest pose/animation logic not
present as decomp C). This confirms the other agent's upstream conclusion and
localizes it to the input transforms. Fixing it needs that pose update backfilled
in the port once its decomp C is available — not a host-side matrix tweak. The
vt->f method resolves to func_001660A0/func_001DDE90 but those are likely
address-reuse coincidences, not the actual writer. No state forced; checks pass.

### VU1 microprogram path check (2026-11-20, 04:00 CET; superseded at 22:15)

An earlier trace searched for the VU program's data address as if it were the
MSCAL entry and concluded that the player skipped VU1. That conclusion was
wrong. The targeted 17:32 VIF trace later correlated player packet
`0x01878a90` with submission 5 and entries `0x401`, `0x34a`, and `0x5f` (see
[current player packet VU trace](#current-player-packet-vu-trace-2026-11-20-1732-cet)).
The host GL overlay also captures the player independently, which is why an
overlay-only capture cannot establish what the ordinary VU1/GS path shows.

The old primitive/scale experiments still establish only that the guessed
overlay is not a recognizable model. The actual VU output has intermediate
position writes, but its accepted qword-35 kick is state data and qword 469 is
rejected. Continue correlating the player's VU output to its complete final GS
packet; do not rule out the VU program or treat the overlay result as the
ordinary renderer's result.

### Kind-5 scale/topology investigation (2026-11-20, 03:00 CET; corrected 22:15)

I tried opt-in player-only scale (OPENRAC_PLAYER_VERTEX_SCALE) and split-strip
rendering (OPENRAC_PLAYER_SPLIT_STRIPS) to make the kind-5 character visible.
Scaling and primitive-mode experiments produced wedges, not a recognizable
character. The earlier claim that `0xff` marked a strip restart was wrong:
matched `BuildStripMeshPacket` uses `VertexRefs.flags` bit 7 to choose fog bias,
and the lower bits select a tint. The repeated-position split remains a host
heuristic; the flags do not establish strip boundaries.

The 04:00 trace was later corrected by the 17:32 VIF capture above: the retail
player packet does enter VU1. The 22:15 isolated capture is from the separate
GL overlay and repeats the small fragment/oversized-wedge result; it says
nothing about the retail VU1/GS output. The remaining task is to trace this
player packet through its downstream GIF/GS work and compare that result with
the overlay. Do not ship the scale or split heuristic as a fix. See the current
[isolated player draw check](#isolated-player-draw-check-2026-11-20-2215-cet).

### Kind-5 player matrix/primitive decode (2026-11-20, 02:00 CET)

I re-applied the kind-5 fixes (capture/submit filters now accept the strip kinds,
and context-2 GS registers TEX0_2=0x07/TEX1_2=0x15/CLAMP_2=0x09/TEST_2=0x48 are
decoded). The player's 30 meshes now submit with a real tex0 and no abort.

I then found why the character was invisible even with correct tex0: the player
mesh needs the `model*vp` matrix convention (mode 0), while the world/level
meshes need `vp*model` transposed (mode 3). I proved this by measuring the actual
render-matrix NDC: with mode 3 the player collapsed to NDC ~7e-5 (sub-pixel);
with mode 0 it spans ~+-0.011 (~2% of screen). I made a per-mesh convention:
source 0xa2d9a8 (the player character) uses mode 0, the world uses mode 3, with
OPENRAC_NO_HYBRID_MVP to opt out.

I also found the player mesh was being drawn as a single giant triangle
(a white wedge covering the lower screen) because kind-5 VertexRefs are authored
as a triangle list, not a strip; the player mesh is now drawn with GL_TRIANGLES.
After both fixes the giant wedge is gone and the frame shows the coherent road
with a center divider (/tmp/sly-hybrid2/f.png). The character itself is still
not clearly visible as a recognizable Sly figure — its scale is small (~2% of
screen) and its texture is a real but small/dark upload. No state was forced;
stable runs (tcache mitigation) confirmed no crash. Checks pass.

### Heap stability mitigation: disable glibc tcache (2026-11-20, 00:30 CET)

I found a verified mitigation for the intermittent `malloc(): unaligned tcache
chunk detected` abort. Setting `GLIBC_TUNABLES=glibc.malloc.tcache_count=0`
gave 5/5 clean runs; without it the abort returns (~1/4). This confirms the
corruption is confined to glibc tcache metadata (valgrind memcheck reproduces
the abort but reports ZERO invalid writes/reads/races, so the corrupting write
is not a normal host-heap overflow — it is a concurrency/logic issue in valid
memory that only manifests through tcache).

I made this automatic: the SDL launcher's main() re-execs once with
GLIBC_TUNABLES set before libc initializes (env var OPENRAC_TCACHE_REEXEC
guards re-exec; OPENRAC_NO_TCACHE_FIX opts out). Verified: 6/6 default runs
with NO env flags had zero aborts; with the opt-out, aborts returned.

With the heap stable, a windowed run reached ui_state=3 at attempt 2 (vs ~1/5
before) and captured 64 gameplay frames with no abort. The captured frame
(/tmp/sly-fixplay/f00.png) is STILL the distorted gray/yellow road-clipping
view — no recognizable level/character/HUD. So this fixes stability, not the
rendering fidelity. It is a MITIGATION, not a root-cause fix; the underlying
corrupting write is still unpinned (ASan unavailable, instrumented builds hide
it). Checks pass.

### Post-input gameplay frame captured — not recognizable (2026-11-19, 23:30 CET)

I made the gameplay frame dump sticky (once ui_state=3 is seen, keep capturing)
and finally captured 64 frames at gameplay state in /tmp/sly-latch3/ (run 3 of
5, ui_state=3 confirmed in the trace). I viewed the captured frames
(g00.png, gameplay.png): they show a severely distorted view — gray surfaces
and thin yellow/grey strips converging, as if the camera is clipping into or
very close to the road/bridge geometry. There is NO recognizable Sly level, NO
character, and NO HUD. This is direct evidence that reaching ui_state=3 does
not yield a playable frame: the camera framing/scale during gameplay is wrong
and the player character (kind-5 meshes filtered) and HUD are absent.

So the goal is definitively not met despite reaching the gameplay state. The
remaining work is substantial: correct the gameplay camera placement/scale,
decode/render the kind-5 player, reproduce the HUD, fix the save-prompt
navigation reliability, and pin the mesh-submit heap corruption (needs an ASan
or symbol-rich reproducing build). No game-state was forced; the frame is a
genuine capture. Checks pass.

### Gameplay state (ui_state=3) reached via windowed input (2026-11-19, 22:30 CET)

MILESTONE: the native launcher reached `ui_state=3` (gameplay, pause_open=0)
with windowed keyboard input. The sequence
`CROSS, UP, CROSS, START, CROSS, DOWN, CROSS, START`
(from /tmp/nav_full.py, 0.2s holds / 0.4s gaps) navigated the save-file prompt
into gameplay. Verified in /tmp/sly-navfull/run.log: `f=65 w=0x88d5b0 ui=3
p=0 pg=7`, and over a repeat run /tmp/sly-rep2: 7 frames at ui_state=3. The
camera moved during the transition (pos 2616->2372, vp0 -0.138->-0.198).

However this is INTERMITTENT (~1/4 windowed runs reach ui=3; others reach ui=4
or stay at ui=5). The synthetic state-driven menu driver with the same sequence
and long holds still does NOT advance the prompt — real keyboard events differ
from the injected pad bits in a way not yet understood. I added an opt-in
OPENRAC_DUMP_GAMEPLAY_ONLY frame filter to capture frames only at ui_state=3,
but did not yet capture one in a successful run (the window is brief and the
heap abort ends many runs).

So gameplay is reachable natively, but no post-input frame yet shows a
recognizable character/HUD — the kind-5 player meshes are still filtered out
and the UI text/menu render path is not reproducing the HUD. Checks pass.

### Heap corruption isolated to mesh submission (2026-11-19, 21:15 CET)

I added opt-in isolation flags and ran a controlled abort matrix (MALLOC_CHECK_=3,
hidden mode). The corruption is definitively in the mesh-submit path:
- Splash only (OPENRAC_NO_DEFAULT_LEVEL=1): 0/4 aborts — level/mesh-specific.
- Mesh submit OFF (OPENRAC_NO_MESH_SUBMIT=1): 0/6 aborts.
- World-mesh queue OFF but vector copy ON (OPENRAC_NO_WORLD_MESH_QUEUE=1):
  1/8 aborts (`free(): double free detected in tcache 2`).
- GL world render OFF: 1/4 aborts.
- Full path: ~1/6 aborts (plus an occasional SIGSEGV).

Key deduction: with the queue OFF, no world meshes are ever submitted, so the
present path frees no mesh vectors — yet a double-free still occurred. So the
corruption is NOT in the present/queue path; it is in `submit_model_part` itself
or the shared mesh maps. Both the vector copy (`mesh = found->second`) and the
queue call can trigger the abort, i.e. both are downstream malloc sites that
detect an already-corrupted tcache. Removing the copy earlier made it 6/6 —
confirming the copy is only a detector, not the cause.

Guest heap backfills (bump allocators in guest RAM) and VU-NDC copy helpers are
bounds-checked and ruled out. Guest RAM (0..0x02000000) cannot reach the host
arena at 0x0d6xxxxx. 32-bit ASan is unavailable (dangling libasan.a), no gdb,
guard.so cannot preload, and every instrumented build hides the bug. The exact
corrupting write remains unpinned with this toolchain — a genuine environment
blocker. The isolation flags are opt-in and off by default; checks pass.

### Menu navigation: mask bug fixed, prompt still blocks (2026-11-19, 20:15 CET)

I found a real bug in the test-input harness: its documented "Cross" mask was
0x40, but in the DualShock button enum 0x40 is DOWN; Cross is 0x4000. So all
the earlier Up+Cross injection sequences were actually Up+Down. Fixed the mask
docs and the new state-driven menu driver to use 0x4000 for Cross.

I added an opt-in state-driven menu driver (OPENRAC_TEST_DRIVE_MENU) that reads
the game's pause page via sly1_native_menu_page_and_state() and injects
Start/Cross/Up when the game reaches the save-file prompt (page 7), with a
multi-frame button hold so the slow game pad poll observes it. Verified the
injected buttons DO reach the report (pad trace shows held=4000/0010 alternating,
matching Cross/Up in the game's masks) — but the menu STILL stays at page 7.
So the prompt is not dismissed by these injections, while real windowed
keyboard input (send_yes.py + send_resume.py) does advance it (page 7 -> 0,
camera moves). The difference is likely a press-edge/timing nuance in the menu
input handling that the synthetic injection does not reproduce.

The best post-input frame so far (/tmp/sly-finalplay/frame.png) shows a coherent
road/bridge with lane markings converging to a vanishing point — a recognizable
environment, with a moving camera, but no character or HUD. Checks pass.

### Input path verified; game stuck at save-file prompt (2026-11-19, 19:15 CET)

I added opt-in diagnostics (all off by default) to settle the input question:
- `OPENRAC_TRACE_TURN_HEADING` now traces `ControlPlayer` entry, the pad
  buttons it sees, and `PollPadInput` decoded buttons.
- `OPENRAC_TRACE_CAMERA` dumps the camera position and view rows every 20 frames.

Decisive findings:
1. `ControlPlayer` IS called every frame with valid args (self=0x016737e0,
   pad=0x08728380/0x08728460, dt~0.033).
2. `PollPadInput` IS reached and decodes input correctly: with Right held it
   produced `buttons=0x8000`. So the input path (SDL -> pad read -> byte swap ->
   PollPadInput -> PadRecord.buttons) WORKS. The earlier "input lost" reading
   was a bad trace (wrong offset); a second bad reading was a 1-frame injection
   consumed before the next pad read.
3. The camera does NOT move under sustained test injection because the game is
   stuck at the save-file prompt (`ui_state=5, pause_open=1, pause_page=7`),
   never reaching gameplay (`ui_state=3`); gameplay input is gated by the menu.
4. With windowed Yes/Resume input the game DID progress to `pause_page=0` and
   the camera moved (pos 2616 -> 2207 over frames 20-100, vp0 -0.1383 ->
   -0.2200). A captured frame (/tmp/sly-finalplay/frame.png) shows a coherent
   road/bridge with lane markings converging to a vanishing point — a
   recognizable environment, but still no character or HUD.

So the input and camera paths work; the port's remaining gap is reliably
navigating the retail save-file prompt into gameplay, plus character/HUD and
textures. The heap abort still ends some runs. Checks pass, default path clean.

### Vector copy proven to be only the detector (2026-11-19, 18:15 CET)

I tested a structural fix at the detection point: instead of
`NativeSlyMesh mesh; mesh = found->second;` (a deep copy of four vectors) in
`sly1_native_submit_model_part`, I referenced the map entry directly under the
lock (`const NativeSlyMesh& mesh = found->second;`), eliminating the copy.

Result: the abort became MORE frequent (6/6 runs aborted with
`malloc(): unaligned tcache chunk detected`, vs ~1/2 before). This definitively
proves the vector copy was only the glibc DETECTION point (the next allocation
after an already-corrupted heap), not the cause. The corrupting write is a real
cross-thread heap overwrite elsewhere; removing one detection site just moves
it to the next malloc. The change was reverted.

32-bit ASan remains unavailable (the `libasan.a` symlink is dangling and the
`.so` script points at a missing file), and every instrumented build (Debug
-O1, RelWithDebInfo -O2, -O3 -g, -fno-omit-frame-pointer) shifts layout/timing
enough to hide the abort. Only the exact Release binary reproduces it. This is
a genuine environment blocker: pinning the corrupting write needs an ASan
build or a reproducing symbol-rich build, neither of which this toolchain
provides. Checks pass, tree clean.

### Double-free free-site is in the present thread (2026-11-19, 17:30 CET)

I used a malloc/free interposer (dfree.so) that confirmed a real double-free on
the first Release run. The free-side return addresses resolved to
`openrac_native_window_present -> sly1_native_host32_main -> main`, i.e. the
HOST/present thread destroys a vector whose buffer was already freed. The
detection side (glibc abort) resolves to the vector copy in
`sly1_native_submit_model_part` on the game thread. So the corruption crosses
threads: a buffer owned by a world-mesh vector is freed in the present thread
and then copied/reallocated by the game thread.

I audited the guest heap backfills (func_0018D500/0018D5C0, front_heap_reset):
they are bounds-checked bump allocators in guest RAM (0x00010000..0x02000000),
NOT host malloc, so they cannot directly corrupt the host tcache. The host
`g_world_meshes` vector is mutex-protected on both submit and present, so it is
not an obvious double-owner.

I built an `-O3 -g` build (wave55-sdl32-relg) to get line tables in the runtime
units while preserving Release timing — but adding `-g` changes the binary
layout enough that the abort no longer reproduces in 6 runs. Every instrumented
build (Debug -O1, RelWithDebInfo -O2, -O3 -g) shifts timing/layout and hides the
bug; only the exact Release binary reproduces it. So the exact offending free
remains unpinned with the available tooling (32-bit ASan is unavailable in this
toolchain). This is a genuine environment/tooling blocker for the heap bug.

No code changed this turn; checks pass.

### Heap abort backtrace resolved to vector copy (2026-11-19, 16:45 CET)

I reproduced the abort immediately in the Release build with
MALLOC_CHECK_=3/MALLOC_PERTURB_=165 and captured a SIGABRT stack with --trace.
With line tables now in the staged units, addr2line resolved the chain:
- `func_00166690` DrawModelPart (placed_object_model.cpp:2047)
  -> `sly1_native_submit_model_part`
  -> `NativeSlyMesh::operator=` -> `std::vector<uchar>::operator=`
  -> `_M_allocate_and_copy` -> `__new_allocator::allocate`
  -> `malloc(): unaligned tcache chunk detected`
- other frames: func_001533A8 (active_set_solver.cpp:139),
  func_00126270 (placed_object.cpp:2287), func_001EE5C8/func_001EE668
  (warp_menu.cpp:3599/3615, the VIF/GS writers).

This is the DETECTION point (the next malloc after corruption), not the cause:
the vector copy allocates a fresh buffer and glibc detects the already-corrupt
tcache. The earlier suspect that the copy is outside the mutex is FALSE — the
copy `mesh = found->second` IS inside `std::scoped_lock(g_native_sly_mesh_mutex)`.
The corrupting write is elsewhere (likely a guest-side double-free/overflow via
the port heap backfills), still not pinned. A 32-bit ASan build is unavailable
in this toolchain, so the exact offending free cannot be captured.

No code changed this turn; checks pass.

### Semaphore "desync" is a misdiagnosis (2026-11-19, 16:15 CET)

I traced ALL semaphore events (OPENRAC_TRACE_ALL_SEMA +
OPENRAC_TRACE_SEMAPHORES_FROM_START + OPENRAC_STARTUP_TRACE) in a windowed run.
The frame-done semaphore (id 5) shows a healthy, steady 1:1 pattern:
`signal count=1` (caller 081407ed, render thread) then `wait count=0`
(caller 08140426, game thread), repeating ~100 times with no break. The run
was STABLE: world=0x88d5b0, 86 frames, no crash, pages 0 and 7 only.

So the earlier "game/render frame-done semaphore desync / RunPendingWorldLoad
never completes" conclusion was WRONG — the handshake is fine. The intermittent
stalls are timing variations of the same slow load, not a semaphore deadlock,
and some runs abort from the heap corruption instead. This removes a false
blocker; the real remaining issues are the heap double-free (which ends some
runs) and the slow/variable load transition. No code changed; checks pass.

### Test-input button-sequence harness (2026-11-19, 15:30 CET)

I extended the hidden-mode test harness with a generic button-sequence injection:
OPENRAC_TEST_BUTTONS_AT_FRAMES='frame:mask[:hold],...' (mask 0x10=Up, 0x4000=Cross,
0x08=Start) injects multi-button presses at given native frames, via a new
Input::test_press_buttons_once() bitmask path. This lets menu navigation
(Up+Cross) be driven in hidden mode without the windowed semaphore desync.

Verified: all 8 scheduled sequences were injected; the game reached page 7.
But the run still hit the heap abort (`malloc(): unaligned tcache chunk`) and
the level-load stall (`world=0` until frame 61, then page 7), so gameplay was
not reached. The harness is a diagnostic aid; it does not fix the desync or the
abort. Checks pass.

### Card emulation now default (2026-11-19, 14:45 CET)

I made memory-card emulation default (OPENRAC_NO_MEMCARD restores no-card),
so the retail "no memory card" prompt no longer blocks progression. Verified:
the no-card page (3) is gone; the saved states show card_state=3/card_result=0
(a formatted card) and only pages 0 and 7 (the save-file prompt) appear.

The game still does not reliably reach controllable gameplay: the game thread
runs very slowly with the new default (~frame 71 in 26s) and stalls at page 7;
windowed input also desyncs the frame-semaphore handshake. The intermittent
heap abort (`malloc(): unaligned tcache chunk detected`) reproduces in the
Release build once per ~2 runs but not in the -O2 RelWithDebInfo build (timing
shift), so a resolved abort backtrace is still unavailable. No code beyond the
card default changed this turn; checks pass.

### Windowed-load desync diagnosed (2026-11-19, 14:00 CET)

I traced the intermittent windowed stall (never reaching controllable gameplay
reliably). The pad input reaches the game (`held=0010` D-pad, `held=4000` Cross),
and `sly1_native_force_level_boot()` queues the level (cd_reads 6), but
`g_currentWorld` stays 0 and the game thread blocks in `BeginRenderFrame`
(`func_0015E9F0`, render_frame.cpp:348) on `g_frameDoneSemaphore`
(`sly1_native_wait_semaphore`). The render thread (which posts the semaphore at
render_frame.cpp:490, `func_0015EE80`) stops posting after ~63 events in the
stalled windowed run, while `RunPendingWorldLoad` calls `DrainRenderFrames(1)`
which awaits two frame-done semaphores — a game/render thread handshake desync
specific to windowed mode (hidden runs are stable). QueueModelPartDraws is still
called on the class-4 owner (views=0x1, 1962 parts), so the world partially
exists; the trace read of g_currentWorld=0 is inconsistent with that.

This is a concurrency bug in the frame-semaphore handshake, distinct from the
draw/material gaps. A faithful fix needs the render-thread posting cadence
corrected for the windowed path. No code changed this turn; checks pass.

### Matrix convention fix: coherent level geometry (2026-11-19, 13:15 CET)

Major visual advance. The world-mesh matrix convention was wrong: mode 0
(using the precomputed mesh.mvp) collapsed the level into a fan/abstract
terrain. Testing the four conventions (OPENRAC_SLY_WORLD_MVP_MODE 0-3) showed
**mode 3** — compute vp*model then transpose for the GLSL column-vector
shader — renders a coherent 3D scene: parallel walls/road surfaces converging
to a vanishing point, with textured detail along the edges
(`/tmp/sly-m3base/full.png`). This is a real level structure, not abstract
terrain. I made mode 3 the default, with OPENRAC_SLY_WORLD_MVP_MODE as an
override. Verified with no env flags: level loads (cd_reads 6, world 0x88d5b0)
and the corridor renders (637925 non-black pixels), no crash.

Separately, the kind-5 material decode: the player's kind-5 strip packet uses
**context-2 GS registers** (TEX0_2=0x07, TEX1_2=0x15, CLAMP_2=0x09,
TEST_2=0x48), which the capture hook ignored (it only read context-1). I added
context-2 decoding and enabled kind-5 capture/submit. The player meshes now
submit with a real tex0 (0x2003f084cd40a9d5, previously 0) and no crash; a
small character-like blob appears near centre. The scale is still small.

Checks pass. Default path now shows the corridor; the matrix fix is the key
change this turn.

### Kind-5 transform/material decode attempted (2026-11-19, 12:30 CET)

I attempted the dedicated kind-5 decode. The player's model matrix read by
`submit_model_part` IS correct: translation (2179,-21570,740), a rotation,
and the view_projection with translation (3998,396,10870,-10634). Recomputing
the projection of local points (±20, z 43..116) through mvp = model*vp puts
the character near screen centre (NDC ~0) spanning ~2% of the screen — a small
blob, not sub-pixel (an earlier 17-value misparse had wrongly suggested
+-0.22/-0.13). The material is `tex0=0` (untextured) because the kind-5 strip
packet's frame-source format the capture hook expects carries no TEX0 register.

So a faithful player needs: (1) the correct kind-5 material (TEX0) source —
kind-5 strips take their texture from the part's material, not the captured
packet registers; and (2) correct scale — the ~2% blob should be a full
character. Enabling kind 5 with the generic path still triggers the heap abort.
This is a dedicated decode of BuildStripMeshPacket's material/scale, a real
bounded task. The experiment was reverted; tree clean at `242d7b8`, checks pass.

### Kind-5 decode detail (2026-11-19, 11:45 CET)

I dumped the player's kind-5 mesh vertices directly
(OPENRAC_DUMP_SLY_MESH_VERTS=0xa2d9a8): they are valid character-scale
positions (e.g. `(-8.9,-20.2,80.4)`, `(-15.6,-13.8,82.3)`, local bounds roughly
+-20 x/y, z 43..116). So the capture hook reads the vertex positions correctly —
the earlier "sub-pixel local +-12" was the projected/NDC result, not the raw
data. The problem is the transform/material: with kind 5 enabled the projected
NDC is ~+-0.01 (a few pixels) and `tex0=0` (kind-5 mesh packets carry no TEX0
register in the format the capture hook expects), so the character is drawn
untextured and far too small, and the run hits the heap abort.

So kind-5 needs: (1) the correct model/view transform for BuildStripMeshPacket
geometry (the generic kind-0/6 mvp is wrong for it), and (2) the correct
material/texture source. Both are a dedicated decode path for the kind-5
packet format — a bounded but real task. The experiment was reverted; tree
clean at `44b0b27`, checks pass.

### Why the player character is invisible: kind-5 mesh format (2026-11-19, 11:00 CET)

I found the concrete reason the player's on-screen character never appears.
The player's `textureObject` (0x1876610) has 30 meshes, all with source mesh
`0x00a2d9a8` and `kind=5`. `submit_model_part` and `sly1_native_capture_model_mesh`
both only accept kinds 0 and 6, so kind-5 meshes are neither captured nor
submitted — the character contributes no geometry to the renderer at all.

I tested extending both filters to all strip kinds (1,4,5,6,7,8,9,10). The
player's 30 meshes (104 vertices each) were then captured and submitted, but
their projected bounds were local +-12 units / NDC ~-0.02..0.006 — a sub-pixel
patch near screen center, not a character. That means the kind-5 mesh uses a
different vertex-packet format than kind 0/6; the capture hook reads its
VertexRefs at the wrong offsets and produces invalid, tiny geometry. Enabling
it also made the run hit the heap-corruption abort (`malloc(): unaligned tcache
chunk detected`). The captured frame was unchanged (no character).

So a faithful player character needs the kind-5 (BuildStripMeshPacket) mesh
format decoded correctly in `sly1_native_capture_model_mesh` — a distinct,
bounded task that requires understanding that packet layout. The experiment was
reverted; tree clean at `aeddc15`, checks pass.

### Validated fixes now correct-by-default (2026-11-19, 10:00 CET)

I made the validated fixes default behaviour (no env flags needed):
- **Default level load**: `sly1_native_boot_level_key_for_sdl()` now returns
  0x0100 when no env var is set (the retail Proven QueueWorldLoad path), and
  the stage-2 hook always fires the force boot. `OPENRAC_NO_DEFAULT_LEVEL`
  restores the Splash-only boot; OPENRAC_DEFAULT_LEVEL/OPENRAC_BOOT_LEVEL still
  override the key.
- **Area mask**: default 0x1 when OPENRAC_NO_DEFAULT_LEVEL is not set;
  OPENRAC_FIX_AREA_MASK overrides.
- **Placeholder meshes**: skipped by default; OPENRAC_SHOW_PLACEHOLDER_MESH
  restores the old magenta behaviour.

Verified over 3 hidden runs with NO env flags: level loads deterministically
(cd_reads 6, sectors 2473, world 0x88d5b0), no crash, and frames render the
detailed textured terrain without the magenta fan. The windowed run with input
reached gameplay only intermittently (one run stalled at world=0, frame 58) —
an unstable level-load timing issue that remains. The default frame is still
not a recognizable level (no character silhouette/HUD). A Debug build with
line tables/frame pointers was created at build/port/wave55-sdl32-debug but
did not reproduce the abort in short runs. Checks pass.

### Player model IS present; cull is camera-frustum (2026-11-19, 09:15 CET)

I corrected the "player has no model" assumption. `g_player` (0x016737e0) is
the TurningCollider; its character model is on `textureObject` at +0x243C =
`0x01876610`, which has `drawPartCount=1` and valid `drawParts=0x01877af0`
(class 0x61). That object DOES reach `QueuePlacedObjectDraw` every frame. So a
player model part is submitted — it is not missing.

I also refined the dominant cull cause. The class-4 owner's parts carry
`mask=0xfffffff` and the camera `views=0xfffffff`, so the area-mask test
`(st->mask & views) != views` PASSES them. The `[native model cull]` trace
shows the actual rejection is the **camera plane test**
`Vu0::PlaneSigns(...) ^ 0xF0` (point_graph.cpp:216-219): parts at positions like
`(5700,-26736,454)` with radii ~1000-2500 are outside the camera planes with
`signs=0x80/0xf0/0x90/...`. The area-mask override that revealed terrain helps
a DIFFERENT subset (parts with smaller masks); it does not fix the owner's
frustum-culled parts. The class-4 owner is a large distributed collider (parts
spread over ±20000 units), and its near-player parts are frustum-culled because
the camera looks at a distant region.

Together: the near-player character model exists (textureObject, 1 part) and
the level owner's parts are mostly frustum-culled. The abstract frame is a
combination of mis-framed camera relative to the distributed level geometry and
wrong textures (placeholders). Faithful fixes need the retail camera targeting
and value-tree/area setup; no code changed this turn, checks pass.

### Default level-load wired via proven path (2026-11-19, 08:30 CET)

I wired a default level-load trigger using the PROVEN retail QueueWorldLoad
path (not the boot-fade redirect, which crashed deterministically 3/3 —
fading straight to the level entry at boot with g_currentWorld==0 destabilises
startup). `OPENRAC_DEFAULT_LEVEL=<key>` now feeds the same existing
`sly1_native_boot_level_key_for_sdl()` as the legacy OPENRAC_BOOT_LEVEL probe,
and the stage-2 frame hook fires `sly1_native_force_level_boot()` when either
env var is set. Verified (`/tmp/sly-def2-20261119/`, `/tmp/sly-def-combo-20261119/`):
with `OPENRAC_DEFAULT_LEVEL=0x100` and no probe flag, the level resource loads
(cd_reads 6, sectors 2473), world becomes `0x88d5b0`, and with windowed
Yes/Resume input the state reaches `ui_state=3, pause_open=0` (gameplay).

Combined with the opt-in area-mask (0x1) and placeholder-skip fixes, the captured
gameplay frame shows the detailed textured terrain (gray cliff/rock) with
yellow placeholder regions where textures are missing — still NO recognizable
Sly level, character, or HUD. The boot-fade redirect experiment was reverted
(crashed); only the proven hook is wired. Checks pass, default (no env) path
unchanged.

### Value-tree source traced (2026-11-19, 07:30 CET)

I traced the area-mask sentinel to its source. `UpdateCameraLocation`
(camera.cpp:897) calls `LookupValueTreeLeaf(g->valueListObject, &in, &out)` and
only updates `areaMask` when `out != 0`. On the loaded world
`0x88d5b0`:
- `valueListObject = 0x00a806b0`, `data38 = 0x00a80700`, count 88 nodes,
  6 values `[0x11,0x3a,0x0c,0x2e,0x13,0x3a]` — the value tree IS loaded.
- Calling the retail `func_001EEBB0` at the camera position, the player
  position, and a coarse ±12000 grid returned **0 everywhere** — so `out==0`,
  `areaMask` stays at the reset sentinel `0x0FFFFFFF`, and the cull at
  `QueueModelPartDraws` (point_graph.cpp:211) discards 1923/1962 parts.
- The first tree node at `0xa80700` is a valid `LinkedItem`:
  normal `(0,-0,1)`, offset `0x45aaac76` (~1361), links `0xa80720` and
  `0x80000000` (a leaf with mask value 0).

So the tree data is structurally present but its lookups yield area mask 0 —
either the tree was built for a different coordinate frame/level, or the
leaf-mask values are all zero for this build's resource. The retail game, given
this data, would also keep the sentinel; the area-mask override that reveals
the level is therefore compensating for a value-tree/resource mismatch that is
deeper than a simple "tree not loaded". A faithful fix requires identifying why
this level's value tree yields no area (asset/resource mismatch), which needs
the retail level-stream reference to compare against.

All probes were opt-in and reverted; tree clean at `baf915d`, checks pass.

### Parallel investigation + area-mask root cause confirmed (2026-11-19, 06:30 CET)

Four parallel subagents investigated the remaining gaps. Integrated findings:

1. **Render-list activation (decisive).** The class-4 owner IS populated with
   1,962 parts and walked every frame — the "no owner / 0/1/6 count" story was
   from older waves. The cause of the sparse render is `cam->areaMask =
   0x0FFFFFFF` (the "no value tree" sentinel, `LookupValueTreeLeaf` /
   `QueryValueListMask` in warp_menu.cpp). `QueueModelPartDraws`
   (`point_graph.cpp:211`, `(st->mask & views) != views`) culls **1,923 of 1,962**
   parts (planes cull 33; only 6 queued). The "16 meshes" was a logging cap
   (`main.cpp:1122`), not a real count — ~135 submissions occur.
   The player is a separate, genuine absence: `g_player.drawPartCount=0`.
2. **Colour/texture.** The magenta fan is the host's magenta/black placeholder
   checkerboard (texture_pool.cpp:96-105), for two rasters (TBP 0x1480/0x1880)
   never uploaded; `u_textured` stays 1 and modulates magenta in. Vertex colours
   are already 0-1 floats and the shader's `*255` is correct — no scale bug.
   CLUT handling works for the 6 real paletted textures.
3. **Heap corruption.** Reproduced (`malloc(): unaligned tcache chunk detected`
   / `free(): double free detected in tcache 2`) with an interposer confirming a
   real double-free in mmap'd worker-thread arenas. The strongest suspect
   (vector copy outside mutex) was DISPROVEN — both accesses hold the lock.
   The VIF/GS writer helpers (ReserveVifUnpack/CopyWordsToWriter) have no `end`
   check and can overrun guest packet regions (not glibc heap). Exact free line
   unresolved (release binary lacks line info).
4. **Default flow.** The retail boot loads Splash via
   `StartObjectFade(&g_sessionFadeKey,-1,0)` (game_progress.cpp:1355). All
   functions for Splash->title->New Game->level are linked (none stubbed); the
   gap is the trigger, not missing code. Most faithful default-load fix:
   redirect that boot fade to the 0x0100 level entry.

**Verified fixes applied (both opt-in, off by default):**
- `OPENRAC_FIX_AREA_MASK=<hex>` writes the camera's areaMask each frame. With
  `0x1`/`0x3`, the culled level geometry appears: captured frames
  (`/tmp/sly-area-mask-0x1/first.png`) show a detailed GRAY TEXTURED environment
  (rocky/cliff terrain with texture detail) instead of the blank abstract sky —
  the area-mask culling was genuinely hiding the level. `0x0` (all parts) crashes
  (un-culling all 1,962 overflows the SPR/deferred queue).
- `OPENRAC_SKIP_PLACEHOLDER_MESH=1` skips placeholder-textured meshes, removing
  the magenta fan. Combined (`/tmp/sly-combo-0x1/first.png`) shows the detailed
  world alone.

**Still not a recognizable level:** no character, HUD, or coherent level layout;
the revealed geometry is displaced gray terrain (textures render grayscale,
placement/orientation off). The player's model parts are genuinely absent
(drawPartCount=0). Making a playable frame still needs: correct value-tree area
mask (or faithful area assignment), correct texture/fade reproduction, and
player model population — substantial game-logic work. Checks pass.

### Meshes are from the correct world, but only 16 are submitted (2026-11-19, 05:30 CET)

I confirmed in the stable gameplay run (`/tmp/sly-meshworld-20261119/`) that the
rendered meshes come from the **loaded level world** `0x88d5b0` (all
`native sly world queued` lines name that world; it matches `g_currentWorld`).
So the renderer is not drawing stale Splash-world data. However only **16**
meshes are queued (`draws=16`), and their bounds are the distant background
geometry plus a small far patch — none at the player's position. The level's
near-player objects simply are not in the render list that reaches
`DrawModelPart` (consistent with the earlier one-object render-list trace and
drawPartCount=0 on the player). That is the concrete remaining gap for a
recognizable level: the game's active/render list is not populated with the
play-area objects. Resolving it needs the object-activation/render-list logic
that the port has not implemented — a substantial game-logic task, not a
renderer tweak.

No code changed this turn; checks pass.

### Correction: camera DOES track the player (2026-11-19, 05:00 CET)

I instrumented g_camera (class 0x6D) and g_player at frame 100 in the stable
windowed gameplay run (`/tmp/sly-cam3-20261119/`):
- camera position (cam+0x40): `(2269.6, -21242.7, 742.6)`
- player position (player+0x100): `(2190.9, -21603.0, -506.2)`
- delta `(78.7, 360.2, 1248.8)`, distance ~1302 units.

So the camera is **not** far from the player — it tracks it at a normal ~1300
unit game-world distance. My earlier "camera far from level" conclusion was
wrong: the view_projection translation is a matrix component, not the camera's
world position. The player is in view.

The real gap is therefore the submitted **mesh set**: the bounds trace shows
large background geometry (local +-50000) and a small 58-vertex patch at local
(-566,-25281,~8..324) ~2800 units from the player, but no level/character model
at the player's own position — consistent with the earlier finding that the
player has drawPartCount=0 and no populated model owner reaches the renderer.
The magenta fan is the producer/untextured path drawing far geometry. That is
the remaining frontier: the near-player model is never submitted to the
renderer, so there is nothing to draw at the play area.

No code changed this turn (camera trace was opt-in and reverted).
Checksum: checks pass.

### Why the gameplay frame is abstract: camera far from level (2026-11-19, 04:15 CET)

I checked the submitted meshes with the loaded level in gameplay
(`/tmp/sly-meshdbg-20261119/`):
- The large meshes are still background geometry: local coords ±50000, NDC
  `-2.67..4.10` / `-56..0.50`, only ~25-50 of 68/106 vertices inside the clip.
  These produce the thin yellow strips at the horizon.
- The small near meshes (58 vertices, 3 passes) project to NDC ~`-0.048,-0.014`
  — a tiny spot near screen center (the tiny object in the captured frame).
- 8 distinct uploaded tex0 values on the meshes.

So even in `ui_state=3`, the camera view (translation ~`4005,390,10890`) looks
at the level from very far away; the playable geometry occupies a tiny patch.
The big magenta radial fan is the producer/untextured geometry path, not a real
textured level surface. Two things remain for a recognizable frame: the camera
must be positioned at the play area (it does not follow the player on this
path), and the world-mesh colours/textures must be correct. These are renderer
and camera-state gaps, not a game-state problem any more.

No code changed this turn. Checks pass.

### Input advances the loaded level to gameplay ui_state=3 (2026-11-19, 03:45 CET)

Following the alignment fix, I drove the loaded level through its menus with
real windowed input (`--trace` keeps the run stable):
- Page 7 is `g_pauseMenuPages[7]` = "No Sly Cooper Save File ... Do you want to
  create a Sly Cooper Save File?" (a 2-item Yes/No prompt). Up+Cross selects Yes
  and advances it. (`OPENRAC_TEST_PRESS_CROSS_AT_FRAMES` alone only sends Cross,
  which keeps the default No, so windowed Up+Cross was needed.)
- The state sequence (`/tmp/sly-resume-20261119/run.log`) is
  `ui_state 0 -> 3 (page 7, save-file prompt) -> 6 (transition) -> 3 (page 0,
  gameplay)` with `pause_open=0`, world `0x88d5b0`, frames climbing past 297.
  So the game is now in the gameplay state with the level loaded.

**But the rendered frame is still abstract** (`/tmp/sly-resume-20261119/`):
gray sky, two thin yellow strips at the horizon and a magenta radial fan below,
with a tiny object near the horizon — no recognizable Sly level, character or
HUD. So the game logic reaches gameplay, but the world-mesh render path draws
the loaded level's geometry with wrong colours/textures (the magenta fan looks
like a placeholder texture). That is the remaining gap for a visible level.

The intermittent heap-corruption abort (`malloc(): unaligned tcache chunk`,
`free(): double free detected in tcache 2`) still occurs on some runs, usually
with input or without `--trace`; its stack runs through the world-mesh submit /
packet-writer path. No code changed this turn (windowed input runs only).

### Alignment fault fixed: game thread survives, level renders (2026-11-19, 03:00 CET)

I diagnosed the `func_001278A8` (`ComputeObjectMotionInFrame`) fault as a
16-byte-alignment (#GP) fault, not a bad pointer: the crash was `movaps %xmm1,
(%eax)` on the final `*velSum = V` / `*spinSum = W` writes, where the retail
caller (an ASM-translated path) passes a `Vec4*` that is 4-byte- but not
16-byte-aligned (`0xd85a3ca4`; fault address reported 0, esp `0xd85a3b60`).
Instrumenting the entry showed valid args (velSum `0xd85a3ca4`, chain depth 1,
not an overflow) — the pointer was simply misaligned. I replaced the two final
aggregate writes in staged `placed_object.cpp` with `__builtin_memcpy`
(unaligned-safe), leaving the matched source untouched.

Verified (`/tmp/sly-align-20261119/`, `/tmp/sly-verify2-20261119/`): with
`--trace`, the forced-level path now runs with **no fault** — the game thread
survives (`game_frames` climbs past 90), `g_currentWorld = 0x88d5b0` (the loaded
level), and frames render (424705 non-black pixels). The captured scene is a
magenta/purple radial/abstract graphic with a small object near center —
**not a recognizable Sly level**; the game sits at `ui_state=5,
pause_open=1, pause_page=7` (a menu/load page). The camera view is now in the
level (translations ~`4005,390,10890`, vs the old Splash `~1688,17,5042`) and
drifts slightly frame to frame.

Intermittent issue: without `--trace`, and on longer/windowed runs with input,
the process still aborts with heap corruption (`malloc(): unaligned tcache
chunk detected` / `free(): double free detected in tcache 2`). The abort stack
runs through the world-mesh submit / render path
(`openrac_native_sly_world_mesh_submit`, `sly1_native_submit_model_part`,
`func_00166690`, `func_00126270`, `func_001EE668`/`CopyWordsToWriter`) — likely
a fixed packet buffer overflow with the larger level geometry. That is the new
frontier. Instrumentation was opt-in and reverted; checks pass, no fields forced.

### Post-load player arg swap: crash advances (2026-11-19, 02:15 CET)

After the world rebuild completes, the placed player's control path faults at
`func_001C49E8` (`ReadTurningColliderStickHeading`) reading `pad->stickMagnitude`
from a bad pointer. I instrumented `ControlPlayer` (`func_00173888`) and found
its args swapped on this path: `pad_in = 0x3d088889` (a float ~0.033 = dt) and
`dt_in = 0x08727340` bits = `D_00262D38` (the pad global's host-mapped address).
The retail ASM caller passes `(self, dt, pad)` while the decomp declares
`(self, pad, dt)`. I added a staging-only entry shim in `ControlPlayer` that
detects the swap (pad bits not a mapped pointer, dt bits mapped as guest or host
address) and reinterprets the two via local aliases, so the decomp body sees the
intended values; the normal path (valid args) is untouched.

Verified: the fault advances from `func_001C49E8` (0x0816a457) to
`func_001278A8` (`ComputeObjectMotionInFrame`, 0x0810556a) — the swap works and
player control progresses. Default path still clean, checks pass. Each fix
advances the crash deeper into post-load play; no playable frame yet. Captures:
`/tmp/sly-shim2-20261118/`. No fields forced.

### Native varargs fix: level load passes stages 6/7 (2026-11-19, 01:15 CET)

I diagnosed the crash at `func_00130C58` (`FindEarliestTimeWithinCurveLimits`) as
a PS2-EE-vs-i386 varargs ABI mismatch: the decomp body walks EE 8-byte vararg
slots (`__builtin_next_arg(n) - 56`, `(ap += 8) - 8`), so on native i386 it read
a garbage curve pointer. I added a `curve_segment.cpp` branch in
`compile_decomp_host32.py` that rebuilds that walk with
`__builtin_va_list`/`va_arg` (curve pointer + double limit pairs, result
pointer), leaving the matched decompilation source untouched.

Verified: both the normal and forced level loads now pass `LoadWorld` stages
6 **and** 7 (`CloseBufferedStream`) with no fault at `func_00130C58` — the
world rebuild from the stream completes. The process still faults later in
post-load player control: fault eip `0x0816a457` =
`func_001C49E8` (`ReadTurningColliderStickHeading`, ASM-only) via
`func_00173888` (Player) — a bad turning-collider reference while the placed
player's controller runs. That is the new frontier. Captures:
`/tmp/sly-wlstage7-20261118/`, `/tmp/sly-wlstage8-20261118/`. Checks pass; no
fields forced.

### ASM-only trap replaced; level load advances to object setup (2026-11-19, 00:30 CET)

I made hostgen emit a real C body for the ASM-only `func_001919F8`
(MeasurePointGraphEdges) by replacing its `ASM_FUNC(func_001919F8);` line with a
port no-op `void func_001919F8(void*)` in the staged decomp C
(`compile_decomp_host32.py`), leaving the matched source untouched. Verified:
`missing_functions.S` no longer lists the symbol; the forced-level load no
longer hits the trap and passes `LoadWorld` stage 6/7 on the first load.

The forced load still faults later, now in object/property setup: fault eip
`0x080a2bfc` = `func_00130C58` (`FindEarliestTimeWithinCurveLimits`), with a
stack through `func_001837E0` / `func_00182FC8` / `func_00159F48` /
`func_0015A198` — i.e. bad curve data while constructing level objects from the
stream. That is the new frontier: the level resource is loaded and parsed into
object setup, but a curve-limit lookup dereferences bad data. Default path is
unaffected (no fault/critical). Captures: `/tmp/sly-wlstage5-20261118/`,
`/tmp/sly-wlstage6-20261118/`. Checks pass. No fields forced.

### Level load stalls at func_001919F8 (MeasurePointGraphEdges) trap (2026-11-18, 23:45 CET)

I added opt-in stage markers (`OPENRAC_TRACE_WORLD_LOAD`) to `RunPendingWorldLoad`
in the staged decomp and traced the forced level load: it reaches stage 6
(`g_currentWorld->desc->m0A(g_currentWorld, &sub)` = `LoadWorld` /
`func_001DCEA0`) and does not reach stage 7 (`CloseBufferedStream`). Inside
`LoadWorld` the log ends with `missing compiled function at 0x001919f8`, called
from `func_0011ECB8` (object-record reader) — that is
`func_001919F8` = `MeasurePointGraphEdges` (`point_graph.cpp:1228` marks it
`ASM_FUNC`), which hostgen emits as a trap. The trap is `noreturn`, so it kills
the game thread — the reason the load stalls at `game_frames=1/world=0`.

`MeasurePointGraphEdges` measures edge lengths for later point-graph pathfinding
and is not needed for world loading/rendering; the archived wave build treated
it as a logged no-op (`stubs.c` returned 0). I attempted a port-only no-op
backfill, but hostgen still generates the trap for this ASM-only symbol: adding
it to `host_functions` made hostgen exclude the candidate (no C definition to
override), and a `backfills.tsv` entry alone did not replace the trap. Making
hostgen use a C body for this ASM_FUNC needs a small tooling change (a way to
substitute an ASM-only symbol's definition), which is the concrete next step.

All backfill/override experiments were reverted; only the opt-in stage markers
remain. Tree clean at `ae5ee9d` plus these markers, checks pass. Captures:
`/tmp/sly-wlstage*-20261118/`. No fields forced.

### Opt-in SDL forced-level boot now reads the level (2026-11-18, 22:45 CET)

I closed the "forced-level was a no-op" gap: I added an opt-in boot-level hook
to the SDL build:
- `compile_decomp_host32.py` exposes two host functions to the staged decomp and
  guards two null derefs in `InitCommentaryPromptElement` (`g_currentWorld == 0`
  and `commentaryRecord == 0`) that crashed when the level load runs outside the
  normal title flow.
- `native_host32/main.cpp` implements `sly1_native_boot_level_key_for_sdl`
  (`OPENRAC_BOOT_LEVEL`), `sly1_keyed_entries_for_sdl` (catalog `D_00247AF0`), and
  a one-shot `sly1_native_force_level_boot` called from the game-thread frame
  hook, which calls the retail `QueueWorldLoad` (`func_001E4E80`) with the
  catalog entry whose `+0x20` word matches the key.

Result (`/tmp/sly-forceboot4-20261118/`): the hook finds level entry 3 and the
level resource is now actually read (cd_reads 6, sectors 2473 vs 1/74 before),
with no crash after the caption guards. But after the load the game thread is
stuck at `game_frames=1`, `world=0`, `entry_returned=0` with a `[native critical]
owner=0` watchdog — the level load does not complete/rebuild the world. So the
level bytes are now loaded, but world construction from them stalls. This is a
real milestone (level data loaded in SDL) and the frontier moves to why
`RunPendingWorldLoad` leaves `g_currentWorld == 0`. All changes are opt-in (`env
OPENRAC_BOOT_LEVEL`) with off-by-default guards; the default path is unaffected
(no crash, no forced boot). Checks pass (0 problems, 6 unit tests).

### Correction: forced-level probe was not active in SDL builds (2026-11-18, 21:45 CET)

I traced `sly1_host_cd_read` and found only **one** CD read in the whole run:
sector `0x0c8494` (820372, the Splash resource), 74 sectors, to `0x002c3b00`.
The level resource (sector 867214) is **never** read. Root cause: the forced-level
hook `sly1_native_boot_level_key()` lives in the port backfill
`func_001E4EA8.c`, but the SDL build links the **decomp C** `func_001E4EA8`
(mangled `_Z13func_001E4EA8P16WorldLoadRequest` at `0x080ebb40`), which has no
boot-level shortcut. `game_sly1_native_boot_level_key()` is only in the non-SDL
`port/sly1/main.cpp`. So `OPENRAC_BOOT_LEVEL=0x0100` was a **no-op** in every SDL
test — all my "forced-level" conclusions were actually the normal Splash path.
This also explains why the class-4 object's stream had zeros: no level was loaded.

To actually force-load a level in the SDL build, the boot-level shortcut must be
port-ed into the SDL `func_001E4EA8` path (or `sly1_native_boot_level_key` defined
and the backfill selected) — a concrete follow-up. It does not change the normal
path's conclusion: the game never reaches a title/level load on its own because
the title/movie flow is unimplemented. All instrumentation opt-in and reverted;
tree clean at `0904912` plus earlier opt-in hooks, checks pass. Capture:
`/tmp/sly-cdread-20261118/`. No fields forced.

### Root cause: level stream data at count cursor is empty (2026-11-18, 21:00 CET)

I closed the object-creation question and traced to the actual root cause:
- A class histogram of `CreateTypedRecord` during the forced-level load shows
  class 4 **is** created (once), at `0x008476b0`. So the level model object is
  created — the earlier "object never created" hypothesis was wrong.
- That class-4 object **is** passed to `ReadPlacedObjectModel` (it was owner
  `0x008476b0` at the count-0 read, cursor `0x7000158e`). Entry→count cursor
  delta is 6 bytes (correct field reads).
- I dumped the raw stream data at the count cursor (`0x7000158c`, scratchpad is
  direct-mapped): the halfwords are `0x0000` at the count position (zeros), with
  unrelated data around. The retail stream at this point should hold the part
  count (1,962 = `0x07A2` in the old wave); here it is empty.

So the definitive root cause is: **the level resource bytes are not present at
the expected stream cursor when the class-4 model is read** — the disc/resource
loader positions or fills the stream incorrectly (or the level resource range
is not the one the reader expects). The reader and object creation are correct;
the data is missing. Fixing this is upstream in the resource/disc loader and
requires the retail level-stream reference to know the correct sector/cursor.
All instrumentation was opt-in and reverted; tree clean at `0904912` plus
earlier opt-in hooks, checks pass. Captures: `/tmp/sly-createhist2-20261118/`,
`/tmp/sly-c4-20261118/`, `/tmp/sly-cbytes2-20261118/`. No fields forced.

### Reader-entry cursor comparison: object is never the level model (2026-11-18, 20:15 CET)

I logged stream cursor + remaining at entry to `ReadPlacedObjectModel` and the
count/cursor at the count read, in the forced-level build:
- entry cursor e.g. `0x70001588` (remaining `0xa78`), count cursor `0x7000158e`
  — a delta of exactly **6 bytes**, the expected three U8 reads (`a`, `b`,
  `nids`) before `count`. Entry→count deltas are 6 bytes across all samples.
  So the reader field sequence consumes the correct bytes; the counts (0/1/6)
  are the actual values in those streams.
- Owner objects at reader entry are all at `0x0084xxxx..0x0085xxxx` (15 distinct
  small placed objects), never a class-4 level model object.

So the divergence vs the old wave's count 1,962 is not reader positioning or
field offsets: the current build **never passes the level model object to
`ReadPlacedObjectModel`**. The object that would carry 1,962 parts either is not
created or is not parsed through this path in the current build. That is further
upstream (level object-record creation / which objects get a model read) and is
the real frontier. All instrumentation was opt-in and reverted; tree clean at
`0904912` plus earlier opt-in hooks, checks pass. Captures:
`/tmp/sly-entry-20261118/`, `/tmp/sly-entry2-20261118/`. No fields forced.

### ASM vs decomp reader comparison: identical field reads (2026-11-18, 19:30 CET)

I compared the current decomp `ReadPlacedObjectModel` against the old wave's
exact ASM translation of `func_00162890`
(`build/port/canonical-55d39f28/hostgen/us/asm_7.c:1914`), the build that saw
count 1,962. They are structurally identical:
- ASM reads `a`, `b`, `nids` via `func_00137B90` (ReadBufferedU8), then `nids`
  ids via `func_00137D10` (S16), then `nweights` (U8), weights bytes, then
  `count` via `func_00137BE0` (ReadBufferedU16) — and stores count at `self+12`
  (ModelRecord::count, object +0x238).
- Decomp (`placed_object_model.cpp:455`) reads the same fields with the same
  functions (`ReadBufferedU8/S16/U16`) in the same order, storing count at the
  same offset.
- The old wave's *prep* decomp source (`file_15F678.c:3084`) is also identical.

So the reader code is not the divergence. Since the reader is identical but the
observed count is 0/1/6 now vs 1,962 in the old wave, the difference is the
**stream data passed to it**: the current build feeds a different or
differently-positioned level stream into `ReadPlacedObjectModel`. That is
upstream in the resource/disc loader (sector ranges, stream cursor at
`ReadPlacedObjectModel` entry, object-record layout), not in the model reader
or `BuildTexturePackets`. The next concrete step is to log the stream cursor
and remaining bytes at *entry* to `ReadPlacedObjectModel` in both builds and
compare — not to change reader field offsets.

This is diagnostic only; instrumentation was opt-in and reverted, tree clean at
`0904912` plus earlier opt-in hooks, checks pass. No fields forced.

### Decisive: model count read as 0/1/6, never 1,962 (2026-11-18, 18:45 CET)

I instrumented `ReadPlacedObjectModel` (`func_00162890`) directly at the
`self->count = ReadBufferedU16(stream)` line (injected via compile script, since
the asm trace_calls don't fire for decomp C), logging the count and reader
cursor. `ModelRecord::count` at +0x0C of the record (object +0x238) is exactly
what the render path reads as `drawPartCount`. Results:
- normal post-Cross: 64 reads, counts almost all **1** (a few 0 and 6), e.g.
  `model count 0x78dc0000` (count 0, cursor `0x7000158e`, remaining 0xa72),
  `0x811c0006` (count 6, cursor `0x70001629`).
- forced level `0x0100`: **max count 6** across all reads — never 1,962.

So the current decomp `ReadPlacedObjectModel` reads tiny part counts from the
level stream; it never produces the 1,962-part model the old exact-ASM reader
saw (old note: top count 1,962, failure later at part 1,093 cursor `0x7000011a`,
`nstrips=0xFF02`). The divergence is a stream-layout / field-offset difference
between the decomp `ModelRecord` struct and the retail reader, not a missing
`BuildTexturePackets` write: `drawPartCount` is populated from the count the
reader extracts, and that count is wrong (0/1/6) in this build.

To restore a populated model owner, the next concrete step is to compare the
decomp `ModelRecord`/`ReadPlacedObjectModel` field reads against the retail ASM
offsets around the count field — specifically why the reader lands at cursor
`0x7000158e` reading count 0 instead of the retail path's count 1,962. All
instrumentation was opt-in and reverted; tree clean at `0904912` plus earlier
opt-in hooks, checks pass. Captures: `/tmp/sly-modelcount*-20261118/`,
`/tmp/sly-cursor-20261118/`. No fields forced.

### Old-wave launcher re-run: owner evidence was loader-only (2026-11-18, 18:00 CET)

I ran the archived old-wave launcher (`canonical-55d39f28/sly1_native`) directly
with `OPENRAC_BOOT_LEVEL=0x0100` to check whether the build that reported the
1,962-part owner ever rendered a recognizable level. It produced only repeated
`native GIF DMA transfer ... bytes=144` lines and **zero** drawing evidence
(no native vertices, draws, triangles, or frame/present output). The 1,962-part
owner was a loader-side observation from a bounded trace, not a rendered frame;
there is no evidence any wave actually displayed that model as a level.

This reframes the whole "restore the owner" line: even the wave that had it
never demonstrated a visible, controllable level. The current SDL build's
textured sub-scene is the most that has been rendered. No code changed.

### Old-wave report comparison (2026-11-18, 17:30 CET)

I compared the archived old-wave build (`build/port/canonical-55d39f28/`) with
the current build at the generated-source level:
- `resource_object_common.c` differs: the old wave used a gaddr-based native
  backfill (`game_sly1_discard`, `game_trace_common_reader`), the current a
  host-pointer backfill. Neither writes `+0x238` drawParts directly.
- Old-wave `hostgen/us/report.json`: `func_00162890` was an exact ASM selection
  (call graph of retail readers `func_00137A60/.../func_00137F08`, no port
  `sly1_native_*` helpers), while `func_0011E580` used the port object factory
  (`sly1_native_call_constructor`, `sly1_native_trace_font`). The current build
  uses matched decomp C for `func_00162890`
  (`ReadPlacedObjectModel(ModelRecord*, void*, PlacedObject*)`).
- So the old 1,962-part owner was produced by exact retail ASM for the model
  reader plus the port object factory; the current build swaps in decomp C for
  the model reader. `TextureRenderObject::drawParts` (+0x238) is set downstream
  by `BuildTexturePackets`/range records, not by either reader.

Pinpointing which specific change removed the owner needs a runtime trace of the
old launcher (the archived `canonical-55d39f28/sly1_native` binary) with the
current model-owner probe, which is a separate experiment. No code changed.

### Loader comparison: where drawParts population diverged (2026-11-18, 17:00 CET)

I compared the current model-record loader against the older wave that produced
the 1,962-part owner, to find where drawParts population was lost:
- `func_00162890` = `ReadPlacedObjectModel` (`placed_object_model.cpp:455`). The
  current build uses the **matched decomp C** (symbol
  `func_00162890(ModelRecord*, void*, PlacedObject*)`), not the port partial
  reader. The old partial reader in `resource_object_common.c` is behind
  `#ifndef SLY1_RETAIL_ASM_FUNC_00162890` and is therefore excluded. So the old
  `nstrips=0xFF02` stream-misalignment / heap-exhaustion failure (PLAYABLE_TODO
  "Forced-level model-reader failure") is from that partial reader and does not
  apply to the current decomp-based reader.
- `TextureRenderObject::drawPartCount` / `drawParts` (+0x238/+0x23C) are set by
  `BuildTexturePackets` (`func_00152E48`, `pooled_object.cpp:2407`) from the
  range record — not by `ReadPlacedObjectModel`. Neither the decomp nor the port
  hand code writes +0x238 directly; it comes from the retail path.

So the older wave's 1,962-part owner was produced by the older mix of the port
partial reader + exact ASM, while the current build's decomp `ReadPlacedObjectModel`
takes a different path. The divergence is at the range-record / texture-packet
loader (`func_00152E48` and the object-record reader), not in the strip parser.
Pinpointing the exact lost step needs a side-by-side of the generated host
reports or staged sources for `func_00152E48` and the object-record reader
between the old wave build and now — a focused but separate comparison.

This is diagnostic only; no code changed, tree clean at `18148ff`, checks pass.
No fields forced.

### Definitive: no class-4 model owner in current builds (2026-11-18, 16:30 CET)

I implemented the requested descriptor-validated full-RAM scan safely: object
`desc` fields are host pointers, and class descriptors live in host
`.data.rel.ro` (`0x0825b000..0x082e3000`), so I restricted `desc` to that
mapped range before reading `+4` (class id) and `+0xC` (size), requiring class
`0x04` and size `0x3A0` before reading the object's `drawPartCount` (+0x238)
and `drawParts` (+0x23C). I also wired the retail `SetPlacedObjectSpecialFlag`
(`func_0012B550`, `_Z13func_0012B550P12PlacedObjecti`) to clear flag bit 32 from
the game-thread frame-stage hook (the context proven safe for retail calls).

Result on the forced-level path (`OPENRAC_BOOT_LEVEL=0x0100`): the scan runs to
completion without a fault but finds **zero** class-4 objects with a populated
parts array. Earlier looser descriptor ranges faulted (unmapped pages); the
validated range does not. So the README's "class-4 owner at 0xa811f0 with 1,962
parts" belongs to an older build/wave and is **not present** in the current
build's forced-level path. There is no populated model owner to unhide or route
into the renderer, on either the normal or forced-level path. The hidden-flag
mechanism is real (retail clears bit 32 to reveal objects), but it has no object
to act on here.

All experimental code reverted, tree clean at `0904912` plus earlier opt-in
hooks, checks pass (0 problems, 6 unit tests). Captures:
`/tmp/sly-unhide5..8-20261118/`. No field forced.

### Forced-level model owner: derived cause and scan limit (2026-11-18, 15:40 CET)

I followed the forced-level (`OPENRAC_BOOT_LEVEL=0x0100`) path to understand why
its populated class-4 owner's draw callbacks never fire. The authoritative
note in `RESTART_CHECKPOINT.md:824` derives the cause: the owner's flags are
`0x2115ffff00`, so flag bit 32 (`0x100000000`) is set, and
`ApplyPlacedObjectTransform` returns immediately
(`placed_object.cpp:1984`, `flags & (0x8000 << 17)`). Retail clears that bit
with `SetPlacedObjectSpecialFlag(self, 0)` during normal play; the forced probe
bypasses the reveal step, so the owner stays hidden and its
`DrawCollider`/`QueueModelPartDraws` (`0x0018f9d8`) never run. That is a real,
derived mechanism — bit 32 is the "hidden/special" flag, not a rendering bug.

With FRAME_TRACE + `--trace` on the current build, the `DrawPlacedObjectParts`
hook still shows only the single 1-part object (`0x018cedf0`, matrix null) in
world `0x870cf0`, both with and without the forced-level flag. I tried to scan
for the class-4 owner to clear its bit-32 flag and observe the draw, but:
- restricting descriptor pointers to the guest range missed them (object
  descriptors are host pointers, as established earlier);
- widening to host pointers caused an invalid read (rc=139) because not every
  value in that range is a valid descriptor.

A correct scan needs descriptor validation (class id + size `0x3A0`) before
dereferencing — a focused follow-up. All experimental code reverted, FRAME_TRACE
back to OFF, tree clean at `0904912` plus earlier opt-in hooks, checks pass.
Captures: `/tmp/sly-forced-20261118/`, `/tmp/sly-unhide*-20261118/`. No field was
forced.

### Render-list traversal trace: only one 1-part object submitted (2026-11-18, 15:00 CET)

I traced the camera/render-list traversal with the FRAME_TRACE build flag (the
guest-call `OPENRAC_TRACE_RENDER_CALLBACKS` counter sees nothing because decomp
C calls are direct, not through the guest bridge). With `--trace` (which sets
`g_startup_trace_enabled`), the existing `sly1_native_trace_draw_object` hook at
`DrawPlacedObjectParts` (`active_set_solver.cpp`) shows, at the post-Cross world
`0x870cf0`, exactly ONE object reaching the part drawer: `0x018cedf0`, kind 3,
`parts=1`, matrix pointer `0x00000000` — and all 16 sampled frames are that same
object. No populated model owner reaches `DrawPlacedObjectParts`.

I then scanned all mapped EE RAM for a class-4 object in world `0x870cf0` with a
`drawPartCount` >= 100 and a valid parts array. There are **none**. The README's
"populated class-4 owner at 0xa811f0 with 1,962 parts" was from the forced-level
probe (`OPENRAC_BOOT_LEVEL`), not the normal post-Cross path.

So on the ordinary post-Cross path the active world's render list contains no
populated character/level model to submit — there is nothing to route into the
native world-mesh renderer. The distant sub-scene is what that world actually
contains. This is why no amount of routing/capturing in the current world
produces a recognizable level: the model data simply isn't in that world on the
normal path. The forced-level path does load a populated world but still shows
the same distant sub-scene, so the prepared level model is not being drawn there
either — a separate, deeper gap in the level render path.

All diagnostics were opt-in (env/flags) and reverted; FRAME_TRACE set back to
OFF; tree clean at `0904912` plus the opt-in hooks from earlier commits. Checks
pass (0 problems, 6 unit tests). Captures: `/tmp/sly-drawobj3-20261118/`,
`/tmp/sly-owners2-20261118/`. No fields forced.

### Player draw path: no model parts (2026-11-18, 14:30 CET)

I traced why no character model is drawn. The player draws through
`QueuePlacedObjectModelParts` -> `DrawModelPart` (class 0x07 descriptor supplies
`QueuePlacedObjectModelParts`), the same path captured by
`sly1_native_submit_model_part`. But at a post-Cross frame the player object
`0x016c8ed0` has `drawPartCount = 0` and `drawParts = null` (PlacedObject +0x238
/ +0x23C), so `QueuePlacedObjectModelParts` iterates zero parts and submits
nothing. The player exists, is in view (previous note), but has no model parts
to draw.

This matches the long-standing note in `port/game/sly1-us/hand/native_c/README.md`:
a forced-level post-parse trace finds the populated class-4 owner at `0xa811f0`
with **1,962 parts**, `drawParts=0x00dc41a0`, `partStates=0x00df9c00`, but its
descriptor's `QueueModelPartDraws` (`0x0018f9d8`) and `DrawCollider`
(`0x001b93d8`) callbacks never appear in the draw trace — the populated model
object is excluded from the camera/render-list traversal. `func_00126270` is
only called for two empty class-0x51 objects. So the root cause is upstream of
mesh parsing: the render-list traversal does not include the populated model
owner (nor give the player parts), and that is where the character/level model
would be submitted. Finding why the traversal excludes these objects requires
the render-callback/render-list trace (`OPENRAC_TRACE_RENDER_CALLBACKS`), a
focused follow-up.

All diagnostics opt-in/off by default; checks pass. Capture:
`/tmp/sly-player5-20261118/`.

### Player exists, is in view, but its model is not rendered (2026-11-18, 14:00 CET)

I checked whether a player character object exists at all. `g_player`
(`D_00262E10`) is non-null at a post-Cross frame: object `0x016c8ed0`, class
**0x07**, id 0x05, world `0x00870cf0` (the active post-Cross world). Its `pos`
(Vec4 at +0x100) is `(-4373.5, 9332.9, -554.2)`. Projecting that through the
captured view-projection matrix (row-vector convention) gives clip
`(35.81, 61.3, -309.7, 448.8)` -> NDC `(0.080, 0.137, -0.690)` — **on screen**,
near center. So the camera is tracking the player and the player is in view.

The visible scene still shows only the distant background meshes (the
`0x870cf0` world-mesh submissions) and no character. Therefore the player's
character model is not going through the captured kind-0/6 world-mesh draw path
that the native renderer draws; it must use a different moby/draw path that the
port does not render. That is the concrete, final gap for a visible character:
the player object and camera are correct, but no model is drawn for the player.

This is opt-in diagnostics only (off by default); tree clean at `0904912` plus
hooks, checks pass. Capture: `/tmp/sly-player4-20261118/`.

### Why the 0x263 transition has no visible effect (2026-11-18, 13:30 CET)

I traced what reaching graph state `0x263` is supposed to do. In retail, a
walker state change calls `NotifyStateWalkerChange` -> `TriggerScriptEvent(self,
0xE, ...)` on the graph (`state_walker.cpp:919`, `base_object.cpp:617`). That
event fires only if `self->scriptScope != 0` and a handler exists.

I added an opt-in trace on `RunScriptEventHandler` for the Splash graph
(class 0x88, id 0x25F, `OPENRAC_TRACE_GRAPH_EVENT`) and confirmed **zero** script
events reach it, even after driving the walker onto state `0x263`. The graph's
`scriptScope` (offset 0x2C) is **0x00000000**. `CreateTypedRecord` sets it from
`GetScriptEntryScope(a4, world)`, which returns 0 when the script index is -1.
Logging the creation of every class-0x88 object shows only two graphs with a
non-`-1` script index (0x36 and 0x37); the Splash graph `0x25F` at `0x0084cfb0`
was created with `-1`, so its null script scope is the asset's own data, not a
loader failure.

Consequence: the Splash graph has states and walkers but no script handlers,
so reaching `0x263` fires no event action — there is nothing in that graph's
data telling it to load a level, fade, or activate objects. The level/title
transition must be driven by a different object or the game-mode logic, not by
this graph's script events. This is why the scene stays `0x870cf0` / `ui=3` after
the graph leaves its idle edge.

All hooks are opt-in and off by default. Tree clean at `0904912` plus hooks;
checks pass (0 problems, 6 unit tests). Captures: `/tmp/sly-graphevent3-20261118/`,
`/tmp/sly-scope-20261118/`, `/tmp/sly-scriptidx-20261118/`.

### Game-thread drive moves the graph off its idle self-edge (2026-11-18, 12:40 CET)

I reproduced the missing timer dispatch from the correct game-thread context:
an opt-in `sly1_native_drive_splash_notifier()` is injected into `RunMainLoop`
(right after `RunWorldFrameLists`) and called when
`OPENRAC_DRIVE_SPLASH_NOTIFIER` is set. It finds the countdown notifier created
at load (`0x00847ef0`, tracked from the CreateTypedRecord hook) and calls the
retail `CreateStateWalker` (`func_001B6290`, via its exact C++ symbol) on the
notifier's `stateGraph` (`0x25F` link, `0x0084cfb0`) with event `0x263`, storing
the result as the notifier's `host` — exactly what retail
`SetStateNotifierState(state 6)` does when `host==0`. No field is fabricated;
only the retail function is invoked.

Verified: the created walker's `current` is state index **3**, and the graph's
four state keys are `0x260, 0x262, 0x261, 0x263` — so index 3 is key **`0x263`**.
The graph's walker is therefore moved off its idle self-edge (index 2 / `0x261`)
onto the `0x263` transition state. Calling this from the trace hook segfaulted;
from `RunMainLoop` on the game thread it does not. Direct calls via
`resolve_native` hit the wrong address, which explained the earlier crash.

The visible scene still does not change: after the graph reaches `0x263`, the
world/ui state remains `0x870cf0` / `ui=3` with the same distant sub-scene and
no HUD or character. So the graph transition is necessary but not sufficient
for a recognizable, controllable level — the script event attached to `0x263`
does not (in this port) produce a playable level transition. Opt-in and off by
default; tree clean at `0904912` plus the hooks; checks pass. Captures:
`/tmp/sly-walker3-20261118/`, `/tmp/sly-gamedrive-20261118/`.

### Persistent CreateTypedRecord/notifier hooks; notifier IS created but not updated (2026-11-18, 12:00 CET)

I added persistent, opt-in hostgen C-level hooks (in
`compile_decomp_host32.py`, injected into the staged decomp C):
- `sly1_native_trace_create_typed_record` at the end of `CreateTypedRecord`
  (`OPENRAC_TRACE_CREATE_RECORD`) logs each created object's class index + pointer.
- `sly1_native_trace_notifier_timer` at the top of `CountDownNotifierTimer`
  (`OPENRAC_TRACE_NOTIFIER_TIMER`) logs whether the notifier update runs.

This **refutes** my earlier whole-RAM-scan conclusion that the notifier was
never instantiated (that scan required descriptor pointers in the guest range
`0x00200000..=0x01000000`, but object `desc` fields are **host** pointers like
`0x0827d100`, so it was a false negative). Evidence:
- `CreateTypedRecord` IS called for class index **0x57** twice, with
  `id=0x54c` — matching the `0057 054c ffff` record at asset offset `0x15cc`.
  The notifier objects are `0x00847ef0` and `0x013afb80`.
- The first notifier at `0x00847ef0` is healthy at frames 300..308: descriptor
  class **0x57**, size 0x3a0, `state=2`, `timerEnabled=1`, `timeLeft=0` —
  exactly primed per retail `SetStateNotifierState` case 2.
- But `CountDownNotifierTimer` is **never called** (0 calls with the timer hook
  on). `SetStateNotifierState` case 2 leaves the notifier in state 2, and
  `CountDownNotifierTimer` early-returns unless `state == 0`, so the countdown
  that reaches state 6 / event `0x263` never starts. The graph's walker stays
  on the idle `0x261` self-edge.

I attempted to drive the notifier off that edge by calling the retail state
setters (`func_00147AB0` state 2, `func_00148FF0` state 6) from the trace hook.
Both the guest-call bridge and a direct resolved-function call segfaulted
(rc=139) — calling game internals from that hook needs correct thread/ABI
context, which this diagnostic hook does not have. That experimental drive
code was reverted; only the two opt-in traces remain.

The precise blocker is now: the countdown notifier is created and primed but
its per-frame update (`m17` / `CountDownNotifierTimer`) is never dispatched, so
it cannot reach state 6 / event `0x263`. Resolving that requires finding why
the notifier isn't in the world's update list (or dispatching its timer
correctly) — a focused follow-up. Tree clean at `0904912` plus the two trace
hooks; checks pass. Captures: `/tmp/sly-createtrace*-20261118/`,
`/tmp/sly-notifstate*-20261118/`, `/tmp/sly-timer-20261118/`.

### Double-free allocator check (2026-11-18, 11:20 CET)

I ran three 35-second bounded post-Cross sessions with `MALLOC_CHECK_=3` and
`MALLOC_PERTURB_=165` to reproduce the intermittent `double free or corruption`
abort. All three exited 137 (timeout kill) with zero corruption/fault lines.
With no reproduction and no core available, there is no stack trace to act on;
the abort is intermittent and remains undiagnosed. Captures:
`/tmp/sly-malloc-20261118/`. 32-bit ASan is unavailable in this toolchain
(its linker script points at a missing `/usr/lib/libasan.so.8.0.0`).

### Definitive whole-RAM notifier scan (2026-11-18, 11:00 CET)

I corrected the earlier class histogram (it only saw world-list-linked objects)
with a bounded full-RAM sweep. Guest RAM is one RW mapping at `0x00010000..=
0x02000000` (mmap at `0x00010000`, size `0x01ff0000`), so a 16-byte-stride scan
dereferencing each candidate's descriptor is safe. I validated each match by
the descriptor's class id (`+4`) AND its size (`+0xC`) to reject false positives.

Results at a post-Cross frame (both with and without `OPENRAC_NATIVE_MEMCARD`):
- class 0x55 state notifier (size 0x390): 0 genuine objects
- class 0x57 countdown notifier (size 0x3A0): 0
- class 0x58 time range (size 0x3A0): 0
- class 0x5A deadline (size 0x390): 0 (the one raw hit at `0x002475b0` is the
  class-descriptor table entry at index 90, not an object)
- class 0x5B armed (size 0x390): 0

Without the size validation, a naive `desc+4==0x57` sweep produced 13 hits, but
their `state` fields held pointer-like garbage and `idleEvent` was `0x1d/0x1e`
(not a real event key like `0x261`) — all false positives.

I also confirmed the class table is correct: `g_classDescriptorTable[0x57]`
(`0x00247448 + 0x57*4`) = `0x0021cad8`, whose `+4` = 0x57 and `+0xC` = 0x3a0,
so `CreateTypedRecord(0x57, ...)` would build a valid notifier. The Splash
resource `build/port/extracted/lzss/splash.decoded.bin` (430858 bytes) has only
two u16 `0x0057` values (at `0x15cc`, `0x2c46`), neither clearly an object
record. So the asset-driven object-creation path never requests a notifier.

This is the definitive blocker: the retail graph relies on a notifier object
that this loader never instantiates. Tracing exactly why requires instrumenting
`CreateTypedRecord` calls in the resource stream, which is decomp C regenerated
every build (a persistent hook needs a hostgen tooling change). All experimental
hook code was reverted; tree clean at `0904912`. Captures:
`/tmp/sly-scan*-20261118/`. No fields were forced.

### Decisive: no notifier object exists to drive (2026-11-18, 10:15 CET)

I implemented an opt-in port-only hook (`drive_splash_notifier_stage8`, on the
always-called `sly1_native_trace_frame_stage`) to locate the CountdownNotifier
at runtime and drive it through its retail state setters (state 2 ->
`timerEnabled=1` via `func_00147AB0`, then state 6 / event `0x263` via
`func_00148FF0`), rather than forcing any field. To find it I walked the live
world's `objectsById` table and the `list3C/48/54/6C/78` + `hashLists` at the
world base read from `g_currentWorld` (`D_00275710`).

Class histogram of every reachable object (opt-in `seen class` trace) in both
the Splash world `0x6abdd0` and post-Cross `0x870cf0`:
`02,04,1e,4d,51,53,6c,6d,75,78,7a,7d,83,88,8e`.
Class `0x88` (StateGraph) **is** present, but **none** of the notifier classes
`0x55/0x57/0x58/0x5A/0x5B` exists. There is literally no CountdownNotifier
object in the loaded world to drive, so the transition cannot be reproduced
by driving it — the object the retail graph relies on was never created by
this loader path. This supersedes the earlier assumption that a notifier with
a null gate merely needed its state advanced.

I also confirmed the SDL host maps game memory at guest addresses directly
(`openrac_guest_base` is null; e.g. `*(volatile u32*)0x006abdd0u` works). The
list-walk hit an invalid `next` pointer and segfaulted once; I reverted all
experimental hook code, so the tree is clean at `0904912`. Captures:
`/tmp/sly-hist5-20261118/`, `/tmp/sly-drive*-20261118/`.

The remaining task is now clear: find why the asset's notifier object (class
0x57) is not instantiated during load, which requires the retail asset/object
reference. No fields were forced. No code changed.

### Full notifier/graph state chain (2026-11-18, 09:30 CET)

I completed the retail-source derivation of the transition chain in
`state_notifier.cpp`, which closes the `f338` question:
- `timerEnabled` (offset 0x338, the "null gate") is set to `1` in code at
  `SetStateNotifierState` case 2 (`state_notifier.cpp:958`), guarded by
  `timerDisabled == 0`. It is NOT a property record.
- `SetStateNotifierState` maps notifier states to graph events: state 0 ->
  `0x261` (idle/self-edge), state 6 -> `0x263` (the transition the countdown
  notifier waits for), state 7 -> `0x262`, state 3 -> `0x260`.
- `CountDownNotifierTimer` requires `timerEnabled != 0`, then on timeout calls
  `SetCountdownNotifierState` -> state 6 -> event `0x263`; only then does
  `HandleCountdownNotifierNotification` advance and notify the world.

So the retail sequence is: notifier asset/link puts the notifier into state 2
(enabling its timer), the timer expires, the notifier goes to state 6 / event
`0x263`, and the graph walker leaves the idle self-edge. The runtime notifier
is in state 0 with `timerEnabled` null, so it never starts the timer. All of
`SetStateNotifierState`, `SetCountdownNotifierState`, `CountDownNotifierTimer`
and `LoadStateGraph` are real decomp C in the staging build (not stubs/traps),
and the port stages the decomp `ReadPropertyRecords`. The initial notifier
state and `idleEvent` come from the asset's property records/object links.

I attempted to instrument the property reader at load time, but hostgen
regenerates the staged decomp sources on every build, so a direct staged-file
edit does not persist and `func_001B5F50`'s backfill is not the active path
(the decomp `LoadStateGraph` wins). A persistent trace needs a hostgen C-level
hook, which is a separate tooling change.

The remaining task is to identify which asset property record sets the
notifier's initial state / `idleEvent` to a non-idle value and reproduce that
link resolution. That value is present in the retail resource data, not in decomp
C, so it needs a retail asset reference to identify precisely. I did not force
the fields. No code changed; tree clean at `6a1eced`. Source:
`configured sibling sly1-decomp checkout/src/main/state_notifier.cpp`.

### Property-descriptor level of the graph arming (2026-11-18, 09:00 CET)

I traced the retail property system (`ApplyPropertyRecord` in `pose_source.cpp`,
`g_objectPropertyDescriptors` in `object_host_functions.cpp`) to pin down how
the graph fields are set:
- StateGraph property `0x113` maps to descriptor 513 = `type 0, flags 0x80,
  offset 68 (0x44)` — a direct U8 write to the `armed` field. Property `0x12A`
  maps to descriptor 514, `CreateScriptStateWalker`. The runtime graph has a
  walker but `armed=0`, consistent with the asset relying on the walker from
  `0x12A` rather than the `0x113` write being non-zero.
- `ReadPropertyRecords` (`pose_source.cpp:513`) applies each `s16` record id via
  `g_objectPropertyDescriptors + (r << 5)`; the port stages this decomp C, so the
  reader itself is present.
- The notifier gate `f338` (offset 0x338 = 824) has no matching direct-offset
  property descriptor for the notifier class; the descriptors at 824 belong to
  unrelated classes (indices 503/855). The gate is an object link (`host`), set
  outside the straightforward property-record path.

So the retail arming is a combination of a direct `0x113` byte write and object
links that the asset's own records supply. The runtime values (`armed=0`,
notifier `f338` null) come from the asset data as loaded; finding which specific
record/link is absent requires either a retail asset-loading reference or
instrumenting the retail property/link resolution, neither of which is present.
I did not fabricate or force either field. No code changed; tree clean at
`6a1eced`.

### Splash graph state transition derived from retail code (2026-11-18, 08:30 CET)

I traced the state machine the project TODO points at, using the canonical
build's `[state-graph-trace]` diagnostic. Actual Splash graph state:
`graph=0x84b620 states=4 edges=7 armed=0 walker current=2 state_key=0x261
state_next=2 edge 2->2 flags=0x1 weight=5 player_time advancing`.

Derivation from `src/main/state_walker.cpp` / `state_notifier.cpp`:
- `StartStateGraph` only spawns the initial walker when `armed != 0`; here
  `armed=0`, so no graph-driven transition is scheduled.
- The one walker that exists replays the 2->2 self-edge: `StartNextStateWalkerEdge`
  keeps selecting the self-loop because the walker's `target=0`, so
  `HandleStateWalkerTrackEnd` commits arrival back to state 2 forever.
- The transition out is not internal to the graph: `HandleCountdownNotifierNotification`
  only fires mode 1 / completion when its host walker reaches key `0x263`, and
  `CountDownNotifierTimer` only counts while field `f338` (the gate reference)
  is set. The runtime notifier is in state 0 with `f338` null and timer 0, so
  it never advances and `0x263` is never reached.
- `f338` and the `armed` flag are populated from the asset's property records
  / object links (via `ReadPropertyRecords` in `LoadStateGraph`), not from decomp
  C. So the retail transition depends on asset data that the current load path
  does not resolve into these fields.

This is a genuine asset-link/graph-arming gap, exactly the open question the
project TODO records ("determine whether the asset intentionally leaves +0x338
null"). Resolving it correctly means finding which retail property record or
linker step sets `armed` and `f338` for this object and reproducing that in the
port loader — not forcing either field. I did not force them. No code changed;
tree clean at `0904912`. Trace: `/tmp/sly-graph-20261118/run.log`.

### Opt-in memory-card emulation (2026-11-18, 08:00 CET)

I found the game was pinned to the retail no-card error state: `card_state=1`,
`card_result=11`. `PollMemoryCard` (`src/main/memory_card.cpp`) maps a
`GetCardInfo` result of 9/11 to `targetState=1` (no card), which keeps the
no-card prompt up. The port's card backfills deliberately reported no card
(`func_00209B80` operation 1 / result -1).

I traced the mapping: `SyncMemoryCardResult` maps operation 1 / result -1 to
error 9 via `MapMemoryCardErrorCode(1, -1)`; operation 1 / result 0 maps to
success, and with a non-zero `formatted` output `PollMemoryCard` reaches
`targetState=3` (formatted card). I added an opt-in `OPENRAC_NATIVE_MEMCARD` to
the two port backfills so `SyncCardRequest` returns operation 1 / result 0 and
`GetCardInfo` reports a formatted card with free blocks. This emulates the PS2
memory-card hardware the game requires; it writes no save data and is off by
default.

Verified: default run unchanged (`card_state=1 card_result=11`); opt-in run
shows `card_state=3 card_target=3 card_result=0` and the game advances through
Cross to world `0x870cf0` with `frame_stage=7`. The visible scene is still the
same distant sub-scene, so this alone does not make a playable level. Checks
pass: 0 problems, 6 unit tests. Captures: `/tmp/sly-memcard-20261118/`.

### Object/draw-path trace and controllability (2026-11-18, 07:30 CET)

I traced the post-Cross world `0x870cf0` object and draw path. The two flags in
the request (`OPENRAC_TRACE_OBJECTS`, `OPENRAC_TRACE_UI_CALLBACKS`) live in
`port/sly1/main.cpp`, the non-SDL host path; the SDL launcher uses
`port/sly1/native_host32/main.cpp`, which has no such flags. Its equivalents
(`OPENRAC_TRACE_SLY_WORLD`, `OPENRAC_TRACE_PLACED_OBJECT_*`,
`OPENRAC_TRACE_NATIVE_MODEL_BUILDS`) show:
- `sly1_native_submit_model_part` is called from `DrawModelPart` for every
  drawn part (`build/.../main/placed_object_model.cpp:2046`). The port captures
  all kind-0/kind-6 meshes: **zero** `native sly mesh miss` events, up to **276**
  drawn meshes per frame, with real uploaded textures. The draw path is not
  missing — there is nothing to "implement active" there.
- The largest submitted mesh is 106 vertices; the visible scene is these real
  background/environment meshes, not a wrong camera matrix.

Controllability test: holding the Right arrow for 4 seconds produced
`[pad] held=0020` (Right reached the pad) but the camera view matrix was
unchanged across the hold (only 8 slight positional drifts over the whole run,
no response to input). So input is delivered but does not drive the player or
camera — the game is in a non-interactive (Splash/cinematic) state, consistent
with the earlier note that the automatic Splash-to-title/state transition is
missing in several no-C graph functions. Those graph/state functions are not
`missing_functions.S` traps (zero called), so they would need to be implemented
from the decomp as new port backfills — a substantially larger task than a
compositing fix, requiring the Splash/world graph state machine to be completed
so the game leaves its non-interactive state.

No code changes from this audit (the trace-cap tweak was reverted); tree clean
at `77fa12d`. Captures: `/tmp/sly-objall-20261118/`, `/tmp/sly-move-20261118/`.

### No-C stubs are NOT the active blocker (2026-11-18, 06:50 CET)

I tested the premise that level-construction/update no-C functions are what
stops a controllable world. It is refuted by runtime evidence:
- A 20-second post-Cross run produced **zero** `sly1_missing_function` calls
  (that handler writes to fd 2, same as the captured log) and **zero** `ee`
  trap warnings. None of the 95 no-op stubs in `missing_functions.S` is reached
  during the loaded-world frame loop. Implementing them cannot change the
  running scene.
- The game does advance on Cross. `OPENRAC_STARTUP_TRACE` shows, across the
  injected press at frame 300: frame 301 `ui_state=5 pause_open=1
  pause_page=3 world=0x6abdd0 elapsed=0x409f778c`, frame 359 `ui_state=3
  pause_open=0 pause_page=-1 world=0x870cf0 elapsed=0x40d86e9c`. `0x870cf0` is
  the world that submits the rendered meshes. So input, state transition and
  world load all work.
- The view matrix is live, not a reset default: `view_projection` translation
  is `(-1679.88,-17.89,5127.31,-4975.52)`, versus `g_cameraResetPosition`
  `(0,-2000,500)`. The meshes are genuinely distant from a real camera.

The project's own `PLAYABLE_TODO.md` "Immediate next steps" says not to spend
the next slice on broad missing-function closure or loader repair; it calls for
validating one complete kind-6 strip against a retail capture. There is no
retail frame capture in the repository to validate against (and using an
emulator to make one is out of policy). That is the point where I need a
decision from the user: supply a retail reference frame/capture to compare the
strip against, or choose a different validation target. No code changed; tree
clean at `77fa12d`. Trace logs: `/tmp/sly-traps-20261118/`,
`/tmp/sly-startup-20261118/`, `/tmp/sly-camera2-20261118/`.

### Input formats and direct level boot (2026-11-18, 06:20 CET)

I verified both real input paths. `port/game/sly1-us/native/func_002042C8.cpp`
swaps the button bytes so standard DualShock masks reach Sly's internal masks:
X11 SPACE gives Cross (`held=0x4000` -> internal `0x0040`), X11 Return gives
Start (`held=0x0008` -> internal `0x0800`). All presses were observed in the
`OPENRAC_TRACE_PAD` output, so input is delivered correctly.

The decomp's prompt text is "Press START button for New Game"
(`g_promptTexts` in `screen_element.cpp`). I sent three Returns then three
SPACES via XTEST to a windowed launcher (`/tmp/send_start.py`): all reached the
pad, but the scene did not become a recognisable level — the world meshes even
disappeared at frame 700+, suggesting a state change without level activation.

I retried the `OPENRAC_BOOT_LEVEL=0x0100` direct-load probe (catalogued "A
Stealthy Approach", sector 867214) against the fixed renderer. It shows the
same distant sub-scene as the normal path, not a populated playable level.
Prior notes already record that several level-construction/update functions
remain no-C stubs, so a parsed resource does not imply a valid, controllable
world. The heap abort still did not reproduce in these runs. No code changed;
tree clean at `40b6e69`. Captures: `/tmp/sly-startinput-20261117/`,
`/tmp/sly-bootlevel2-20261117/`.

### Framing, input progression and crash audit (2026-11-18, 05:50 CET)

I looked at why the visible scene is only a distant sub-scene. Mesh clip bounds
(`OPENRAC_TRACE_SLY_WORLD_BOUNDS`, `/tmp/sly-bounds3-20261117/`) show the
submitted meshes are mostly large background geometry: e.g. instance
`0x5e53800000` has local coordinates `-50000..50000` and NDC
`-178..2.24`, with only ~39/106 vertices inside the clip volume. A handful of
small objects (instance `0x5e47...`) sit at NDC `-0.61..-0.08`, `0.06..0.30`.
There is no large, near-camera level mesh in the submission set — the distant
grate-like structure in the captures is the in-range part of that background
geometry, not a wrong camera matrix.

I injected a burst of ten Cross presses (frames 300..480, 20 apart) via the
comma-separated `OPENRAC_TEST_PRESS_CROSS_AT_FRAMES`; all ten reached the pad,
but the scene at frame 520+ was unchanged. So input reaches the game but does
not advance it to a recognisable level — either the game is still in a
pre-level state (title/cinematic) or more than Cross is required. Only Cross
can be injected by the current test harness (`port/platform/sly_input.cpp`).

I re-tested the alternate matrix convention (`OPENRAC_SLY_WORLD_AUTO_MATRIX=1`)
against the now-correct compositing: it produces a fan of huge triangles from
one point (`/tmp/sly-mode1-20261117/contact.png`), confirming mode 0 is right.

I could not reproduce the `double free or corruption` abort in two 60-second
runs (with and without the producer), so it is intermittent; the existing
fault-trace handler did not fire. 32-bit ASan is unavailable in this toolchain
(the `libasan.so` linker script points at a missing `/usr/lib/libasan.so.8.0.0`).
No code changed this audit; the tree is clean at `32a2588`.

## Additional investigations

Other dated findings are in [the additional graphics history](SLY_GRAPHICS_HANDOFF_ARCHIVE.md).
