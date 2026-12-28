<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Native port

The goal is a native Sly 1 PC build using the decompiled game source and
assets from the player's own disc. Start with the
[implementation plan](../docs/port/NATIVE_PC_PLAN.md) for the current pin,
evidence and acceptance criteria.

## Build and run

The Linux/i386 SDL3 launcher is the development baseline. Follow the build
commands and local dependency notes in the plan. The verified historical
baseline used decomp `91de6fc6`. Migration to `5026fbf02` is in progress and
its native link and gameplay remain unverified.

The launcher target is `port_native_sdl_host32`. The executable takes the
US retail ELF and ISO or BIN as its two arguments. Keep all retail files,
generated sources and captures outside version control.

## Architecture

Compile staged decompiled C++ for the host, with port-only adaptations in
`port/`. SDL3 handles the window and input, and native OpenGL handles
world rendering. The separate `port_native` guest runtime and VU
interpreter are diagnostic infrastructure. See [design](../docs/port/DESIGN.md)
and [asset preparation](../docs/port/ASSETS.md).

Automated game runs require approval under [CONTRIBUTING](../CONTRIBUTING.md).
Run the asset-free repository checks before requesting a game run.

## Documentation

- [Implementation plan and verification](../docs/port/NATIVE_PC_PLAN.md)
- [Approved reuse and credits](../docs/port/SLY1_NX_REFERENCE.md)
- [Historical investigations](../docs/port/history/README.md)
