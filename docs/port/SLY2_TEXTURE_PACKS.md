# Sly 2 texture packs

Replacement textures, as in OpenRAC: PNG files named by the hash of the texture they replace.
No game picture is ever part of the repository or of a shared pack's source: dump your own.

## Use

| Variable | What it does |
| --- | --- |
| `SLY2_DUMP_TEXTURES=DIR` | writes each texture the game draws to `DIR/<hash>.png`, once |
| `SLY2_TEXTURE_PACK=DIR` | draws `<hash>.png` files found under `DIR` (subfolders are free) in place of the originals |

A replacement may have any size up to 4096; keep the original's proportions. The graphics card
makes its mip levels. Alpha follows the console: 128 is opaque.

The hash is FNV-1a 64 over the width, the height and the RGBA texels after the palette is
applied (`port/renderer/texture_pack.cpp`), so the same picture with another palette has
another name.

## Limits

- Needs SDL 3.4 or later for PNG files.
- Only the graphics card draws them: `--scale 0` shows the originals.
- Textures read from a frame buffer are not replaced, and a texture whose texels change more
  than 4 times (a film, an effect) is left alone from then on.
- Files are read and decoded while the frame is drawn, without a cache: a large pack costs
  frames. OpenRAC's background loader and cache are the next step.
- PCSX2 texture packs are not read.
