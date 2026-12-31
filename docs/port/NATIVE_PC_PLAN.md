<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Native PC implementation plan

**First playable milestone:** A player can complete the Paris opening on
Linux using normal controls, with a coherent scene, working camera, collision
and checkpoint recovery. No developer input or forced level change is needed
during play.

Start with the existing Linux/i386 build. Keep it as a reference while moving
to 64-bit Windows, Linux and macOS. This plan orders the work and records verification. Earlier experiments are
kept in the [history index](history/README.md).

## Checkout pin and integration order

Use [sly1-decomp revision `5026fbf02`](https://github.com/OpenThievius/sly1-decomp/commit/5026fbf02)
as the source pin for new port work. Keep it in a separate checkout from the
verified baseline. Run these commands from the OpenThievius repository root.

```sh
git clone https://github.com/OpenThievius/sly1-decomp.git ../sly1-decomp-port
git -C ../sly1-decomp-port checkout --detach 5026fbf02de4fdf0910b40ffc54a7f293512ccfa
export OPENTHIEVIUS_SOURCE_SLY1="$(cd ../sly1-decomp-port && pwd)"
```

Phase 0 now starts with migration to this pin. The first staging probe failed during source discovery. The new checkout uses `src/game` and `src/sdk` and puts
retail matching metadata under `matching/`. The old `config/us/files.tsv`
and address-named `src/main` discovery path no longer applies.

1. Map the new source units and matching metadata into the host staging and
   link scripts. Audit each text-based adaptation against the current symbol
   and signature. Keep the checkout read-only and use a separate build directory.
2. Compare the newly matched C++ functions with the port backfills by retail
   symbol. Retire a backfill after its host ABI and behavior pass. The new
   `TransformMeshToWorld` already clarified the shared-vertex no-op.
3. Link the native SDL launcher with the VU interpreter disabled. Run the
   asset-free checks and the approved US-disc normal Paris regression against
   both revisions. Require movement reversal, stopping, and grounded landing.
   Record the exact source pin and build flags for each run.
4. Use the annotated VU source to verify strip restarts, position and normal
   skinning, lighting, and outlines in native OpenGL. Keep experimental
   rendering opt-in until the animated player stays assembled.
5. Continue the Paris playthrough and platform milestones below. Use the
   named sound-server commands and portability notes when implementing
   audio services and auditing the 64-bit ABI.

The staging tool now reads `link/us.txt` and lists 276 NTSC-U C/C++
inputs after filtering to supported source directories and excluding the existing exception-runtime units.
The old checkout still uses its existing discovery path. Staging now
accepts the updated solver, agent rotation and callback pool signatures.
Retail symbol `0x00139B38` is now `SetBlendRotationsComposed`.
It already passes the blend and object to the typed track lookup, so the
old argument forwarding is unnecessary on this revision. The face-tree
diagnostics also handle the renamed stream reads and typed child links.
Both revisions passed direct checks of those staging transformations.
The camera trace now observes the typed collider pose callback, while
the staged caller preserves its declared argument order. The new
view-projection builder already uses aligned matrix types. The full
probe advances past camera staging. The new pose-source position and
rotation callbacks already use the table's argument order, so staging
skips the legacy attachment wrappers for those descriptors. The
collider position alignment adapter also accepts its new const input.
The mesh-motion allocation trace now supports both revisions and
records the handle, velocity, acceleration and triangle allocations.
Contact solver staging handles the typed `BodyContact**` input and
uses `pendingLinear` for the impulse trace. Collider rotation and vector
constraint staging retain alignment-safe copies with the new signatures.
The typed contact notification, mesh span and pooled allocation probes
now stage on both pins. The Hermite adapter now supports the renamed outputs and copies
potentially unaligned values into a local before SIMD read-modify-write.
The new pin also provides a typed C++ effect initializer. Staging keeps
that implementation and aligns its position input and the effect draw
input. The effect spawner now uses the new scalar stream reader and typed
effect callbacks without applying the old aggregate-return and
argument-order rewrites. The whole-tree probe advances to
`game_progress.cpp`, where the obsolete matrix adapter is skipped.
Its replacement, `GetLevelIdByKey`, passes the typed disc key through
both calls, so the legacy rewrite stays disabled for this pin. The heap
adapter also preserves null-source behavior and word-aligned quadword
copies with the new const-source signatures. The whole-tree probe gets
past both units. The renamed IOP mono-output helper already returns
`void`, so staging preserves it. The aim-target guard now follows
`GetAimRotation` into `target_aim_pose_source.cpp` while the frame
publish hook stays in the main loop. Both matrix adapters now account for the typed transform builders:
rotation/translation reads use byte copies and rigid inversion stages
its inputs and output in aligned locals. The full probe passes these
rewrites. The movie adapter supplies defined returns for
`StartMovieAudio` and the renamed MPEG decoder initializer, and maps the
movie video ring to the address the host CPU can access. This is staging
work and movie playback remains unverified. The full probe now reaches
the typed property dispatcher. The staged property trace and unaligned
argument copies now work with its new layout. The shared host vararg
header accounts for i386 argument promotions and slot widths, including
doubles and 64-bit integers. A focused 32-bit test verified a mixed
character, float, 64-bit integer and pointer sequence. Arrival tracing now follows the split arrival-point and transform-object
units. The oscillator displacement adapter preserves word-aligned inputs
and outputs and rereads the point at the same place in the loop to
preserve alias behavior. The new vertex-term builder now uses indexed host loops with a capacity
check against its fixed buffers. The old pin keeps its existing
workaround. The whole-tree probe gets past oscillator staging. Pad selection and poll tracing now accept
the new flag and left-stick fields. The full probe reaches the
path-curve float callback adapter, which now accepts the typed callbacks.
The next observed staging failure is the legacy colored-sprite writer
declaration check in the pause menu. Link metadata conversion and native
execution on the new pin remain unverified.

The latest Linux/i386 build attempt configured successfully with locally
built SDL3 and reached the native renderer staging adapter. It stops at
the changed `BuildStripMeshPacket` signature in the new checkout.
The renderer capture hooks need to be adapted to the new types before
the launcher can link. Repository checks, the 32-bit shared-mesh test
and unit discovery passed (10 tests, four skipped). No gameplay run was
performed on this pin.

## Verified baseline at OpenThievius commit `7d75eb3`

The [game registry](../../games/sly1/game.json) records byte-matching US and
PAL code at `sly1-decomp` revision `91de6fc6`. Each includes 311 original
assembly functions. The latest recorded native build compiled 194 game
units and 87 port-only replacements. Those counts describe build coverage.

| Area | Recorded evidence | Still to prove |
|---|---|---|
| Startup and loading | The SDL3 client reaches the no-card prompt and Paris. Targeted runs loaded additional worlds. | Normal title-to-game flow and reliable transitions |
| Input | Normal Paris startup reached grounded movement, direction reversal and a stop after release. | Repeat across transitions and verify physical controls |
| Graphics | Native OpenGL draws terrain, buildings and character meshes. | Correct roof geometry, lighting, character poses and effects |
| Physics | A collider transform fix removed a large steering force spike. | Grounding, jumps, interactions and checkpoint recovery |
| Platform services | Some thread, timer, disc and controller services work. | Audio, movies, saves and sustained stability |

## Architecture

Compile the decompiled C++ for the host. Use SDL3 for the window, input and
platform services, and native OpenGL for drawing. Read assets from the
player's verified NTSC-U disc or validated local cache. Validate PAL separately.

- Keep matching sources read-only. Stage ABI adaptations in
  [compile_decomp_host32.py](../../port/tools/compile_decomp_host32.py).
- Keep temporary implementations in the [native port directory](../../port/game/sly1-us/native/).
  Record their limitations and retire them when matching source can run on the host.
- Keep VU interpretation and the older guest-runtime launcher for diagnostics.
  The gameplay target is `port_native_sdl_host32`.
- Follow the [design](DESIGN.md), [sourcing policy](../policy/SOURCING.md)
  and [approved reuse scope](SLY1_NX_REFERENCE.md). Keep game data, captures,
  generated sources and build products out of Git. Setup skips the prototype.

## Historical Phase 0 build verification

The Linux/i386 launcher linked successfully against decomp revision
`91de6fc6` using GCC 16.2.1, CMake 4.5.2 and SDL3 3.4.22.
The build compiled 194 game units and 87 backfills. The linker included
94 missing-function traps. The 777/777 direct-call frontier excludes
indirect calls. All shared libraries resolved with the local library path.

On the reviewed EndeavourOS container, system package installation failed
because sudo was disabled. CMake and 32-bit SDL3 were extracted into
`/tmp/ot-deps` from distribution packages. The official decomp checkout
is at `/tmp/openthievius-sly1-decomp`. These temporary paths can disappear
when the container restarts.

```sh
export LD_LIBRARY_PATH=/tmp/ot-deps/usr/lib:/tmp/ot-deps/usr/lib32
export LIBRARY_PATH=/tmp/ot-deps/usr/lib32
export OPENTHIEVIUS_SOURCE_SLY1=/tmp/openthievius-sly1-decomp
/tmp/ot-deps/usr/bin/cmake -S port -B build/port/native32 \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_FLAGS=-m32 \
  -DCMAKE_CXX_FLAGS=-m32 \
  -DOPENTHIEVIUS_SOURCE_SLY1="$OPENTHIEVIUS_SOURCE_SLY1" \
  -DOPENRAC_NATIVE_SLY_WORLD_RENDERER=ON \
  -DOPENRAC_NATIVE_VU_NDC_RENDERER=OFF \
  -DOPENRAC_NATIVE_VU1_INTERPRETER_DIAGNOSTIC=OFF
/tmp/ot-deps/usr/bin/cmake --build build/port/native32 \
  --target port_native_sdl_host32 --parallel 4
```

The executable is at
`build/port/native32/host32/sdl-launcher/sly1_native_sdl32`.
Launch it with the US retail ELF and ISO or BIN as its two arguments.
The US retail disc checksum was subsequently verified locally. Approved
headless runs reached Paris state and submitted native OpenGL world draws.
The build is usable as a development reference. Manual display validation
and a clean second build remain open. Automated game runs require approval
under the contributing guide.

The local build also enables frame tracing for the menu driver. Configure
with `-DOPENRAC_NATIVE_FRAME_TRACE=ON` when reproducing those runs.
The dependency paths above are local to the reviewed machine.

## P0 — Play the Paris opening

### 0. Migrate the native build and reproduce the baseline

The instructions and troubleshooting below include historical baseline notes.
The active migration status and pin are recorded above.

The reviewed machine linked a 32-bit C++ probe. It lacked CMake and a
linkable 32-bit SDL3 library. The sibling checkout, US executable and disc
image were unavailable at the configured locations.

1. Install CMake 3.24 or newer, a multilib C++20 compiler, 32-bit SDL3
   development files and a compatible OpenGL driver.
2. Place the matching checkout beside OpenThievius or set
   `OPENTHIEVIUS_SOURCE_SLY1`. Record its revision. Verify the retail image
   and prepare the US executable using the [setup instructions](../../README.md).
3. Run the repository checks below. Confirm the sibling check actually ran.
4. Configure a fresh 32-bit build. The [CMake project](../../port/CMakeLists.txt)
   creates the SDL host32 target only when pointer size is four bytes.
   Use the 32-bit SDL3 CMake package if discovery selects the system's 64-bit copy.

From the repository root, use this proposed Linux configuration. It still
needs validation on a clean machine with the dependencies installed.

```sh
python3 tools/openthievius.py check
python3 tests/check_repository.py
cmake -S port -B build/port/native32 \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_C_FLAGS=-m32 -DCMAKE_CXX_FLAGS=-m32 \
  -DOPENTHIEVIUS_SOURCE_SLY1="${OPENTHIEVIUS_SOURCE_SLY1:-$PWD/../sly1-decomp}" \
  -DOPENRAC_NATIVE_SLY_WORLD_RENDERER=ON \
  -DOPENRAC_NATIVE_VU1_INTERPRETER_DIAGNOSTIC=OFF \
  -DOPENRAC_NATIVE_VU_NDC_RENDERER=OFF
cmake --build build/port/native32 --target port_native_sdl_host32 --parallel 2
```

Record compiler and library versions, build options, unresolved functions
and the exact launch command. Turn the verified configuration into a CMake
preset. Run the asset-free renderer test before testing with retail data.
Obtain approval before automated game runs, as required by
[CONTRIBUTING.md](../../CONTRIBUTING.md).

**Done when** a second clean build reproduces the launcher and the first
manual run reaches the no-card prompt and then Paris.

**Startup troubleshooting.** The default emulated card reaches page 7.
With `OPENRAC_NO_MEMCARD=1` the game reaches page 3. Both dialogs produced
black frames in offscreen tests. Watch for the memory card prompt in the
terminal or window title. Space (Cross) confirms the current selection.
On a fresh default launch, one Cross press at frame 120 held for 30 frames
closed page 7 and revealed a distorted rooftop scene. No level override
was needed. The native sound functions are still stubs.

### 1. Restore player control

The native mesh transform now converts collision vertices and face planes
into world space. The focused 32-bit mesh test passes. The strict movement
rerun on forced `0x0200` still failed before stick injection.


**Normal startup versus forced worlds.** The input driver now accepts the
initial world when no catalog key is requested. Forced-level tests still
require a world switch. Use `OPENRAC_TRACE_TURN_HEADING=1` with
`OPENRAC_TRACE_ENTRY_QUEUE=1` to see which scripted entry owns the player.
Without Start, the initial world still used the blank pad after 2,448 game
frames. On a separate run, the 56-entry script advanced from index 1
(animation) to 5 (approach a node). Start (Enter) at present 300 cleared
the queue and led to UI state 1, with pad route 4. Grounded frames during
this script do not demonstrate player control. In forced Paris, the real
pad reached the player but the player entered state 2 before the driver
could observe 15 consecutive ready presents. Keep those cases separate.

A 1,200-present normal-flow run with the menu driver and
`OPENRAC_TEST_BUTTONS_AT_FRAMES=300:0x08:20,550:0x08:20,760:0x4000:20,950:0x4000:20`
reached real pad route 7, an empty entry queue and a grounded player.
At game frame 1,460 the UI stack still had two entries (top text 83) and
the last player sample was state 12, substate 34. No stick was injected.
A longer run showed why. State 12, substate 34 waits for a 21-step
caption sequence. The speaker transitions, text typing and animation
completion all take time. The sequence advanced on its own. No input
restriction or wait predicate needed to be bypassed.

**Normal Paris regression.** After approval, set
`OPENTHIEVIUS_TEST_NORMAL_BOOT=1` with the launcher, ELF and disc variables
and run `python3 -m unittest tests.test_port_renderer_e2e.NativeRendererE2E.test_normal_paris_controls`.
The driver confirms the card prompt, presses Start once in the intro and
once at the title, then waits for control before testing the stick. The
first long run measured horizontal displacement of about (+33, -39) and
(-14, +41) world units. The player returned to grounded state 0 and
held the same position after release. The second run used the state-driven Start presses
at presents 204 and 386. The caption reached step 21/21, the stick reversed
at 2,234 and released at 2,294. Cross at 2,414 produced an airborne state 2
with sampled height rising from -649.53 to -444.50, then grounded state 0
at -649.53. The regression assertions passed on the completed trace and
rejected traces with reversal, release, jump or landing removed. This is
offscreen input evidence. Physical controllers and visible gameplay still
need validation. The forced-level failures below are a separate path.
Repository checks and the standalone mesh test passed. Unit discovery
ran nine tests with three skips.

The host animation initializer now restores the declared speed-scale default.
Host adaptations also stage word-aligned vectors and matrices through aligned
locals at several animation, collision and player callback boundaries. The
bounded `0x0200` test delivered the real pad after the scripted hold cleared.
With `OPENTHIEVIUS_TEST_PLAYER_MOVEMENT=1`, one run completed 2,205 game
frames and measured continuous position changes with both stick directions.
The test now rejects missing-function traps, including traps that terminate
only the game thread while the launcher exits successfully.

This is partial evidence. The test does not yet verify that the displacement
reverses in world space, that release stops the player, or that jumping and
grounding work. An additional level exposed an invalid effect target.
Several callbacks used the console's separate floating-point argument order.
The host staging now normalizes those calls. Spring and ramp stores also
use alignment-safe copies. The bounded `0x0101` run then passed its smoke
checks. The `0x0300` smoke run passed, but did not deliver the stick to
the player. Further `0x0200` testing exposed an unaligned effect draw
position, now copied to an aligned local. The target-distance comparator
also has a native implementation in place of its assembly-only trap.
The native build now contains 92 remaining missing-function traps.

The pose dispatch also needed an explicit adapter for the turning collider's
time-last C signature. The rebuilt launcher passed the bounded `0x0200`
smoke and movement checks. The test injects positive and negative stick
input, then releases it. The release marker confirms injection ended.

These checks do not establish grounded movement. The latest run completed
2,191 game frames with no trap, but the sampled active-control intervals
reported no ground contact. Position changes included substantial vertical
motion. The trace now records the followed mesh, contact counts, signed
upward candidates and matching probe features. In this run most samples
had no contact row, and none of the sampled upward contacts matched the
probe feature. The trace is taken at control entry, so inspect contact
collection and probe creation at their own call sites before assigning a
cause. The optional `OPENTHIEVIUS_TEST_PLAYER_GROUNDED=1` check requires
a grounded active-control sample. It failed with zero such samples on the
bounded Paris run.
Direction reversal, stopping and jumping still require behavioral validation.

The opt-in `OPENRAC_TRACE_PLAYER_PROBE=1` trace now observes the actual
probe query and the ground predicate. The query returned hits on some
frames. In the first 200 recorded ground tests, the observed kind-1 contacts
used vertices other than the probe vertex and the predicate rejected them.
These early samples do not establish why a usable probe contact is missing.
Next, follow a positive probe query through contact creation, notification,
table insertion and collection. Compare its feature, normal and lifetime
with the predicate inputs on the same simulation step. Preserve the retail
ground criteria while investigating.

The native build linked after these changes. The bounded smoke test passed,
the stricter grounded test failed as described, and the repository checks
and asset-free test suite passed with three tests skipped.

### Subsequent control investigation

The ground predicate was previously sampled at control entry, before contact
collection. Tracing immediately after collection shows that grounding does
occur on some frames. Positive probe queries also produce upward contacts with
the expected feature. The earlier conclusion that the probe never succeeds
was too broad.

The stricter movement test now requires horizontal displacement in locomotion
states 0, 1 or 5 with the real pad routed to the player. It waits for that
state before injecting input. The bounded `0x0200` run failed before injection.
The player transitions into state 4, substate 0x30 following a kind-5 request
from the overlap hazard handler. This is not evidence of working locomotion.

Opt-in `OPENRAC_TRACE_PLAYER_VELOCITY` and
`OPENRAC_TRACE_PLAYER_CONTACTS` traces show repeated contact-solver impulses.
The pad selection trace shows both normal release of loading restrictions and
an entry queue acquiring bit 4. The reason for the excessive launch and
subsequent hazard remains unverified. A hardware write watchpoint showed
that a script writes a zero vector to property 226 (gravity). This is a
scripted change, so restoring gravity globally would alter game behavior.
World reloads initialize gravity again. The active player's contact trace
also recorded high relative speeds before the solver applied impulses.
Trace the script's intended pose and entry sequence through normal level
entry before changing collision behavior.

The `0x0200` smoke run remains variable. One run failed the final capture's
visibility check. Neither the movement nor visual milestone is complete.
The strict movement run on `0x0101` also failed before stick injection.

To repeat the bounded movement check, configure frame tracing and set
`OPENTHIEVIUS_TEST_LEVELS=0x0200` and
`OPENTHIEVIUS_TEST_PLAYER_MOVEMENT=1` alongside the launcher, ELF and disc
variables described below. Automated runs require approval.

1. Reproduce the cleared-queue case on `0x0200`. Use the existing
   [launcher traces](../../port/sly1/native_host32/main.cpp) to record
   the decoded stick, entry queue, pad flags, routing and selected record
   on the same game frames.
2. Identify the caller setting each restriction and the animation owner
   expected to release it. Check callback delivery, argument layout and
   animation progress before changing behavior.
3. Correct the first proven host mismatch. Preserve scripted input locks.
4. Compare neutral, stick-held and released intervals after control returns.
   Repeat through ordinary Paris entry to distinguish scripted movement
   from player movement.

**Done when** the player can move in opposite directions, stop and jump.
Scripted sequences and menus must still restrict input correctly.

### 2. Correct world rendering

**Projection and material follow-up.** The camera constructs projection
scales of 640/(4096 × tangentX) and 224/(4096 × tangentY). The OpenGL
conversion now cancels those factors exactly once. The older 0.5 Y
multiplier compressed the scene vertically. A frustum-edge check in
`renderer_e2e.cpp` covers the conversion. The matched moon is round and
the upper roof edge moved from row 492 to 623 in the same 960×720 sample.
The player origin still projects to the right of center. At frame 2,720
the camera was near (-2955, 709, -623) and the player near (-2660, 849, -649).
Follow the camera controller's target and focus through its rotation update
before changing placement.

The roof's three state packets use a common indexed texture and distinct
palettes. The setup tag resets PRIM to zero before the geometry packet.
Treating that reset as a strip blend override discarded the first two
colors. Using ALPHA restored color and stars but exposed another fault.
The native code submitted all three passes before light selection. The
local retail lit finish program reads the strongest mode at batch offset
0x9C and exits before the second pass at zero or before the third at one.
The roof reported mode zero with no selected lights. The staged draw now
submits after selection and bounds kind-0 passes by that mode. This does
not implement per-vertex light intensity or fog.

Control timing now counts player updates for normal-boot stick holds.
A readback previously extended one 60-present input to 110 updates and
the player fell to a lower roof. Timing by player updates yielded 60
samples per direction and the stop and landing checks passed.

**Post-fix verification.** The rebuilt SDL launcher completed a 3,250-present
normal boot. Scene 2443 contained 567 submitted meshes. In the matched ROI
the roof at request 0x005e4900, part 0x00bb9100 had one contributing pass
(draw 17, 324 changed pixels). The previous three passes each affected the
same 324 pixels with the corrected projection. Across the 960×720 scene,
pixels with all RGB channels at least 245 dropped from 123,816 to zero.
The moon has visible detail, the rooftops have purple shading and the stars
are visible. This does not establish color fidelity. The sky has seams,
the player remains in a T-pose at the right edge, and the lighting needs
validation on parts with nonzero light modes. The normal Paris controller
assertions passed on the completed log. Repository checks passed and unit
discovery ran ten tests with four opt-in tests skipped.

**Earlier matched playable frame.** On the normal Paris control run, enable
`OPENRAC_TRACE_SLY_CONTROL_FRAME=1`, `OPENRAC_DUMP_NATIVE_FRAMES=1`,
`OPENRAC_DUMP_NATIVE_FRAME_DIR` outside the repository and
`OPENRAC_TRACE_SLY_GL_PIXEL_CHANGES=368,428,224,224` in the launcher
environment. The diagnostic pairs the first scene presented after stick
injection with a single framebuffer dump. It does not show the intro.
The Python normal-boot test clears inherited OPENRAC settings, so use the
launcher directly for this diagnostic.

Scene 2034 had 1,520 meshes. The lower-center sample included a foreground
draw at request `0x005e4900`, source `0x00a1b4a0`, owner `0x00a8e820`,
part `0x00bb9100`. Draws 27, 29 and 30 each changed 21,342 pixels within
the same bounds. This counts changes per pass, not final visible pixels.
The older roof address did not appear in the trace. The new draw spans
local Z -1163 to -908 with zero model translation, while the player stands
near Z -649. Verify the camera and model transforms before assuming this
is the collision surface. The frame shows an off-center T-pose, gray roofs,
bright white buildings and a rectangular moon background. Movement, stop,
jump and landing assertions passed again. Next compare the three material
passes and the projected player position against the camera target.

Earlier bounded captures showed distorted foreground geometry and
incorrect colors. The movement test provides no visual acceptance evidence.
An opt-in texture-alias trace can inspect records sharing a VRAM block through
`OPENRAC_TRACE_SLY_TEXTURE_ALIASES`. Verify texture selection and palette
contents against the submitted draw before changing lookup order.
The native texture lookup now permits a source upload with a different pixel
format and passes its layout to the existing texture reinterpretation path.
The inspected sky texture still showed incorrect colors after this change.
Palette selection and rendered geometry remain unresolved.

Start with the dominant Paris roof draw identified in the
[graphics handoff](history/SLY_GRAPHICS_HANDOFF.md). Match the camera, frame, mesh
owner and material across captures. Addresses can change between runs.

1. Trace source vertex references, strip boundaries and model transforms
   through the camera projection to submitted OpenGL vertices.
2. Check UVs, texture selection, depth, blending, render targets and final
   pixel changes. Identify the earliest difference from the reference.
3. Fix that difference locally. Recheck nearby facades and the moving camera
   before changing global projection, culling or topology.
4. Validate area visibility and lighting on a known lit building. Record
   missing effects separately.

**Done when** the foreground roof no longer obscures the scene, adjoining
surfaces align and the view stays coherent as the camera moves.

### 3. Validate character animation

The guarded CPU skinning path has recorded weighted vertex transforms
during normal startup. Pose accuracy and transitions remain open.
The bone time-series diagnostic now resolves bone 5 relative to the live
palette and reports the skin address. The previous absolute address could
miss the bone entirely when the allocator placed the palette elsewhere.
The rebuilt launcher completed a 450-present offscreen run with the
diagnostic enabled. It recorded 21 bone 5 samples for the same skin, with
maximum absolute matrix elements ranging from 30.32 to 102.91. The mesh
submission trace also recorded weighted vertex movement. These samples
establish that the palette changes and that the optional transform runs.
They do not establish that the submitted mesh follows the intended pose.

A 3,100-present normal Paris boot with CPU skinning enabled passed the
movement, reversal, stop, jump and landing assertions. The frame captured
on entry to player control showed a changed silhouette with visibly
fragmented limbs. Keep skinning opt-in. The capture and log are under
`/tmp/ot-skin-paris/` for this session. Compare individual draw bounds
and palette space before changing the default.

The staged lit and unlit builders both encode bit 7 of each vertex
reference into the fourth position component along with the fog bias.
The OpenGL capture drops that component and normally draws the full
sequence as one strip. A 210-present run with
`OPENRAC_TRACE_SLY_STRIP_FLAGS=1` confirmed that the 104-vertex player
source at 0x00a1f3c0 starts with two set bits and contains multiple internal
runs of set bits. Verify which emitted triangles are suppressed before
changing default topology. The opt-in `OPENRAC_SLY_STRIP_SUPPRESS=1`
experiment skips triangles whose final vertex has that bit set and retains
the original strip winding. The sampled player strip drops 34 of 102
candidate triangles. A 3,100-present normal boot with skinning and
suppression enabled passed the Paris controls assertions. The captured
silhouette changed but remains fragmented (`/tmp/ot-strip-paris/pose.png`).
The visual comparison does not establish how the retail path uses the bit.
Weight indexing and palette upload order match the
staged packet builder at the call sites inspected. The experimental
skinning path now rejects mismatched influence counts instead of silently
dropping weights. It also checks mapped palette ranges and rejects
non-finite output or weight sums outside 0.99–1.01. In a bounded startup
trace, all 96 sampled draws had matching counts (93 with four and three
with three). Twelve successful skin submissions were logged, reaching the
trace limit. The count mismatch does not explain the sampled fragmentation.

A bounded attachment trace captured 29 final matrices with homogeneous
coordinate 1. The staged attachment update converts targets into the
owner's frame before applying their local matrices. Recomputing the first
submitted vertex from bones 3 and 8 and the logged weights matched the
host result within 0.0001 units. A 2,900-present normal Paris boot with
`OPENRAC_TRACE_SLY_SKIN_COVERAGE=1` logged 128 player-tree submissions
after the pad returned to the player. All applied skinning, including
eight kind-0 and 120 kind-5 draws. The Paris control assertions passed.
Focus the next comparison on how the transformed vertices are assembled
and projected rather than assuming entire draws fell back to the base pose.

The opt-in `OPENRAC_DEBUG_SLY_ONLY_PLAYER_TREE=1` filter isolates
player-owned model submissions. Two 4,600-present normal boots captured
91 draws each at control entry and passed the movement and landing
assertions. With ordinary materials the isolated player still appears
fragmented. Solid-color geometry reveals additional broad surfaces and
a footprint extending past the frame edge. Surrounding world occlusion
cannot explain the missing portions in the isolated material capture.
The geometry and material treatments both warrant further comparison.
Captures and logs are under `/tmp/ot-player-only.lYbE3x/` and
`/tmp/ot-player-solid.RWal3o/` for this session.

Trace one player part through skeleton hierarchy, palette ordering, weights,
skinned positions and normals. Check attachment transforms, lighting and
interpolation during idle, walking, running and jumping. Verify the guarded
skinning path before enabling it by default. Restore outlines and particle
effects through native rendering.

**Done when** the model stays assembled and follows the intended pose through
movement and animation transitions.

### 4. Complete the opening section

Exercise slopes, platforms, gravity, grounding, camera tracking, attacks,
enemy interactions, damage, death, checkpoint recovery and level transitions.
Investigate every reached missing-function trap or unexplained no-op.

**Done when** a human player completes the Paris opening and can recover from
a death without debug intervention. Record the build and remaining defects.

## P1 — Complete the PC port

### 5. Finish startup and platform services

- Restore normal startup, movies, title menus, New Game and pause behavior.
- Connect game audio events to native playback, mixing and synchronization.
- Implement file-backed saves, backups and recovery. Verify progress after
  closing and reopening the application.
- Test controller reconnection, remapping, keyboard input and frame pacing.
- Add persistent settings, validated asset caching and actionable crash reports.
- Expand coverage across levels, transitions, enemies and abilities.

**Done when** a player can start a game, progress, save, quit and resume
through the standard UI.

### 6. Move to 64-bit hosts

Preserve 32-bit game addresses and fixed-layout records. Translate addresses
and function pointers at explicit host boundaries. Add size and offset
assertions, audit allocation and calling conventions, and isolate Linux-only
services. Compare the same gameplay cases against the i386 reference.

**Done when** the 64-bit build completes the opening section with equivalent
input, movement, rendering and save behavior.

### 7. Validate platforms and package releases

Build and test Windows x64, Linux x64 and macOS. Evaluate graphics support on
each platform. Add CI builds, clean-install tests, display settings and a
first-launch disc verification workflow. Test the full game before claiming
full coverage.

**Done when** each supported package runs on a clean machine with user-supplied
assets and contains only permitted project material.

## Regression tests

The [current tests](../../tests/test_port_renderer_e2e.py) report stick
delivery without requiring it. A frame with more than 1% visible pixels
can pass despite severe distortion. Keep these smoke tests and add separate
checks for gameplay and visual correctness.

| Check | Required evidence |
|---|---|
| Asset-free rendering | Synthetic packet produces the expected framebuffer pixels |
| Startup and loading | Normal menu appears and the requested world becomes active |
| Control handoff | Player receives stick values after the scripted restriction ends |
| Movement and collision | Direction changes with input, release stops movement and landing restores grounding |
| Scene fidelity | Selected local reference views agree at matched camera positions |
| Progression | Opening, death, restart and transition all succeed |
| Persistence | Save survives application restart |
| Stability | Extended play shows no crashes or unbounded memory growth |

For approved local runs, set `OPENTHIEVIUS_NATIVE_LAUNCHER`,
`OPENTHIEVIUS_SLY_ELF` and `OPENTHIEVIUS_SLY_DISC`. Start with
`OPENTHIEVIUS_TEST_LEVELS=0x0200`, then repeat with the default set of
`0x0101`, `0x0200` and `0x0300`. Report skipped tests separately.

## Preliminary effort estimates

These are planning estimates for dedicated development with retail test
material available. Revisit them after the first reproducible build and
control handoff. Some tasks overlap.

| Work | Estimated effort |
|---|---|
| Reproducible build | 1–3 days |
| Input routing | 2–7 days |
| World rendering | 2–6 weeks |
| Character animation | 1–4 weeks |
| Gameplay and collision | 2–6 weeks |
| Audio, video and saves | 3–8 weeks |
| 64-bit migration | 4–12 weeks |
| Platform and release validation | 4–12+ weeks |

The largest uncertainties are renderer fidelity, host ABI mismatches and
functions first reached later in the game.
