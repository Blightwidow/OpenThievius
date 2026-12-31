# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the mixer of the host's sound module (port/sly2/host/sound_mixer.cpp), on a disc made here: no game data."""
import math
import shutil
import struct
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"
SECTOR = 2048
STREAM_SECTOR, BRIGHT_SECTOR, VOICE_SECTOR, BANK_SECTOR = 4, 32, 48, 64
DRIVER = 0x524B5553

PROGRAM = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <chrono>
#include <thread>
#include "sound_mixer.h"

static FILE *g_disc;
static sly2::host::SoundMixer g_mixer([](uint32_t first, uint32_t count, void *buffer) {
    return fseek(g_disc, first * 2048L, SEEK_SET) == 0 && fread(buffer, 2048, count, g_disc) == count;
});

template <typename... Words> static int Send(int command, Words... words) {
    int payload[] = {static_cast<int>(words)..., 0};
    return g_mixer.command(command, payload, sizeof...(words) * 4);
}
static int Extension(int subcommand, int a = 0, int b = 0, int c = 0, int d = 0, int e = 0) { return Send(0x4C, DRIVER, subcommand, a, b, c, d, e); }

// the loudest left and right sample of the next frames
static void Peaks(const char *label, int frames = 4800) {
    static int16_t samples[2 * 96000];
    int left = 0, right = 0;
    for (int done = 0; done < frames; done += 480) g_mixer.render(samples + done * 2, 480);
    for (int index = 0; index < frames; index++) { left = abs(samples[index * 2]) > left ? abs(samples[index * 2]) : left;
                                                   right = abs(samples[index * 2 + 1]) > right ? abs(samples[index * 2 + 1]) : right; }
    printf("%s %s %s\n", label, left > 1000 ? "loud" : left > 10 ? "quiet" : "silent", right > 1000 ? "loud" : right > 10 ? "quiet" : "silent");
}
// the loudest sample of the next frames, on the left
static int Loudest(int frames = 960) {
    static int16_t samples[960];
    int loudest = 0;
    for (int done = 0; done < frames; done += 480) {
        g_mixer.render(samples, 480);
        for (int index = 0; index < 960; index += 2) loudest = abs(samples[index]) > loudest ? abs(samples[index]) : loudest;
    }
    return loudest;
}
static int Play(int bank, int sound, int volume = 1024) { return Send(0x5C, bank, 0, volume, 0, sound, 0, 0, 0, 0, 0, 7, 0); }
static int Stream(int flags) { return Send(0x68, DRIVER, 1, 24, STREAM_SECTOR, 1024, 0, 1, flags, 0); }

int main(int, char **arguments) {
    g_disc = fopen(arguments[1], "rb");
    const char *scenario = arguments[2];
    if (!strcmp(scenario, "stream")) {
        int stream = Stream(5);
        printf("ready %d\n", Extension(7, stream));
        Peaks("held");
        Extension(4, stream);
        Peaks("let go");
        Extension(6, stream, 1, 0, 0);
        Peaks("changing");
        Peaks("without slot 1");
        Send(9, 1, 0);
        Peaks("changing");
        Peaks("group at 0");
        Extension(2, stream);
        printf("playing %d\n", Extension(8, stream));
    } else if (!strcmp(scenario, "stream_end")) {
        int once = Stream(1), looped = Stream(5);
        Extension(4, once);
        Extension(4, looped);
        Peaks("both", 96000);
        printf("once %d looped %d\n", Extension(8, once) != 0, Extension(8, looped) != 0);
    } else if (!strcmp(scenario, "voice")) {
        int voice = Send(0x68, DRIVER, 1, 24, VOICE_SECTOR, 1024, 0, 2, 1, 0);
        Extension(4, voice);
        Peaks("first second", 48000);
        printf("playing %d\n", Extension(8, voice) != 0);
        Peaks("second second", 48000);
        printf("playing %d\n", Extension(8, voice) != 0);
    } else if (!strcmp(scenario, "bright")) {
        int loudest[2];
        for (int bright = 0; bright < 2; ++bright) {
            int voice = Send(0x68, DRIVER, 1, 24, bright ? BRIGHT_SECTOR : VOICE_SECTOR, 1024, 0, 2, 1, 0);
            Extension(4, voice);
            Loudest(480);  // the start of a sound is louder
            loudest[bright] = Loudest(9600);
            Extension(2, voice);
        }
        printf("%d %d\n", loudest[0], loudest[1]);
    } else if (!strcmp(scenario, "voice_length")) {
        int voice = Send(0x68, DRIVER, 1, 24, VOICE_SECTOR, 1024, 0, 2, 1, 0), frames = 0;
        static int16_t samples[20];
        Extension(4, voice);
        for (; Extension(8, voice) != 0; frames += 10) g_mixer.render(samples, 10);
        printf("%d\n", frames);
    } else if (!strcmp(scenario, "bank")) {
        int bank = Send(3, BANK_SECTOR, 0);
        printf("bank %d loops %d %d\n", bank, Send(0x1A, bank, 0), Send(0x1A, bank, 1));
        int once = Play(bank, 0), looped = Play(bank, 1);
        Peaks("both", 48000);
        printf("once %d looped %d\n", Send(0x19, once) != 0, Send(0x19, looped) != 0);
        Send(0x15, looped);
        Peaks("stopping");
        printf("looped %d missing %d\n", Send(0x19, looped) != 0, Play(bank, 99));
    } else if (!strcmp(scenario, "slow_tone")) {
        int slow = Play(Send(3, BANK_SECTOR, 0), 2);
        Peaks("slow", 9600);
        printf("playing %d\n", Send(0x19, slow) != 0);
    } else if (!strcmp(scenario, "stream_volume")) {
        int stream = Stream(5);
        Extension(4, stream);
        int full = Loudest();
        Extension(6, stream, 0, 512, 0);
        Loudest();
        printf("%d %d\n", full, Loudest());
    } else if (!strcmp(scenario, "sound_volume")) {
        int bank = Send(3, BANK_SECTOR, 0), first = Play(bank, 1);
        int full = Loudest();
        Send(0x22, first, -1, 1);
        Loudest();
        Play(bank, 1, 512);
        printf("%d %d\n", full, Loudest());
    } else if (!strcmp(scenario, "bend")) {
        static int16_t samples[20];
        int bank = Send(3, BANK_SECTOR, 0);
        for (int play = 0; play < 40; ++play) {
            int frames = 0;
            for (int sound = Play(bank, 3); Send(0x19, sound) != 0; frames += 10) g_mixer.render(samples, 10);
            printf("%d\n", frames);
        }
    } else if (!strcmp(scenario, "oscillator")) {
        static int16_t samples[20];
        int bank = Send(3, BANK_SECTOR, 0);
        for (int index = 4; index < 6; ++index) {
            int frames = 0;
            for (int sound = Play(bank, index); Send(0x19, sound) != 0; frames += 10) g_mixer.render(samples, 10);
            printf("%d\n", frames);
        }
    } else if (!strcmp(scenario, "wrong_data")) {
        printf("stream %d bank %d\n", Send(0x68, DRIVER, 1, 24, BANK_SECTOR, 1024, 0, 1, 5, 0), Send(3, STREAM_SECTOR, 0));
    } else if (!strcmp(scenario, "file")) {
        Extension(4, Stream(5));
        g_mixer.start(arguments[3], {});
        std::this_thread::sleep_for(std::chrono::milliseconds(300));
        fflush(nullptr);
        _Exit(0);  // as a crash does: nothing is closed
    }
    return 0;
}
"""


def adpcm_frame(flags):
    """28 samples of a square wave, half its period 14 samples, of about a quarter of full scale."""
    return bytes([1, flags]) + bytes([0x44] * 7 + [0xCC] * 7)


def make_stream():
    """Two channels: slot 0 to the left, slot 1 to the right, half a second at 32 kHz."""
    frames = 572
    channel = adpcm_frame(0) * frames
    header = struct.pack("<4s5I", b" KPV", len(channel), SECTOR, 0x2000, 32000, 2)
    header += struct.pack("<BBh", 127, 0, 270) + struct.pack("<BBh", 127, 1, 90)
    data = header.ljust(SECTOR, b"\0")
    for start in range(0, len(channel), 0x1000):
        data += channel[start:start + 0x1000].ljust(0x1000, b"\0") * 2
    return data


def make_voice(frame=adpcm_frame(0)):
    """One channel right after a header of 0x30 bytes, 1.1 seconds at 22050 Hz."""
    channel = frame * 866
    return (b"VAGp" + struct.pack(">4I", 0, 0, len(channel), 22050)).ljust(0x30, b"\0") + channel


def make_bank():
    """Sound 0 plays a sample once, sound 1 one that loops, sound 2 the first at a note above 60 written as a positive byte, sound 3 the first at a
    pitch at random, by up to all of what its tone allows: an octave below its note, two semitones above. Sounds 4 and 5 play it under a slow oscillator, as it is and upside down."""
    once = adpcm_frame(0) * 20 + adpcm_frame(1)
    looped = adpcm_frame(4) + adpcm_frame(0) * 20 + adpcm_frame(3)
    sounds = struct.pack("<BBhBBhI", 127, 0, 0, 1, 0, 0, 0) + struct.pack("<BBhBBhI", 127, 0, 0, 1, 0, 1, 8)
    sounds += struct.pack("<BBhBBhI", 127, 0, 0, 1, 0, 0, 16)
    sounds += struct.pack("<BBhBBhI", 127, 0, 0, 2, 0, 0, 24)
    sounds += struct.pack("<BBhBBhI", 127, 0, 0, 2, 0, 0, 40) + struct.pack("<BBhBBhI", 127, 0, 0, 2, 0, 0, 56)
    steps = struct.pack("<II", 1 << 24, 0) + struct.pack("<II", 1 << 24 | 24, 0) + struct.pack("<II", 1 << 24 | 48, 0)
    steps += struct.pack("<II", 27 << 24 | 100, 0) + struct.pack("<II", 1 << 24 | 72, 0)
    steps += b"".join(struct.pack("<II", 4 << 24 | record, 0) + struct.pack("<II", 1 << 24 | 72, 0) for record in (96, 120))
    # note -86, fine 66; envelope: up at once, held at full level, down at once
    tones = b"".join(struct.pack("<BBbBhBBBBHHHII", 0, 127, note, 66, 0, 0, 0, below, above, 0x80FF, 0x1FC0, 0, at, 0)
                     for note, below, above, at in ((-86, 0, 0, 0), (-86, 0, 0, len(once)), (120, 0, 0, 0), (-86, 12, 2, 0)))
    # oscillator 0 moves the pitch: a sine, its depth whole, a turn in 2048 / 240 seconds
    tones += b"".join(struct.pack("<4B2h2HI8x", 0, 4, 0, 1, 1024, 1024, upside_down, 0, 1 << 16) for upside_down in (0, 1))
    body = 0x40
    header = bytearray(body)
    header[0:4] = b"SBlk"
    struct.pack_into("<HHH", header, 0x16, 6, 9, 6)
    struct.pack_into("<II", header, 0x1C, body, body + len(sounds))
    struct.pack_into("<I", header, 0x34, body + len(sounds) + len(steps))
    block = bytes(header) + sounds + steps + tones
    return struct.pack("<6I", 3, 2, 24, len(block), 24 + len(block), len(once + looped)) + block + once + looped


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class SoundMixerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        disc = bytearray(BANK_SECTOR * SECTOR)
        stream = make_stream()
        disc[STREAM_SECTOR * SECTOR:STREAM_SECTOR * SECTOR + len(stream)] = stream
        bright = make_voice(bytes([1, 0]) + bytes([0xC4] * 14))  # the same samples, but every other one below zero: the highest sound there is
        disc[BRIGHT_SECTOR * SECTOR:BRIGHT_SECTOR * SECTOR + len(bright)] = bright
        voice = make_voice()
        disc[VOICE_SECTOR * SECTOR:VOICE_SECTOR * SECTOR + len(voice)] = voice
        disc += make_bank().ljust(8 * SECTOR, b"\0")
        (cls.build / "disc").write_bytes(disc)
        (cls.build / "program.cpp").write_text(PROGRAM)
        done = subprocess.run(["clang++", "-std=c++20", "-O1", "-w", "-DSTREAM_SECTOR=%d" % STREAM_SECTOR, "-DBANK_SECTOR=%d" % BANK_SECTOR,
                               "-DVOICE_SECTOR=%d" % VOICE_SECTOR, "-DBRIGHT_SECTOR=%d" % BRIGHT_SECTOR,
                               "-DDRIVER=%d" % DRIVER, "-I", str(HOST), str(cls.build / "program.cpp"), str(HOST / "sound_mixer.cpp"),
                               "-o", str(cls.build / "program")], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:2000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name, *more):
        done = subprocess.run([str(self.build / "program"), str(self.build / "disc"), name, *more], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def test_a_stream_waits_to_be_let_go_and_follows_its_slots_and_its_group(self):
        self.assertEqual(self.run_scenario("stream"), [
            "ready 1", "held silent silent", "let go loud loud", "changing loud loud", "without slot 1 loud silent", "changing loud silent",
            "group at 0 silent silent", "playing 0"])

    def test_a_stream_ends_unless_its_start_says_that_it_loops(self):
        self.assertEqual(self.run_scenario("stream_end"), ["both loud loud", "once 0 looped 1"])

    def test_a_line_of_speech_plays_for_as_long_as_its_samples_last(self):
        self.assertEqual(self.run_scenario("voice"), ["first second loud loud", "playing 1", "second second loud loud", "playing 0"])

    def test_a_line_of_speech_plays_at_the_rate_of_the_sound_processors_pitch(self):
        # 22050 Hz is 1881 4096ths of 48 kHz: 866 frames of 28 samples last 52802 frames of the output, and 52785 at 22050 Hz itself
        self.assertAlmostEqual(int(self.run_scenario("voice_length")[0]), 866 * 28 * 4096 / 1881, delta=10)

    def test_the_highest_sounds_are_softened_as_by_the_sound_processors_interpolation(self):
        # the kernel's weights at a sample itself: 0x59B3 less twice 0x1307, of 0x8000
        square, bright = map(int, self.run_scenario("bright")[0].split())
        self.assertAlmostEqual(bright / square, (0x59B3 - 2 * 0x1307) / 0x7F80, delta=0.01)

    def test_a_looping_bank_sound_goes_on_until_it_is_stopped(self):
        self.assertEqual(self.run_scenario("bank"), ["bank 1 loops 0 1", "both loud loud", "once 0 looped 1", "stopping loud loud", "looped 0 missing 0"])

    def test_a_tone_whose_note_is_a_positive_byte_plays_slowly(self):
        self.assertEqual(self.run_scenario("slow_tone"), ["slow loud loud", "playing 1"])

    def ratio_at_half_volume(self, scenario):
        full, half = map(int, self.run_scenario(scenario)[0].split())
        return half / full

    def test_a_stream_at_half_volume_has_a_quarter_of_the_amplitude(self):
        self.assertAlmostEqual(self.ratio_at_half_volume("stream_volume"), 0.25, delta=0.01)

    def test_a_sound_at_half_volume_has_a_quarter_of_the_amplitude(self):
        self.assertAlmostEqual(self.ratio_at_half_volume("sound_volume"), 0.25, delta=0.01)

    def test_a_pitch_at_random_stays_in_the_range_of_the_tone_and_uses_it(self):
        note = 48000 * 2 ** ((60 - 86 + 66 / 128) / 12)
        semitones = [12 * math.log2(21 * 28 * 48000 / int(frames) / note) for frames in self.run_scenario("bend")]
        self.assertTrue(-12.2 < min(semitones) < -8 and 1 < max(semitones) < 2.3, (min(semitones), max(semitones)))

    def test_an_oscillator_starts_at_the_top_of_a_tones_range_or_at_its_bottom(self):
        note = 48000 * 2 ** ((60 - 86 + 66 / 128) / 12)
        above, below = (12 * math.log2(21 * 28 * 48000 / int(frames) / note) for frames in self.run_scenario("oscillator"))
        self.assertTrue(1.8 < above < 2.1 and -12.1 < below < -11.5, (above, below))

    def test_sectors_that_hold_something_else_do_not_start(self):
        self.assertEqual(self.run_scenario("wrong_data"), ["stream 0 bank 0"])

    def test_the_sound_file_is_whole_when_the_program_dies(self):
        path = self.build / "sound.wav"
        self.run_scenario("file", str(path))
        with wave.open(str(path)) as sound:
            shape = (sound.getnchannels(), sound.getsampwidth(), sound.getframerate(), len(sound.readframes(10 ** 6)) == sound.getnframes() * 4,
                     sound.getnframes() > 4800)
        self.assertEqual(shape, (2, 2, 48000, True, True))


if __name__ == "__main__":
    unittest.main()
