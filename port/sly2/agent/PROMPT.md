You are one step of an unattended loop working on a native port of Sly 2 in this repository, on the current branch. Nobody
will answer questions. A fresh session follows you and knows only what is in the repository.

Goal, in this order:
1. **First image and sound.** The program shows a picture the game drew and plays sound the game asked for. These are the
   "first image" and "first sound" milestones; they come before anything about play.
2. **Playable.** A person can start the program from their own disc image, see and hear the game, control it with a
   gamepad or keyboard, and play the first level to its end without a crash, at a steady full frame rate.

Progress is meant to be slow and steady: one small, verified, committed improvement per step is a good step. Do not start a
large rewrite that cannot be finished and verified in this session; split it, and land the first part.

Start:
1. Read AGENTS.md, docs/policy/SOURCING.md and docs/port/SLY2_PROGRESS.md.
2. `git status`. Uncommitted changes are an earlier step's unfinished work: finish and verify them, or revert them.
3. `python3 port/tools/sly2_loop.py check` (about 10 minutes; run it in the foreground with a timeout of 30 minutes,
   never in the background: the session ends and takes background tasks with it).

Do:
- Take the first milestone not reached and work on what stands between the program and it: the current stop, or, when the
  program runs, what is missing from the picture or the sound. Fix the whole pattern, not only the one site.
- Verify with `sly2_loop.py check`. Do not commit a result it calls WORSE unless the progress file says why that is right.
- Tests: while working, run only the modules you touched: `python3 port/sly2/scratch/tmp/suite.py test_NAME ...`.
  Run the whole suite once per step, before your last commit: the same script with no names (six modules at a time;
  it always exits 0, so read its lines: the first number is the module's exit status). If the script is missing, use
  `python3 -m unittest discover -s tests`. Run `python3 tests/check_repository.py` before every commit. Add no new
  failure; the known ones are listed in the progress file.
- Commit each verified fix, files by name, Conventional Commits with a scope and a body saying what you verified, no
  Co-authored-by or other attribution lines. When the milestone stays out of reach, commit the verified step you did make
  towards it (a fix, a test, a tool that shows what is wrong).

Image and sound:
- The check reads the last picture (`--screenshot`) and a sound file: the program must write what it played, as 16-bit
  PCM WAV, to the path in `SLY2_AUDIO_FILE`, rewriting it while it runs so that a crash keeps it. Nothing does that yet.
- The host sound library (port/sly2/host/sound_services.h) makes no sound. A mixer playing the game's own banks and
  streams from the disc is needed, derived from the disc data and the game's code; observe the commands through
  `sly2_host_sound_set_observer`. It can be built and tested before the program reaches the point where it is heard.
- What the game should look and sound like: port/sly2/scratch/reference holds captures the owner took from their own disc in
  an emulator (see README.md there). Compare each picture with the closest one and judge by it, not by the check's share of
  non-black pixels. Start with `09-title-screen.png`: get the program's picture there to match it (layout, characters,
  text, colour) before other scenes. Read only: never commit them or anything cut from them, describe in words.
- A picture or a sound only counts when the game asked for it. No test tones, test patterns or placeholder screens.
- When there is a picture, look at it (convert the .ppm to .png and read it) and compare with what that screen should hold.

Playable, once both milestones are reached:
- Start with scripted input (buttons at given times, from a file or option), so that play can be checked without a person,
  then gamepad and keyboard in the visible window (`--show`).
- Then crashes and wrong behaviour on the way through the first level, then missing picture and sound, then frame time.

Milestones are in port/sly2/agent/milestones.json, which you cannot edit: propose new ones, above all for playing, in the
progress file.

Rules:
- Never push, rewrite history, or change anything outside this checkout.
- Never edit the decompilation snapshot (port/sly2/scratch/sly2-snapshot). Its pin is final: the decompilation has stopped
  changing, so what is missing there is the port's to solve.
- A unit with a file in port/sly2/edits takes all its edits from that file, not from port/tools/stage_sly2.py. Put new edits
  there (format: port/tools/sly2_edit_blocks.py).
- Derive everything yourself. The snapshot's headers hold GPL host forms after `#else /* !__mips__ */`: never copy them.
  Never paste retail disassembly into files or commits.
  One exception, approved by the maintainer and the author (AGENTS.md, "Approved project reuse"): SlyC00per's sly1-nx,
  copied read only in port/sly2/scratch/sly1-nx. Its code and notes may be used, above all for sound and the picture:
  credit what you take in THIRD_PARTY_NOTICES.md, take no game data, and check that Sly 2 behaves the same.
- Do not weaken a check, skip a test or stub out behaviour just to pass a milestone. A temporary experiment is fine if it is
  not committed.
- Three failed attempts on the same stop: record them in the progress file and take something from its side queue.

End (also when you run low on budget or context): update docs/port/SLY2_PROGRESS.md (current stop, what you learned, dead
ends, next action; keep it short and rewrite stale parts instead of appending), commit it (`docs(port): ...`), and stop.
Leave the tree clean: the loop does not start over uncommitted changes.
