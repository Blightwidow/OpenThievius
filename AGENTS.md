# Instructions for agents

This file is for AI agents (Claude, Codex or others) working in this repository. Read it
completely, then README.md, CONTRIBUTING.md, docs/LAYOUT.md and docs/policy/SOURCING.md. The
repository follows the structure of OpenRAC: keep it that way.

## What this repository is

The umbrella of the OpenThievius project: the game registry (`games/*/game.json`), the tools
that set up every game from your discs, the policies, and later the native PC port (`port/`).
The decompilations are sister repositories checked out beside this one: sly1-decomp
(`../sly1-decomp`, or `OPENTHIEVIUS_SOURCE_SLY1`) and sly2-decomp (`../sly2-decomp`, or
`OPENTHIEVIUS_SOURCE_SLY2`; GPL-3.0-or-later, not AGPL). Decompilation work happens there, under its
own AGENTS.md.

## Commands

| Command | What it does |
| --- | --- |
| `python3 tools/openthievius.py discs [PATH ...] [--full]` | which game and version each disc image is |
| `python3 tools/openthievius.py setup [GAME[/VERSION]] [--discs PATH ...]` | writes each retail boot executable into its project's `baserom/` (the prototype is skipped), links the toolchain |
| `python3 tools/openthievius.py tables [--check]` | regenerates the README tables from `games/*/game.json` |
| `python3 tools/openthievius.py check` | `game.json` against each project's `config/versions.json`, and the shared files |
| `python3 -m unittest discover -s tests` | the tools' tests (CI) |
| `python3 port/tools/sly2.py status [--version us\|eu] [--source DIR]` | what sly2-decomp matches, what is left and what stays assembly (committed reports only) |
| `python3 port/tools/sly2.py hostable [--source DIR] [--tsv FILE]` | matched Sly 2 C by what a host build needs: plain, shared asm helpers, blockers |
| `python3 port/tools/stage_sly2.py --source DIR --out DIR [--check]` | stage the plain C of sly2-decomp for a 64-bit host build and syntax-check it for x86-64 (decomp untouched) |
| `python3 port/tools/sly2.py services [--source DIR]` | how far the host kernel services (port/sly2/host/kernel.h) cover the system blockers the matched C references |
| `python3 port/tools/console_capture.py build\|run NAME --input FILE --seconds N\|compare NAME --log FILE` | runs the original game on your own emulator, without a window, from an input script of the port: pictures, sound, trace, save state; and lays both games side by side (all of it stays in the ignored scratch folder) |
| `python3 port/tools/sound_levels.py RECORDING.wav LOG [--bank SECTOR]` | finds the speech and bank sounds that a sound log of the port or of a capture names in its recording: when, how loud and how high each is heard |
| `python3 port/tools/level_sweep.py [ROW ...] \| --jobs [JOB ...]` | enters levels of Sly 2 in the port, or starts its jobs, several at once, and names stops and textures read from where they are not |
| `python3 port/tools/link_report.py --source DIR --out DIR [--stubs FILE] [--aliases FILE]` | symbols a link of the staged Sly 2 code would still lack, by category; traps for the missing functions, aliases for the linkage mismatches |
| `python3 port/tools/width_debt.py [--game sly1\|sly2] [--source DIR]` | 64-bit pointer debt of a decompilation: sites by kind and file (needs Clang) |
| `python3 tools/proprietary.py` | scans what git would commit for game data and proprietary material |
| `python3 tests/check_repository.py` | `proprietary.py`, licence headers, tables current (CI) |

## Rules

- **Derive everything ourselves** (docs/policy/SOURCING.md). Work from the retail executable of
  your own disc and public hardware documentation. Take nothing from anyone else: no code,
  symbol maps, splits, names or notes from other decompilations, ports or research on the Sly
  games, and no third-party code. Never Sony SDK source, samples or headers, never leaked or NDA
  material.
- **Approved project reuse.** OpenRAC's own work and the maintainer-approved `SlyC00per/sly1-nx`
  work may be used within their stated licenses, openly credited in `THIRD_PARTY_NOTICES.md`.
  The sly1-nx scope, revision and port-specific fit are recorded in
  `docs/port/SLY1_NX_REFERENCE.md`. Do not include game data or proprietary material.
- **Nothing from the prototype**: no code, data, names, signatures, types or file lists, and no
  tool that extracts them. What you write after looking at it must be entirely your own.
- **No proprietary material ever touches the repository**: disc images, executables, extracted
  data, build output, dumps, compilers or links to them, SDK headers. `tools/proprietary.py`
  (run by `tests/check_repository.py` and CI) checks this; never weaken it to get a file in.
- **Licence.** OpenThievius-authored work is AGPL-3.0-or-later. New source
  files start with `SPDX-License-Identifier: AGPL-3.0-or-later`. Credited
  OpenRAC files retain their upstream license; currently imported hostgen,
  common and runtime files are GPL-3.0-or-later (LICENSE.md,
  THIRD_PARTY_NOTICES.md).
- **Generated tables** are regenerated with `tools/openthievius.py tables`, never edited by hand.
- **Shared files** (`shared/files.json`) change in every copy at once.
- **English** everywhere. **Never delete what you did not create.**
- **The branch is `master`**, in every OpenThievius repository. Never rewrite its history and
  never force-push it.

## Commits

As in OpenRAC (CONTRIBUTING.md, "Commits"):

- Conventional Commits with a scope: `feat(tools): ...`, `docs(policy): ...`, `feat(sly1): ...`,
  `feat(port): ...`, `chore: ...`. The summary says what the change does or what is now true, in
  lower case, without a full stop.
- A prose body wrapped at 72 columns: what changed, why, and what you verified (the commands
  and what they printed).
- One logical change per commit, each leaving the tools and checks working.
- No `Co-authored-by:` trailers or other attribution lines for AI tools.
- Push and open pull requests only when asked.
