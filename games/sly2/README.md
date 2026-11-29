# Sly 2: Band of Thieves (2004)

Decompiled in [sly2-decomp](https://github.com/OpenThievius/sly2-decomp), a
sister checkout beside OpenThievius (`../sly2-decomp`, or
`OPENTHIEVIUS_SOURCE_SLY2`). It is a work in progress and, unlike
sly1-decomp, is GPL-3.0-or-later.

| Version | Serial | Role |
|---|---|---|
| NTSC-U v1.00 | `SCUS_973.16` | primary target: the reference the C is matched against |
| PAL v2.01 (En, Fr, De, Es, It, Nl, Pt, Sv, No, Da, Fi) | `SCES_525.29` | checked: the same C against PAL's code |

[game.json](game.json) has every checksum. To set up the decompilation from
your discs:

```sh
python3 tools/openthievius.py setup sly2 --discs ~/path/to/discs
```

`setup` puts each executable in sly2-decomp's `work/elf/`; then run
`./setup.sh && make elf` there. Its binutils and compilers are downloaded by
its own `setup.sh`, not linked from `toolchains/`.
