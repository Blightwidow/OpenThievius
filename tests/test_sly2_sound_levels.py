# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for port/tools/sound_levels.py, on a disc and recordings made here: no game data."""

import array
import io
import math
import random
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "port" / "tools"))
import sound_levels  # noqa: E402

BANK, SPEECH = 1, 8


def noise(count, last):
    """ADPCM frames of noise, the last one with these flags."""
    chance = random.Random(count)
    return b"".join(bytes([3, last if index == count - 1 else 0]) + chance.randbytes(14) for index in range(count))


def make_disc():
    """A bank at sector 1 whose sound 0 has a pitch at random and a tone of volume 127, and a line of speech at sector 8."""
    samples = noise(120, 1)
    sound = struct.pack("<BBhBBhI", 127, 0, 0, 2, 0, 0, 0)
    steps = struct.pack("<IiIi", 27 << 24 | 100, 0, 1 << 24, 0)
    tone = struct.pack("<BBbBhBBBBHHHII", 0, 127, -72, 0, 0, 0, 0, 1, 1, 0x80FF, 0x1FC0, 0, 0, 0)
    header = bytearray(0x40)
    struct.pack_into("<II", header, 0x1C, 0x40, 0x40 + len(sound))
    struct.pack_into("<I", header, 0x34, 0x40 + len(sound) + len(steps))
    block = bytes(header) + sound + steps + tone
    bank = struct.pack("<6I", 3, 2, 24, len(block), 24 + len(block), len(samples)) + block + samples
    speech = noise(700, 0)
    voice = (b"VAGp" + struct.pack(">4I", 0, 0, len(speech), 22050)).ljust(0x30, b"\0") + speech
    return (b"\0" * 2048 + bank).ljust(SPEECH * 2048, b"\0") + voice.ljust(8 * 2048, b"\0")


def record(path, samples, rate, start, left, right, seconds=2):
    """A recording with the samples from a second on, played at a rate, each side at its volume."""
    frames = array.array("h", bytes(int(seconds * 48000) * 4))
    first = int(start * 48000)
    for frame in range(int((len(samples) - 1) * 48000 / rate)):
        place = frame * rate / 48000
        value = samples[int(place)] + (samples[int(place) + 1] - samples[int(place)]) * (place % 1)
        frames[(first + frame) * 2], frames[(first + frame) * 2 + 1] = int(value * left), int(value * right)
    with wave.open(str(path), "wb") as file:
        file.setparams((2, 2, 48000, 0, "NONE", ""))
        file.writeframes(frames.tobytes())


class SoundLevelsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.recording = Path(directory.name) / "sound.wav"
        self.disc = io.BytesIO(make_disc())

    def wanted(self, *log):
        return next(sound_levels.wanted_sounds(log, self.disc))

    def test_a_line_of_speech_is_found_with_its_place_and_its_volumes(self):
        _, _, rate, samples, silence, cents, _ = self.wanted(f"sound 68 ->1 @0.5: 524b5553 1 18 {SPEECH:x} 400 0 2 1 0")
        record(self.recording, samples, sound_levels.register_rate(rate), 0.6, 0.3, 0.15)
        like, late, _, left, right = sound_levels.Recording(self.recording).find(rate, samples[:9000], 0.5, 0.3, cents)
        self.assertTrue(like > 0.9 and abs(late - 0.1) < 0.001 and abs(left - 0.3) < 0.03 and abs(left / right - 2) < 0.05, (like, late, left, right))

    def test_a_tone_is_found_at_a_pitch_in_its_range(self):
        _, _, rate, samples, _, cents, _ = self.wanted(f"sound 03 ->1 @0.1: {BANK:x} 0", "sound 5c ->1 @0.5: 1 0 0 0 0 0 0 0 0 0 3 0")
        record(self.recording, samples, rate * 2 ** (60 / 1200), 0.51, 0.3, 0.3)
        like, _, cent, _, _ = sound_levels.Recording(self.recording).find(rate, samples, 0.5, 0.05, cents)
        self.assertTrue(like > 0.8 and abs(cent - 60) <= 10, (like, cent))

    def test_the_mixer_squares_the_product_of_the_volumes(self):
        *_, mixer = self.wanted(f"sound 03 ->1 @0.1: {BANK:x} 0", "sound 09 ->0 @0.2: 0 200", "sound 5c ->1 @0.5: 1 0 200 0 0 0 0 0 0 0 7 0")
        self.assertAlmostEqual(mixer[0], (0.5 * 0.5) ** 2 * math.sqrt(0.5), places=3)

    def test_an_angle_of_a_quarter_turn_is_one_side_alone(self):
        self.assertEqual([round(side, 6) for side in sound_levels.amplitudes(1.0, 1.0, 270)], [1.0, 0.0])


if __name__ == "__main__":
    unittest.main()
