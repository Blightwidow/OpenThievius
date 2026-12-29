#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The outer loop of the unattended Sly 2 port work: one fresh Claude Code session per step, until told to stop.

    python3 port/tools/sly2_agent.py [--model opus] [--budget 20] [--iterations 50] [--dry-run]

Each session reads port/sly2/agent/PROMPT.md and docs/port/SLY2_PROGRESS.md, so nothing has to survive in a context window.
Sessions cannot push (git's push URLs are rewritten to nowhere), have no MCP servers, and are denied the commands of
port/sly2/agent/settings.json. That is a guard against accidents, not a sandbox. To stop after the current step:
`touch port/sly2/scratch/loop/STOP`. The loop also stops after several steps without a new commit.
"""
import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
AGENT = ROOT / "port" / "sly2" / "agent"
LOOP = ROOT / "port" / "sly2" / "scratch" / "loop"
STOP = LOOP / "STOP"
LOCK = LOOP / "lock"


def git(*arguments):
    return subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def blocked_push_environment(base):
    """`base` plus git configuration that sends every push to an address that does not exist."""
    env = dict(base)
    prefixes = ("https://github.com/", "git@github.com:", "ssh://git@github.com/")
    env["GIT_CONFIG_COUNT"] = str(len(prefixes))
    for index, prefix in enumerate(prefixes):
        env["GIT_CONFIG_KEY_%d" % index] = "url.blocked://no-push/.pushInsteadOf"
        env["GIT_CONFIG_VALUE_%d" % index] = prefix
    return env


def session_environment(base):
    """What a session runs with: no push, the pinned checkout and temporary directory of the tests, and foreground commands long
    enough for a build and the test suite."""
    scratch = ROOT / "port" / "sly2" / "scratch"
    (scratch / "tmp").mkdir(parents=True, exist_ok=True)
    return dict(blocked_push_environment(base), OPENTHIEVIUS_SOURCE_SLY2=str(scratch / "sly2-snapshot"), TMPDIR=str(scratch / "tmp"),
                BASH_DEFAULT_TIMEOUT_MS="900000", BASH_MAX_TIMEOUT_MS="3600000")


def session_command(claude, model, budget):
    return [claude, "-p", (AGENT / "PROMPT.md").read_text(), "--model", model, "--permission-mode", "auto",
            "--strict-mcp-config", "--settings", str(AGENT / "settings.json"), "--max-budget-usd", str(budget)]


def run_session(command, log, limit):
    """The session's exit status, or None when it ran over `limit` seconds. Whatever it started dies with it."""
    with open(log, "w") as handle:
        process = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.STDOUT,
                                   env=session_environment(os.environ), start_new_session=True)
        try:
            return process.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            return None
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


def process_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def loop(step, head, iterations, stall, failures, pause, stopped=lambda: False, sleep=time.sleep, say=print):
    """Run `step(number)` until a stop condition. A step that fails (usage limit, crash) is retried after `pause` seconds; `stall`
    successful steps in a row without a new commit, or `failures` failed ones in a row, end the loop. Returns why it ended."""
    number = idle = failed = 0
    while number < iterations:
        if stopped():
            return "stop file"
        number += 1
        before = head()
        status = step(number)
        committed = head() != before
        say("step %d: status %s, %s" % (number, status, "committed" if committed else "no commit"))
        if committed:
            idle = 0
        elif status == 0:
            idle += 1
        failed = 0 if status == 0 else failed + 1
        if idle >= stall:
            return "%d steps without a commit" % idle
        if failed >= failures:
            return "%d failed steps in a row" % failed
        if status != 0 and number < iterations:
            sleep(pause)
    return "iteration limit"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--model", default="opus")
    parser.add_argument("--budget", type=float, default=20, help="dollars per step")
    parser.add_argument("--iterations", type=int, default=50)
    parser.add_argument("--stall", type=int, default=5, help="steps without a commit before stopping")
    parser.add_argument("--failures", type=int, default=40, help="failed steps in a row before stopping")
    parser.add_argument("--pause", type=int, default=900, help="seconds to wait after a failed step")
    parser.add_argument("--step-limit", type=int, default=4 * 3600, help="seconds a step may take")
    parser.add_argument("--claude", default=shutil.which("claude") or "claude")
    parser.add_argument("--dry-run", action="store_true", help="print the session command and do nothing")
    arguments = parser.parse_args(argv)

    command = session_command(arguments.claude, arguments.model, arguments.budget)
    if arguments.dry_run:
        print(" ".join(part if "\n" not in part else "<PROMPT.md>" for part in command))
        return 0
    if git("branch", "--show-current") in ("", "master", "main"):
        sys.exit("check out a work branch first")
    if git("status", "--porcelain"):
        sys.exit("commit or stash your changes first: the sessions commit and revert in this checkout")
    LOOP.mkdir(parents=True, exist_ok=True)
    if LOCK.exists() and process_alive(int(LOCK.read_text() or 0)):
        sys.exit("another loop is running (%s)" % LOCK)
    LOCK.write_text(str(os.getpid()))
    STOP.unlink(missing_ok=True)
    if shutil.which("caffeinate"):
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    logs = LOOP / "logs"
    logs.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    try:
        reason = loop(lambda number: run_session(command, logs / ("%s-%03d.log" % (stamp, number)), arguments.step_limit),
                      lambda: git("rev-parse", "HEAD"), arguments.iterations, arguments.stall, arguments.failures, arguments.pause,
                      stopped=STOP.exists, say=lambda text: print(text, flush=True))
    finally:
        LOCK.unlink(missing_ok=True)
    print("loop ended: %s. Logs in %s" % (reason, logs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
