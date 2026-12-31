# SPDX-License-Identifier: AGPL-3.0-or-later
"""A cache of compiler results for the host build of the staged Sly 2 game, keyed by content.

The whole game is some 5000 staged units and most builds change a few of them. A result is found again by the hash of everything
that decides it: the compiler's version, the command, the unit's text and the text of every file it includes, directly or not
(conditions ignored, so a file a condition leaves out counts too). It is used only when SLY2_OBJECT_CACHE names its directory
(port/tools/sly2_loop.py does); without it every call runs the compiler. Failures are not kept: they run again and say why.
"""
import functools
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

ENVIRONMENT = "SLY2_OBJECT_CACHE"
KEPT_SECONDS = 3 * 24 * 3600  # an entry no build used for this long is removed
INCLUDE = re.compile(rb'^[ \t]*#[ \t]*include[ \t]*(?:"([^"\n]+)"|<([^>\n]+)>|(\S))', re.MULTILINE)


@functools.lru_cache(maxsize=None)
def compiler_version(compiler):
    return subprocess.run([compiler, "--version"], capture_output=True, text=True).stdout


@functools.lru_cache(maxsize=None)
def file_facts(path, _modified, _size):
    """(hash of the text, the (name, whether quoted) of its includes; a name that a macro gives is None)."""
    text = Path(path).read_bytes()
    includes = [(None, False) if macro else ((quoted or angled).decode(errors="replace"), bool(quoted))
                for quoted, angled, macro in INCLUDE.findall(text)]
    return hashlib.sha256(text).hexdigest(), tuple(includes)


def facts_of(path):
    status = path.stat()
    return file_facts(str(path), status.st_mtime_ns, status.st_size)


def closure(unit, include_directories):
    """[(path, hash)] of the unit and every file it includes from the project's directories, or None when a macro names one.
    A system header is not listed: the compiler's version stands for it."""
    pending, found = [Path(unit)], {}
    while pending:
        path = pending.pop()
        if str(path) in found:
            continue
        digest, includes = facts_of(path)
        found[str(path)] = digest
        for name, quoted in includes:
            if name is None:
                return None
            for directory in ([path.parent] if quoted else []) + include_directories:
                if (directory / name).is_file():
                    pending.append(directory / name)
                    break
    return sorted(found.items())


def include_directories_of(command):
    return [Path(command[index + 1]) for index, word in enumerate(command[:-1]) if word == "-I"]


def key_of(command, unit):
    include_directories = include_directories_of(command)
    files = closure(unit, include_directories)
    if files is None:
        return None
    return hashlib.sha256(repr((compiler_version(command[0]), command, files)).encode()).hexdigest()


def run(command, unit, output=None, compile_unit=None, identity=""):
    """subprocess.run of a compiler `command` for `unit` that writes `output` (None: a check that writes nothing), or its kept result.
    `compile_unit` runs the command in another way; `identity` then tells its results from others of the same command."""
    command = [str(word) for word in command]
    directory = os.environ.get(ENVIRONMENT)
    key = key_of(command + ([identity] if identity else []), unit) if directory else None
    entry = Path(directory) / key[:2] / key if key else None
    if entry is not None and entry.exists():
        os.utime(entry)
        if output is not None:
            shutil.copyfile(entry, output)
        return subprocess.CompletedProcess(command, 0, "", "")
    done = (compile_unit or subprocess.run)(command, capture_output=True, text=True)
    if entry is not None and done.returncode == 0:
        entry.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=entry.parent)
        os.close(handle)
        if output is not None:
            shutil.copyfile(output, temporary)
        os.replace(temporary, entry)  # a build that is stopped leaves no half-written entry
    return done


def output_of_text(command, text):
    """(exit status, standard output) of a compiler `command` that reads the source `text` on its standard input, or the kept ones.
    The text names its includes in quotes. A failure is kept too: the status and the output are all the caller gets either way."""
    directory = os.environ.get(ENVIRONMENT)
    entry = None
    if directory:
        include_directories, files = include_directories_of(command), []
        for quoted, _, _ in INCLUDE.findall(text.encode()):
            path = next((folder / quoted.decode() for folder in include_directories if (folder / quoted.decode()).is_file()), None)
            files.append(closure(path, include_directories) if quoted and path else None)
        if None not in files:
            key = hashlib.sha256(repr((compiler_version(command[0]), command, text, files)).encode()).hexdigest()
            entry = Path(directory) / key[:2] / key
    if entry is not None and entry.exists():
        os.utime(entry)
        status, output = entry.read_text().split("\n", 1)
        return int(status), output
    done = subprocess.run(command, input=text, capture_output=True, text=True)
    if entry is not None:
        entry.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=entry.parent)
        with os.fdopen(handle, "w") as kept:
            kept.write("%d\n%s" % (done.returncode, done.stdout))
        os.replace(temporary, entry)
    return done.returncode, done.stdout


def prune(directory, now=None):
    """Remove the entries no build used for KEPT_SECONDS; returns how many."""
    limit = (now or time.time()) - KEPT_SECONDS
    old = [path for path in Path(directory).glob("??/*") if path.stat().st_mtime < limit]
    for path in old:
        path.unlink()
    return len(old)
