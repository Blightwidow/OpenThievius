# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compiles a unit of the game so that its divisions answer as the console's do.

The console's floating-point unit has no infinity and no "not a number": a division by zero gives the largest number, with the sign of
the two operands, and so does zero by zero. The game counts on it: it divides first and limits the result afterwards. On a host the same
line gives a number that no limit catches, and whatever is computed from it is never drawn or never moves.

C++ does not say which `/` divides floats, but the compiler's own intermediate text does. The unit is compiled to that text, each
division of single floats is given the console's answer where the host's is no number, and the text is compiled to the object.
"""
import hashlib
import re
import subprocess
from pathlib import Path

IDENTITY = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()  # part of the key of a kept object
EXPONENT = 0x7F800000  # all set: an infinity or not a number
LARGEST = 0x7F7FFFFF
SIGN = -0x80000000
OPERAND = r"[^\s,]+"
DIVISION = re.compile(rf"^(?P<indent> +)(?P<result>%[\w.]+) = fdiv float (?P<first>{OPERAND}), (?P<second>{OPERAND})(?P<rest>,.*)?$", re.MULTILINE)
ZEROS = {"0.000000e+00", "-0.000000e+00"}


def with_console_divisions(text):
    """The intermediate `text` with the console's answer for each division of floats that may have a zero under it."""
    count = 0

    def replaced(match):
        nonlocal count
        second = match["second"]
        if not second.startswith("%") and second not in ZEROS:
            return match[0]  # by a constant: the host's answer is a number
        count += 1
        name = "%%console.%d." % count
        lines = [
            f"{name}host = fdiv float {match['first']}, {second}{match['rest'] or ''}",
            f"{name}bits = bitcast float {name}host to i32",
            f"{name}exponent = and i32 {name}bits, {EXPONENT}",
            f"{name}none = icmp eq i32 {name}exponent, {EXPONENT}",
            f"{name}first = bitcast float {match['first']} to i32",
            f"{name}second = bitcast float {second} to i32",
            f"{name}signs = xor i32 {name}first, {name}second",
            f"{name}sign = and i32 {name}signs, {SIGN}",
            f"{name}large = or i32 {name}sign, {LARGEST}",
            f"{name}largest = bitcast i32 {name}large to float",
            f"{match['result']} = select i1 {name}none, float {name}largest, float {name}host",
        ]
        return "\n".join(match["indent"] + line for line in lines)

    return DIVISION.sub(replaced, text)


def compile_unit(command, **options):
    """subprocess.run of a compiler `command` with -c and -o OBJECT, with the console's divisions."""
    compiler, target = command[0], [word for word in command if word.startswith("--target=")]
    output = command[command.index("-o") + 1]
    first = [word for index, word in enumerate(command) if word != "-c" and word != "-o" and command[index - 1] != "-o"]
    done = subprocess.run([*first, "-S", "-emit-llvm", "-o", "-"], **options)
    if done.returncode:
        return done
    second = subprocess.run([compiler, *target, "-c", "-O0", "-w", "-x", "ir", "-", "-o", output], input=with_console_divisions(done.stdout), **options)
    return subprocess.CompletedProcess(command, second.returncode, second.stdout, done.stderr + second.stderr)
