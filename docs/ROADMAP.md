# Roadmap

## Done

- [x] The organisation's two repositories, on `master`, under the AGPL-3.0-or-later.
- [x] `games/sly1/game.json`: the NTSC-U, PAL and prototype discs, with every checksum.
- [x] `tools/openthievius.py`: recognises your discs, sets up sly1-decomp, generates the README tables and checks the two repositories agree.
- [x] Both retail executables split by splat and rebuilt byte for byte.
- [x] **Matching:** every function of both versions, from exact C or original assembly: US 4,807/4,807; PAL 4,831/4,831. US data is 99.97% C; PAL data is partly still built from disassembly. See [sly1-decomp's roadmap](https://github.com/OpenThievius/sly1-decomp/blob/master/docs/ROADMAP.md).
- [x] **Asset research** ([sly1-decomp's DISC.md](https://github.com/OpenThievius/sly1-decomp/blob/master/docs/DISC.md)): disc layout and loading, level textures, objects, geometry, collision, animations and events, PAL language copies, and sound bank formats.
- [x] **Native port foundation:** CMake host build, SDL window and OpenGL renderer, decomp host generation, disc loading, input and save-card prompts. See [port status](port/README.md).

## In progress

- **Native port:** the host32 build reaches Paris gameplay with process-local menu input and renders sky, buildings, roofs and a small fragmented Sly silhouette. The image is badly distorted and incomplete; control and playability are unverified. Current blockers and evidence are in the [port roadmap](docs/port/ROADMAP.md) and [playable TODO](docs/port/PLAYABLE_TODO.md).

## Next

1. Correct native geometry, transforms, animation and material handling until the Paris scene matches the reference and Sly is legible.
2. Verify player control and a complete playable loop, then address audio and packaging.
3. Continue data matching and improve PAL data coverage alongside the port.
