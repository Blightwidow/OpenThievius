<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Sly 1 native graphics handoff

## Purpose

This is the short handoff for current native graphics work. It records the
active path, observed state, known blockers, and the next useful investigation.
Use [the history](SLY_GRAPHICS_HANDOFF_HISTORY.md) only when a dated experiment
or its evidence is needed. Historical conclusions may be superseded.

## Current state (2026-11-30)

The target is a native PC port with native OpenGL rendering. The direct host32
prototype compiles decompiled Sly C++ for Linux/i386 and does not execute the
retail MIPS program. It is an experimental bootstrap, not the shipping
architecture. The separate `port_native` path still contains guest-addressed
and console-device compatibility code; it is not the target gameplay route.
See [the port design](../DESIGN.md) for the architecture boundary.

The native SDL/OpenGL host reaches the Paris gameplay scene and submits
hundreds of world meshes. A headless OpenGL capture shows sky, buildings, and
rooftops, but the foreground geometry is badly distorted and obscures much of
the scene. Sly appears fragmented and is not confirmed controllable. The port
is not playable.

In the OpenGL build, VIF handling bypasses the VU1 outline (`0x26d`) and
particle (`0x110`) render passes so the stream can continue. Those effects are
currently omitted. This is a progress workaround, not a fully native
replacement of every rendering feature.

## Confirmed findings

- The capture for the isolated large roof draw resolves position references
to finite source vertices, and the captured model/camera matrices are finite.
  The investigation did not prove an index-mapping or global matrix bug.
- Alternate matrix, triangle-list, and repeated-reference strip-splitting
  experiments did not fix the visible roof shape. Do not change global matrix
  or primitive defaults without stronger evidence.
- The native mesh path still lacks validated model-lighting inputs and a
  complete player-pose path. Skinning remains diagnostic/guarded.
- Native display end-to-end checks are not yet automated. Build success and a
  nonblack frame do not establish correct scene composition or playability.

## Next graphics work

Trace one identified draw from the game's mesh/VU packet inputs through native
OpenGL primitive boundaries, material state, and final pixels. Use matched
frames and local captures. Keep the fix scoped to a confirmed data or state
mismatch; avoid speculative global transforms or topology changes.

Then add a headless end-to-end renderer check that uses a developer-supplied
ELF and ISO, verifies scene entry and capture output, and keeps game data and
captured reference images out of git. Track the host architecture evaluation
separately in [the playable TODO](PLAYABLE_TODO.md) and
[the design note](../DESIGN.md).

## Reading order

1. This file for the current graphics state and next step.
2. [Playable TODO](PLAYABLE_TODO.md) for bounded implementation work.
3. [Port design](../DESIGN.md) for architecture and host ABI constraints.
4. [Experiment history](SLY_GRAPHICS_HANDOFF_HISTORY.md) for prior evidence.

Build outputs, logs, and captures belong in the ignored build tree or another
local artifact directory. Do not put absolute workstation paths or game data
in tracked docs.
