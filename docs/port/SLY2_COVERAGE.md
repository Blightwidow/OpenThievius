<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Sly 2 port: what has been seen to work

The unattended loop keeps this list (port/sly2/agent/PROMPT.md says how). States: `not tried`, `loads`, `starts`, `ends`, `broken: WHAT`.
"Moved" means that a script put the player near the place (`place`, `enter`, `restart`, `level`); "input" means buttons alone.

## Levels and missions

The game has 44 level rows. Only what is listed was tried; the jobs and tasks of the others are still to be read from the disc.

| Level row | Job, task | State | How, and what was seen |
| --- | --- | --- | --- |
| 0, the prologue | job 1671, to control in the first hall | ends | input, `start_new_game.txt` |
| 0 | first hall to task 1684 | ends | the owner played on to the den in Paris by hand, 2026-12-30; no script does it by input |
| 0 | tasks 1689 to 1711, the escape | ends | moved, `prologue_end.txt`: goes on to row 1 |
| 1, the episode selector | | loads | reached from the prologue's end |
| 2, the first Paris level | tasks 1752, 1754 and the briefing | ends | input after `level 2` |
| 2 | task 1756, the beacon | ends | moved, `first_paris_level.txt`: opens 1762 |
| 2 | job 1760, task 1762, the antenna | not tried | |
| 3 to 11, 13, 15 | | loads | `level ROW`, 50 to 58 s without input; row 5: the player falls from the start |
| 12 | | broken: stops while loading | something writes over the heap or the pair pool |
| 14 | | broken: stops in `UpdateSw` | a virtual call through a bad object |
| 16 to 43 | | not tried | |

## Minigames, moves, skills and gadgets

| Thing | State | How, and what was seen |
| --- | --- | --- |
| Sly: run, jump, climb, cane, rope from a jump | ends | input |
| Sly: pole, hook, ledge | not tried | since the landing target is read at host offsets |
| Pots and cases break and give coins | ends | |
| Carmelita shoots in the chase | ends | moved |
| Everything else | not tried | to be listed from the disc |

## Menus and saves

| Thing | State | How, and what was seen |
| --- | --- | --- |
| Save from the pause menu, resume from the title | ends | input |
| Load Game, autosave, New Game over a used slot | not tried | |
| Options: Invert Camera Left/Right | ends | input |
| Options: the other rows | not tried | |

## Textures and sound, by level

No level has been gone through yet. For each: the places looked at, what is wrong in the picture, the sound commands not handled.
