You are one step of an unattended loop working on a native port of Sly 2 in this repository, on the current branch. Nobody
will answer questions. A fresh session follows you and knows only what is in the repository.

The game runs: the owner has played the prologue and the start of Paris, with picture, sound, input and saves. The goal now is a
game that is complete and right from the first screen to the credits, on the owner's own disc image:

1. **Fully playable.** Every episode, mission, minigame, boss and skill works, with nothing missing, no stop and no dead end.
2. **Every texture loads.** Nothing drawn blank, black, white, in the wrong colours, or not at all.
3. **The sound is the disc's own.** Everything the game asks for is heard, from the disc's data, and as the console plays it.

A stop or a dead end on the way through the game comes first. Otherwise take the three in turn: look at what the last commits
worked on, and take another one. One small, verified, committed improvement per step is a good step. Do not start a large
rewrite that cannot be finished and verified in this session; split it, and land the first part.

Start:
1. Read AGENTS.md, docs/policy/SOURCING.md, docs/port/SLY2_PROGRESS.md and docs/port/SLY2_COVERAGE.md.
2. `git status`. Uncommitted changes are an earlier step's unfinished work: finish and verify them, or revert them.
3. `SLY2_INPUT=$PWD/port/sly2/input/start_without_card.txt python3 port/tools/sly2_loop.py check --seconds 90` (run it in the
   foreground with a timeout of 30 minutes, never in the background: the session ends and takes background tasks with it).

Do:
- Take the next item from the coverage list or the progress file's "Next action", reach it with an input script, and fix what is
  wrong there. Fix the whole pattern, not only the one site: most faults so far were one object declared twice, or a private
  struct at the console's 32-bit offsets, and the same fault sits in other units.
- The check above only proves that the start of the game still works (9 of 9 for a long time now). It says nothing of the rest:
  prove your fix with a script that goes there and with what you saw. Still run the check, and do not commit a result it calls
  WORSE unless the progress file says why that is right.
- Tests: while working, run only the modules you touched: `python3 port/sly2/scratch/tmp/suite.py test_NAME ...`.
  Run the whole suite once per step, before your last commit: the same script with no names (six modules at a time;
  it always exits 0, so read its lines: the first number is the module's exit status). If the script is missing, use
  `python3 -m unittest discover -s tests`. Run `python3 tests/check_repository.py` before every commit. Add no new
  failure; the known ones are listed in the progress file. A test program killed at its start by the machine's security
  software is not a failure of the code: note it, do not rename, move or re-sign the program to get round it.
- Commit each verified fix, files by name, Conventional Commits with a scope and a body saying what you verified, no
  Co-authored-by or other attribution lines. When the goal of the step stays out of reach, commit the verified part you did
  (a fix, a test, a script that gets further, a tool that shows what is wrong).

The coverage list (docs/port/SLY2_COVERAGE.md) says what has been seen to work. It is the measure of this loop:
- Make it complete first: every level row (44), its jobs and tasks, the minigames and the skills, taken from what the game loads
  from the disc (`SLY2_TRACE_PLAY=1`, `SLY2_TRACE_SCRIPTS=1`, `level ROW`), not from memory. A few levels per step will do.
- States: `not tried`, `loads`, `starts`, `ends`, `broken: WHAT`. `ends` means that the objective was met and the game went on by
  itself to what follows. Give the script, the date and the evidence (a trace line, what the picture showed) with each state.
- Script words that move the player or change the task (`place`, `enter`, `restart`, `level`) are fine to get near a thing.
  Say so in the list, and distinguish it from played by input alone. The thing itself must be done with the controller's buttons.
- Keep the scripts in port/sly2/input, one for each thing that `ends`, so that a later step can run them again. When your change
  touches shared code, run a few of them again, and put back to `broken` what no longer works.

Playable:
- Order: the prologue from the first hall to its end by input, then the first Paris jobs, then episode by episode. When a
  mission resists three attempts, note it and go to the next one: `level ROW` and `restart TASK` reach later ones.
- Look at each kind of thing at least once, wherever it is found first: the three characters and their moves (climb, hang,
  hook, rope, rail, pole, crawl, pickpocket, stealth attack, throw, glide), the gadgets and skills bought or unlocked, and that
  they are still there after a save; coins and loot; the hub, its missions' starts and their order; vehicles, turrets, hacking,
  dance, chase, tailing, photograph and any other minigame; bosses; being hit, falling, dying and the return to the safe point;
  the episode's end and the start of the next.
- Menus: Load Game from the pause menu and from the title, autosave, New Game over a used slot, every row of Options.
- Hold Start to skip a scene, with an icon that fills while it is held. The game has no skip for scenes played by its engine, so
  they have to be run fast to their end, silently, so that whatever they set is set. Offer it only while a scene plays.
- Movies: none plays on the host (port/sly2/host/movie_services.cpp). Find out which ones the disc holds and when the game asks for
  them; they need a decoder written here from public documents, with their sound.
- Speed: 60 frames a second on a Steam Deck is the target. The figures of this machine do not prove it; keep the frame time from
  growing, and keep the code building for Linux.

Textures and picture:
- Look at pictures: `--screenshots DIRECTORY` keeps one a second (convert the .ppm to .png and read them). For each level in
  the coverage list look at several places, and list what is blank, flat, wrongly coloured, flickering or missing.
- Make the program tell you too: a trace that names, for each level, every texture and palette that a draw uses before anything
  was uploaded there, whose upload failed or was cut short, or whose format is not handled. A level is clean when the trace is empty
  and the pictures look right. `[warn] GPU GS` lines name what the graphics card's path does not do.
- To place a fault, compare with the software GS (`--scale 0`) and with the interpreter (`SLY2_INTERPRET_VU1=1`): the same fault in
  both means that the game's data or code is wrong before the drawing.
- What it should look like: capture the same moment from the emulator and compare (next section).

Sound:
- Every sound command the game sends must do what the console's sound library does with it: list with `SLY2_TRACE_SOUND=1` those
  that are ignored or approximated, per level, and close them. Known gaps are in the progress file (step kinds, movie sound, the
  answers to two extension commands).
- Compare with the disc, not by ear: the decoded samples of a bank or a stream must be the disc's exactly, at the right rate and
  loop points; pitch, volume, pan, envelope, reverb and the ducking of the music under speech must follow the commands and the
  console's public hardware documents. Test these on numbers. Check that speech runs to its end and matches its text, that music
  changes with the alert, and that nothing clicks, stays stuck, drops out or clips.
- Then compare whole scenes with a recording from the emulator (next section): which sounds play, when, how loud and how high.

Captures of the original game: make whatever you need, nobody will make them for you.
- port/sly2/scratch/reference/README.md says where the owner's emulator, its source, the console's BIOS and the disc are, and what is
  already captured. All of that is outside this checkout: read it, never write there. Work with a copy of the emulator's source, a
  build and a data folder of your own under port/sly2/scratch/emulator, with its own memory cards; refer to the BIOS where it is.
- Use the emulator's runner without a window (pcsx2-eerunner): it boots the disc, runs a number of frames, writes a picture every N
  frames, save states and dumps of what the graphics chip was sent. It lacks two things, to be added to your copy: the
  controller held from a script in this port's format (host/input_script.h), and the sound chip's output written as WAV (the source
  has a wave dump that only its development builds compile). Do that first when it is not there yet: it serves all three goals.
- One command should make a capture: a tool in port/tools that takes an input script and gives pictures, sound and a save state
  under port/sly2/scratch/reference/NAME, and one that puts them beside the port's for the same script. Keep save states at the start
  of missions, so that a later capture takes a minute. To get to a far place, write the same task or level into the game's memory
  as the port's script words do.
- Compare moments, not frame numbers: loading times differ. Say in README.md there how each capture was made.
- Do not open the emulator's window or play sound through the speakers: the owner may be using the machine. Stop what you started.
- The captures, save states, BIOS, disc and the emulator's code stay out of git, whole or in part: commit only your own tools, and
  describe in words what a capture shows. The emulator is there to watch the game run: take none of its code into the port.
- An emulator can be wrong too, above all in upscaled pictures and in timing. Where it and the disc's data or the public hardware
  documents disagree, say so. List under "To compare with the console" in the progress file only what this cannot settle.
- When the machine's security software stops your build of the emulator, say so in the progress file and go on without it.

A picture or a sound only counts when the game asked for it: no placeholders, test tones or invented replacements. A texture or a
sound that cannot be had is reported, not hidden.

port/sly2/agent is not yours to edit: propose changes to this prompt or to milestones.json in the progress file.

Rules:
- Never push, rewrite history, or change anything outside this checkout.
- Never use `--show` without `--card`: it opens the owner's own saves and settings. Give test runs a card folder under
  port/sly2/scratch, and do not build into build/sly2, which is the owner's copy and may be running.
- Never edit the decompilation snapshot (port/sly2/scratch/sly2-snapshot). Its pin is final: the decompilation has stopped
  changing, so what is missing there is the port's to solve. Bad names go in docs/port/SLY2_NAMING.md, for a later pull request.
- A unit with a file in port/sly2/edits takes all its edits from that file, not from port/tools/stage_sly2.py. Put new edits
  there (format: port/tools/sly2_edit_blocks.py). After a build, read its log for `typed edits skipped` and `unit left out`.
- Derive everything yourself. The snapshot's headers hold GPL host forms after `#else /* !__mips__ */`: never copy them.
  Never paste retail disassembly into files or commits. Commit no picture, sound, text or data of the game: the coverage list
  names things by number and in your own words.
  One exception, approved by the maintainer and the author (AGENTS.md, "Approved project reuse"): SlyC00per's sly1-nx,
  copied read only in port/sly2/scratch/sly1-nx. Its code and notes may be used, above all for sound and the picture:
  credit what you take in THIRD_PARTY_NOTICES.md, take no game data, and check that Sly 2 behaves the same.
- Do not weaken a check, skip a test or stub out behaviour just to call something done. A temporary experiment is fine if it is
  not committed.
- Three failed attempts on the same thing: record them in the progress file and take something else.

End (also when you run low on budget or context): update docs/port/SLY2_COVERAGE.md and docs/port/SLY2_PROGRESS.md (what is true now,
what you learned, dead ends, next action; keep it short and rewrite stale parts instead of appending), commit them
(`docs(port): ...`), and stop. Leave the tree clean: the loop does not start over uncommitted changes.
