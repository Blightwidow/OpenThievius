#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""How loud, how high and when the sounds that Sly 2 asked for are heard in a recording, of the port or of the original.

    sound_levels.py RECORDING.wav LOG [--disc IMAGE] [--first S] [--last S] [--offset S] [--likeness N] [--bank SECTOR]

LOG has the sound commands with their seconds: the port's output with SLY2_TRACE_SOUND=1 (the recording is SLY2_AUDIO_FILE), or `sound.log` beside a
capture's `sound.wav` (console_capture.py; the command that loads the bank is not in it, so give its sector, which the port's log has: `sound 03`).
The port's recording starts about 0.12 s before its log. Each line of speech and each tone of the bank's sounds is decoded from the disc and looked for shortly
after its command. A line of the output is one that was found:

    seconds, what (a stream's sector, or sound/step), likeness (1: nothing else is heard), how late, cents above its note, volume left and right (of 1),
    and what the port's mixer (host/sound_mixer.cpp) makes of the volumes the command, the groups and the bank give

Sounds that the game changes after their start, that loop or are hidden by louder ones are not found, or with a low likeness: trust those above 0.6.
The search runs at 6 kHz on the differences of neighbouring samples; the sound processor's interpolation takes up to a tenth of what is heard there.
"""

import argparse
import array
import math
import operator
import re
import struct
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SECTOR = 2048
RATE, SEARCH_RATE = 48000, 6000
STEP = RATE // SEARCH_RATE
LONGEST = 0.4  # seconds of a sound that are looked for
FILTERS = ((0, 0), (60, 0), (115, -52), (98, -55), (122, -60))
COMMAND = re.compile(r"sound ([0-9a-f]+) ->\S+ @([\d.]+):(.*)")
STREAM_GAIN, SOUND_GAIN = 0.5, 1.0  # as in sound_mixer.cpp


def decode(frames, most):
    """The samples of ADPCM frames up to the one that ends the sound, at most so many."""
    newer = older = 0
    samples = []
    for start in range(0, len(frames) - 15, 16):
        shift, (first, second) = frames[start] & 15, FILTERS[min(frames[start] >> 4, 4)]
        for index in range(28):
            nibble = frames[start + 2 + index // 2] >> 4 * (index & 1) & 15
            sample = (nibble - 16 * (nibble > 7) << 12 >> shift) + (newer * first + older * second + 32 >> 6)
            newer, older = max(-32768, min(32767, sample)), newer
            samples.append(newer)
        if frames[start + 1] & 1 or len(samples) >= most:
            break
    return samples


def at_rate(samples, step):
    """The mean of the samples in each piece of `step` samples."""
    total = [0.0]
    for sample in samples:
        total.append(total[-1] + sample)

    def up_to(place):
        index = min(int(place), len(samples) - 1)
        return total[index] + samples[index] * (min(place, len(samples)) - index)
    return [(up_to((index + 1) * step) - up_to(index * step)) / step for index in range(int(len(samples) / step))]


def differences(samples):
    return [after - before for before, after in zip(samples, samples[1:])]


def product(one, other):
    return sum(map(operator.mul, one, other))


def register_rate(rate):
    """The rate the sound processor plays at: its pitch counts in 4096ths of 48 kHz."""
    return int(rate * 4096 / RATE) * RATE / 4096


class Bank:
    """The tones of a bank's sounds (host/sound_mixer.h describes the format)."""

    def __init__(self, disc, sector):
        self.disc, self.start = disc, sector * SECTOR
        _, _, block_at, block_size, self.samples_at, _ = struct.unpack("<6I", self.read(0, 24))
        self.block = self.read(block_at, block_size)
        self.sounds, self.steps = struct.unpack_from("<II", self.block, 0x1C)
        self.tones, = struct.unpack_from("<I", self.block, 0x34)

    def read(self, place, size):
        self.disc.seek(self.start + place)
        return self.disc.read(size)

    def sound(self, number):
        """(volume, group, pan, [(step, tone, hundredths of its range that its pitch may be off)]) of a sound's tones that start with it."""
        volume, group, pan, count, _, _, first = struct.unpack_from("<BBhBBhI", self.block, self.sounds + 12 * number)
        tones, spread = [], 0
        for step in range(count):
            word, wait = struct.unpack_from("<Ii", self.block, self.steps + first + 8 * step)
            if wait > 0:
                break
            if word >> 24 == 27:
                spread = word & 0xFFFFFF
            elif word >> 24 == 1:
                tones.append((step, self.block[self.tones + (word & 0xFFFFFF):][:24], spread))
        return volume, group, pan, tones

    def samples(self, tone):
        """(rate, samples) of a tone."""
        note = struct.unpack_from("b", tone, 2)[0]
        fine = tone[3] / 128 * (1 if note < 0 else -1)
        rate = RATE * 2 ** ((60 - abs(note) + fine) / 12)
        return rate, decode(self.read(self.samples_at + struct.unpack_from("<I", tone, 16)[0], 0x10000), LONGEST * rate)


def read_speech(disc, sector):
    """(rate, samples) of the start of a line of speech, from its first loud sample on, and the seconds before that; None for other streams."""
    disc.seek(sector * SECTOR)
    data = disc.read(0x30 + 0x8000)
    if data[:4] != b"VAGp":
        return None
    size, rate = struct.unpack_from(">II", data, 12)
    samples = decode(data[0x30:0x30 + size], 1 << 30)
    loud = max(map(abs, samples)) / 10
    first = next(index for index, sample in enumerate(samples) if abs(sample) > loud)
    return rate, samples[first:first + int(rate)], first / rate


class Recording:
    def __init__(self, path):
        self.file = wave.open(str(path))
        self.seconds = self.file.getnframes() / RATE

    def sides(self, start, seconds):
        self.file.setpos(max(0, min(int(start * RATE), self.file.getnframes())))
        both = array.array("h", self.file.readframes(int(seconds * RATE)))
        return both[0::2], both[1::2]

    def find(self, rate, samples, start, late, cents):
        """(likeness, seconds late, cents, left, right) of the best place up to `late` seconds after `start`, for each pitch in `cents`."""
        pieces = [(cent, differences(at_rate(samples, register_rate(rate * 2 ** (cent / 1200)) / SEARCH_RATE))) for cent in cents]
        left, right = self.sides(start, late + len(samples) / rate * 2 ** (-min(cents) / 1200) + 0.01)
        heard = differences(at_rate([one + other for one, other in zip(left, right)], STEP))
        best = (0, 0, 0, None)
        for cent, piece in pieces:
            own = product(piece, piece)
            for place in range(min(int(late * SEARCH_RATE), len(heard) - len(piece))):
                there = heard[place:place + len(piece)]
                like = product(piece, there) / math.sqrt(max(own * product(there, there), 1))
                if like > best[0]:
                    best = like, place, cent, piece
        like, place, cent, piece = best
        if piece is None:
            return None
        own, volumes = product(piece, piece), (0, 0)
        for moved in range(max(place * STEP - STEP, 0), place * STEP + STEP + 1):  # to the sample
            sides = [product(piece, differences(at_rate(side[moved:moved + (len(piece) + 1) * STEP], STEP))) / own for side in (left, right)]
            volumes = max(volumes, sides, key=sum)
        return like, place / SEARCH_RATE, cent, *volumes


def amplitudes(gain, volume, degrees):
    """Left and right, as the mixer makes them of a volume and an angle."""
    side = math.sin(math.radians(degrees))
    return tuple(gain * volume ** 2 * math.sqrt((1 + sign * side) / 2) for sign in (-1, 1))


def words_of(text):
    return [int(word, 16) for word in text.split()]


def wanted_sounds(log, disc, bank=None):
    """(seconds, name, rate, samples, seconds of silence before them, cents to try, (left, right) of the mixer) for each command that starts one."""
    groups, banks = {}, [Bank(disc, bank)] if bank else []
    for line in log:
        found = COMMAND.match(line)
        if not found:
            continue
        command, seconds, words = int(found[1], 16), float(found[2]), words_of(found[3])
        if command == 0x03:
            banks.append(Bank(disc, words[0]))
        elif command == 0x09:
            groups[words[0]] = words[1] / 1024
        elif command == 0x68:
            # the sector is the first word after the three of the command that names a line of speech
            speech = [(word, stream) for word in words[3:] if 0 < word < 0x200000 and (stream := read_speech(disc, word))]
            if speech:
                (sector, (rate, samples, silence)), everything = speech[0], groups.get(2, 1) * groups.get(16, 1)
                yield seconds, f"{sector:x}", rate, samples, silence, [0], amplitudes(STREAM_GAIN, everything, 0)
        elif command == 0x5C and banks:
            volume, group, pan, tones = banks[-1].sound(words[4])
            flags, pitch = words[10], words[8] & 0xFFFF
            volume = volume / 127 * (words[2] / 1024 if flags & 4 else 1) * groups.get(group, 1) * groups.get(16, 1)
            pan += words[3] if flags & 8 else 0
            asked = (pitch - 0x10000 * (pitch > 0x7FFF)) / 127 if flags & 16 else 0
            for step, tone, spread in tones:
                rate, samples = banks[-1].samples(tone)
                lowest, highest = -tone[8] * spread, tone[9] * spread
                cents = [0] if lowest == highest else range(lowest, highest + 1, 10)
                yield (seconds, f"{words[4]:x}/{step}", rate * 2 ** (asked / 12), samples, 0, cents,
                       amplitudes(SOUND_GAIN, volume * tone[1] / 127, pan + struct.unpack_from("<h", tone, 4)[0]))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("recording", type=Path)
    parser.add_argument("log", type=Path)
    parser.add_argument("--disc", type=Path, default=ROOT / "port/sly2/scratch/sly2-us.iso")
    parser.add_argument("--first", type=float, default=0, help="second of the log to start at")
    parser.add_argument("--last", type=float, default=math.inf, help="second of the log to stop at")
    parser.add_argument("--offset", type=float, default=0, help="seconds the recording is ahead of the log")
    parser.add_argument("--likeness", type=float, default=0.5, help="the least that is printed (0.5)")
    parser.add_argument("--bank", type=lambda text: int(text, 16), help="the sector of the bank, for a log without its loading")
    options = parser.parse_args()
    recording = Recording(options.recording)
    print("seconds  what     like  late   cents   left  right   mixer")
    with open(options.disc, "rb") as disc, open(options.log, errors="replace") as log:
        for seconds, name, rate, samples, silence, cents, mixer in wanted_sounds(log, disc, options.bank):
            if not options.first <= seconds <= options.last or max(mixer) < 0.01:
                continue
            start = max(seconds + options.offset + silence - 0.02, 0)
            if start + 0.2 > recording.seconds or not samples:
                continue
            found = recording.find(rate, samples, start, 0.4 if "/" not in name else 0.08, cents)
            if found and found[0] >= options.likeness:
                like, late, cent, left, right = found
                print(f"{seconds:7.2f}  {name:7s}  {like:.2f}  {late - 0.02:5.3f}  {cent:+4d}  {left:.3f}  {right:.3f}  {mixer[0]:.3f} {mixer[1]:.3f}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
