// SPDX-License-Identifier: AGPL-3.0-or-later
// The mixer of the host's sound module: see sound_mixer.h. Envelope, Decoder, tone_rate, pan_gains and the steps of SoundVoice are adapted from
// sly1-nx, port/audio/audio.cpp at 3e882f249ab5e4684f98a7e5284eb64674210f03 (AGPL-3.0-or-later).

#include "sound_mixer.h"

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <cstring>

namespace sly2::host {
namespace {

enum Command {
    kInit = 0,
    kBankLoad = 0x03,
    kBankUnload = 0x06,
    kSetMasterVolume = 0x09,
    kPauseSound = 0x13,
    kContinueSound = 0x14,
    kStopSound = 0x15,
    kPauseGroup = 0x16,
    kContinueGroup = 0x17,
    kStopAllStreams = 0x18,
    kIsStillPlaying = 0x19,
    kDoesSoundLoop = 0x1A,
    kSetSoundParameters = 0x21,
    kFadeSound = 0x22,
    kExtension = 0x4C,
    kPlaySound = 0x5C,
    kExtensionWithData = 0x68,
};

enum Extension {
    kStreamStart = 1,
    kStreamStop = 2,
    kStreamPause = 3,
    kStreamContinue = 4,
    kStreamParameters = 5,
    kStreamSlot = 6,
    kStreamIsReady = 7,
    kStreamIsPlaying = 8,
    kStreamsStopAll = 10,
};

// which values a command that sets parameters carries
constexpr int kHasVolume = 1, kHasPan = 4, kHasPitch = 8;
// the same for a sound's start (SNDPLAY::grf)
constexpr int kStartHasVolume = 4, kStartHasPan = 8, kStartHasPitch = 0x10;
constexpr int kStreamLoops = 4;             // the start flag of the emitters the game never asks about
constexpr int kEverything = 0x10;           // the volume group over all the others
constexpr float kFullVolume = 1024.0f;
constexpr float kPitchUnitsPerSemitone = 127.0f;
constexpr int kTicksPerSecond = 240;
constexpr int kFramesPerTick = SoundMixer::kRate / kTicksPerSecond;
constexpr int kSectorBytes = 2048;
constexpr int kVoiceHeaderBytes = 0x30;
constexpr int kInterleave = 0x1000;
constexpr int kFrameBytes = 16;
constexpr int kFrameSamples = 28;
constexpr int kBlockSamples = kInterleave / kFrameBytes * kFrameSamples;
constexpr int kChunkFrames = 480;           // 10 ms, what the thread renders at a time
constexpr int kMaximumNotes = 16;
constexpr double kPitchOne = 4096.0;        // the sound processor's pitch for 48 kHz
constexpr double kFastestAdvance = 4.0;     // samples for each one played: the pitch goes up to 0x4000
constexpr int kMaximumChannels = 32;
// The amplitude of a stream and of a bank's sound at full volume, measured in recordings of the console (docs/port/SLY2_PROGRESS.md).
constexpr float kStreamGain = 0.5f;
constexpr float kSoundGain = 1.0f;

template <typename Number>
Number read_number(const std::uint8_t* bytes) {
    Number value;
    std::memcpy(&value, bytes, sizeof value);
    return value;
}

std::uint32_t read_big_endian(const std::uint8_t* bytes) {
    return static_cast<std::uint32_t>(bytes[0]) << 24 | static_cast<std::uint32_t>(bytes[1]) << 16 | static_cast<std::uint32_t>(bytes[2]) << 8 | bytes[3];
}

// The left and right gains of an angle in degrees: 0 ahead, 90 to the right, 270 to the left.
void pan_gains(float degrees, float& left, float& right) {
    const float side = std::sin(degrees * 3.14159265f / 180.0f);
    left = std::sqrt(0.5f * (1.0f - side));
    right = std::sqrt(0.5f * (1.0f + side));
}

// The samples of a sound for each one played: the sound processor's pitch register counts in 4096ths of its 48 kHz, so 22050 Hz plays as 22043.
double register_pitch(double rate) { return std::min(std::floor(rate * kPitchOne / SoundMixer::kRate) / kPitchOne, kFastestAdvance); }

// The amplitude of a volume, the product of all that apply: the sound processor's program squares it. Measured: a stream's slot at 0.8 is heard at 0.65,
// and sounds of the bank whose record and tone give 0.82, 0.68 and 0.55 at 0.67, 0.46 and 0.30.
float amplitude(float volume) { return volume * volume; }

float semitones(float count) { return std::pow(2.0f, count / 12.0f); }

// The rate of a tone's sample when it is played as note 60: the note at which it plays at 48 kHz is a negative byte and a fine part in 128ths.
// Six of the 1594 tones of the game's bank have a positive byte, 120, beside others of the same sample at 116 and 126: read as the note itself, it
// plays them as slowly as those.
float tone_rate(const std::uint8_t* tone) {
    const int note = static_cast<std::int8_t>(tone[2]);
    const float fine = static_cast<float>(tone[3]) / 128.0f;
    const float centre = static_cast<float>(std::abs(note)) + (note < 0 ? -fine : fine);
    return static_cast<float>(SoundMixer::kRate) * semitones(60.0f - centre);
}

// The last four samples of a sound and the value between them that the sound processor plays: each is weighted by a bell-shaped kernel, a windowed sine
// with 256 places between two samples, which takes away some of the highs. Fitted to a line of speech in a recording of the console, it leaves the same
// gain at all heights; a straight line between two samples was too bright.
struct Interpolator {
    float samples[4] = {};  // the oldest first

    void push(float sample) {
        std::copy(samples + 1, samples + 4, samples);
        samples[3] = sample;
    }
    float at(double phase) const {
        static const std::array<float, 2 * kPlaces> kernel = make_kernel();
        const int place = std::min(static_cast<int>(phase * kPlaces), kPlaces - 1);
        return samples[0] * kernel[kPlaces - 1 - place] + samples[1] * kernel[2 * kPlaces - 1 - place] + samples[2] * kernel[kPlaces + place] +
               samples[3] * kernel[place];
    }

private:
    static constexpr int kPlaces = 256;
    // the rising half of the bell; its highest value on the console is 0x59B3 of 0x8000
    static std::array<float, 2 * kPlaces> make_kernel() {
        std::array<float, 2 * kPlaces> kernel;
        constexpr double pi = 3.14159265358979;
        for (int index = 0; index < 2 * kPlaces; ++index) {
            const double distance = 2 * kPlaces - 1 - index + 0.5;
            const double window = 0.42 + 0.5 * std::cos(2 * pi * distance / 1023) + 0.08 * std::cos(4 * pi * distance / 1023);
            kernel[index] = static_cast<float>(std::sin(pi * distance * 2.048 / 1024) / distance * window);
        }
        const float scale = static_cast<float>(0x59B3) / 0x8000 / kernel.back();
        for (float& weight : kernel) {
            weight *= scale;
        }
        return kernel;
    }
};

// The sound processor's ADPCM: a shift and a filter, a flags byte, and 28 samples of four bits.
struct Decoder {
    int newer = 0, older = 0;
    void frame(const std::uint8_t* bytes, std::int16_t* samples) {
        static const int first[5] = {0, 60, 115, 98, 122}, second[5] = {0, 0, -52, -55, -60};
        const int shift = (bytes[0] & 0xF) > 12 ? 9 : bytes[0] & 0xF;
        const int filter = (bytes[0] >> 4) > 4 ? 0 : bytes[0] >> 4;
        for (int index = 0; index < kFrameSamples; ++index) {
            const int nibble = (bytes[2 + index / 2] >> ((index & 1) * 4)) & 0xF;
            int sample = static_cast<std::int16_t>(nibble << 12) >> shift;
            sample += (newer * first[filter] + older * second[filter] + 32) >> 6;
            sample = std::clamp(sample, -32768, 32767);
            samples[index] = static_cast<std::int16_t>(sample);
            older = newer;
            newer = sample;
        }
    }
};

// The sound processor's volume envelope from its two words. First: exponential attack (15), its shift (14-10) and step (9-8), the decay's shift (7-4), the
// sustain level (3-0). Second: exponential sustain (15), falling (14), its shift (12-8) and step (7-6), exponential release (5), its shift (4-0).
struct Envelope {
    enum Phase { Attack, Decay, Sustain, Release, Off };
    std::uint16_t first = 0, second = 0;
    int level = 0, phase = Attack, wait = 0;

    void release() {
        if (phase != Off) {
            phase = Release;
            wait = 0;
        }
    }
    bool silent() const { return phase == Off || (phase == Sustain && level == 0); }
    float next() {
        if (phase == Decay && level <= ((first & 0xF) + 1) * 0x800) {
            phase = Sustain;
        }
        int shift = 0, step = -8;
        bool exponential = true, falling = true;
        switch (phase) {
            case Off: return 0.0f;
            case Attack:
                exponential = (first & 0x8000) != 0;
                falling = false;
                shift = (first >> 10) & 0x1F;
                step = 7 - ((first >> 8) & 3);
                break;
            case Decay: shift = (first >> 4) & 0xF; break;
            case Sustain:
                exponential = (second & 0x8000) != 0;
                falling = (second & 0x4000) != 0;
                shift = (second >> 8) & 0x1F;
                step = falling ? -8 + ((second >> 6) & 3) : 7 - ((second >> 6) & 3);
                break;
            default:
                exponential = (second & 0x20) != 0;
                shift = second & 0x1F;
                break;
        }
        if (wait > 0) {
            --wait;
            return static_cast<float>(level) / 32767.0f;
        }
        int cycles = 1 << std::max(0, shift - 11);
        int change = step * (1 << std::max(0, 11 - shift));
        if (exponential && !falling && level > 0x6000) {
            cycles *= 4;
        }
        if (exponential && falling) {
            change = -((-change * level + 0x7FFF) >> 15);
        }
        level = std::clamp(level + change, 0, 0x7FFF);
        wait = cycles - 1;
        if (phase == Attack && level == 0x7FFF) {
            phase = Decay;
            wait = 0;
        } else if (phase == Release && level == 0) {
            phase = Off;
        }
        return static_cast<float>(level) / 32767.0f;
    }
};

}  // namespace

struct SoundBank {
    std::vector<std::uint8_t> block, samples;
    std::uint32_t sounds = 0, steps = 0;                       // how many
    std::uint32_t sounds_at = 0, steps_at = 0, tones_at = 0;   // where, in the block

    bool load(const SoundMixer::ReadSectors& read_sectors, std::uint32_t sector) {
        std::uint8_t head[kSectorBytes];
        if (!read_sectors(sector, 1, head)) {
            return false;
        }
        const auto block_at = read_number<std::uint32_t>(head + 8), block_bytes = read_number<std::uint32_t>(head + 12);
        const auto samples_at = read_number<std::uint32_t>(head + 16), sample_bytes = read_number<std::uint32_t>(head + 20);
        constexpr std::uint32_t limit = 0x1000000;  // far above the sound processor's 2 MiB: only a wrong sector goes past it
        if (block_at > limit || block_bytes > limit || samples_at > limit || sample_bytes > limit || block_bytes < 0x40) {
            return false;
        }
        const std::uint32_t bytes = std::max(block_at + block_bytes, samples_at + sample_bytes);
        std::vector<std::uint8_t> file((bytes + kSectorBytes - 1) / kSectorBytes * kSectorBytes);
        if (!read_sectors(sector, static_cast<std::uint32_t>(file.size() / kSectorBytes), file.data())) {
            return false;
        }
        block.assign(file.begin() + block_at, file.begin() + block_at + block_bytes);
        samples.assign(file.begin() + samples_at, file.begin() + samples_at + sample_bytes);
        if (std::memcmp(block.data(), "SBlk", 4) != 0) {
            return false;
        }
        sounds = read_number<std::uint16_t>(block.data() + 0x16);
        steps = read_number<std::uint16_t>(block.data() + 0x18);
        sounds_at = read_number<std::uint32_t>(block.data() + 0x1C);
        steps_at = read_number<std::uint32_t>(block.data() + 0x20);
        tones_at = read_number<std::uint32_t>(block.data() + 0x34);
        return sounds_at <= block_bytes && steps_at <= block_bytes && tones_at <= block_bytes && sounds * 12ull <= block_bytes - sounds_at &&
               steps * 8ull <= block_bytes - steps_at;
    }
    const std::uint8_t* sound(int index) const {
        return index >= 0 && static_cast<std::uint32_t>(index) < sounds ? block.data() + sounds_at + index * 12 : nullptr;
    }
    const std::uint8_t* tone(std::uint32_t offset) const {
        return tones_at + static_cast<std::uint64_t>(offset) + 24 <= block.size() ? block.data() + tones_at + offset : nullptr;
    }
};

struct SoundStream {
    struct Channel {
        float volume = 1.0f, pan = 0.0f;
        int slot = 0;
        Decoder decoder;
        std::vector<std::int16_t> samples = std::vector<std::int16_t>(kBlockSamples);
        Interpolator interpolator;
        float left = 0.0f, right = 0.0f;     // the gains the last frame had
    };
    std::uint32_t sector = 0, channel_bytes = 0, rate = 0;
    std::uint32_t first_byte = kSectorBytes;  // where the samples start, from the first sector
    std::vector<Channel> channels;
    float slot_volumes[6] = {1, 1, 1, 1, 1, 1}, slot_pans[6] = {};
    float volume = 1.0f, pan = 0.0f, pitch = 1.0f;
    int group = 0;
    bool loops = false, paused = false, over = false, heard = false;
    std::uint32_t block = 0;                 // the next block of every channel
    int sample = kBlockSamples, samples_in_block = kBlockSamples;
    double phase = 1.0;

    bool open(const SoundMixer::ReadSectors& read_sectors, std::uint32_t first_sector) {
        std::uint8_t head[kSectorBytes];
        if (!read_sectors(first_sector, 1, head)) {
            return false;
        }
        sector = first_sector;
        if (std::memcmp(head, "VAGp", 4) == 0) {
            return open_voice(head);
        }
        if (std::memcmp(head, " KPV", 4) != 0) {
            return false;
        }
        channel_bytes = read_number<std::uint32_t>(head + 4);
        rate = read_number<std::uint32_t>(head + 16);
        const auto count = read_number<std::uint32_t>(head + 20);
        if (read_number<std::uint32_t>(head + 8) != kSectorBytes || read_number<std::uint32_t>(head + 12) != 2 * kInterleave || count == 0 ||
            count > kMaximumChannels || rate < 4000 || rate > 96000 || channel_bytes < kFrameBytes) {
            return false;
        }
        channels.resize(count);
        for (std::uint32_t index = 0; index < count; ++index) {
            const std::uint8_t* entry = head + 24 + index * 4;
            channels[index].volume = static_cast<float>(entry[0]) / 127.0f;
            channels[index].slot = std::min<int>(entry[1], 5);
            channels[index].pan = static_cast<float>(read_number<std::int16_t>(entry + 2));
        }
        return true;
    }

    // a line of speech: one channel, whose frames follow a short header at once
    bool open_voice(const std::uint8_t* head) {
        channel_bytes = read_big_endian(head + 12);
        rate = read_big_endian(head + 16);
        if (rate < 4000 || rate > 96000 || channel_bytes < kFrameBytes) {
            return false;
        }
        first_byte = kVoiceHeaderBytes;
        channels.resize(1);
        return true;
    }

    bool next_block(const SoundMixer::ReadSectors& read_sectors) {
        if (block * static_cast<std::uint64_t>(kInterleave) >= channel_bytes) {
            if (!loops) {
                return false;
            }
            block = 0;
            for (Channel& channel : channels) {
                channel.decoder = Decoder();
            }
        }
        const std::uint32_t block_bytes = static_cast<std::uint32_t>(channels.size()) * kInterleave;
        const std::uint32_t position = first_byte + block * block_bytes;
        const std::uint32_t skipped = position % kSectorBytes;
        const std::uint32_t sectors = (skipped + block_bytes + kSectorBytes - 1) / kSectorBytes;
        std::vector<std::uint8_t> bytes(static_cast<std::size_t>(sectors) * kSectorBytes);
        if (!read_sectors(sector + position / kSectorBytes, sectors, bytes.data())) {
            return false;
        }
        const std::uint32_t frames = std::min<std::uint32_t>(kInterleave, channel_bytes - block * kInterleave) / kFrameBytes;
        for (std::size_t index = 0; index < channels.size(); ++index) {
            for (std::uint32_t frame = 0; frame < frames; ++frame) {
                channels[index].decoder.frame(&bytes[skipped + index * kInterleave + frame * kFrameBytes], &channels[index].samples[frame * kFrameSamples]);
            }
        }
        samples_in_block = static_cast<int>(frames) * kFrameSamples;
        sample = 0;
        ++block;
        return samples_in_block > 0;
    }

    void mix(const SoundMixer::ReadSectors& read_sectors, float* sum, int frames, float master) {
        if (paused || over) {
            return;
        }
        struct Gain { float left, right, left_step, right_step; };
        std::vector<Gain> gains(channels.size());
        for (std::size_t index = 0; index < channels.size(); ++index) {
            Channel& channel = channels[index];
            float left, right;
            pan_gains(channel.pan + pan + slot_pans[channel.slot], left, right);
            const float level = kStreamGain * amplitude(master * volume * channel.volume * slot_volumes[channel.slot]);
            if (!heard) {
                channel.left = level * left;
                channel.right = level * right;
            }
            gains[index] = {channel.left, channel.right, (level * left - channel.left) / static_cast<float>(frames),
                            (level * right - channel.right) / static_cast<float>(frames)};
            channel.left = level * left;
            channel.right = level * right;
        }
        heard = true;
        const double step = register_pitch(static_cast<double>(rate) * pitch);
        for (int frame = 0; frame < frames; ++frame) {
            for (; phase >= 1.0; phase -= 1.0) {
                if (sample >= samples_in_block && !next_block(read_sectors)) {
                    over = true;
                    return;
                }
                for (Channel& channel : channels) {
                    channel.interpolator.push(channel.samples[sample]);
                }
                ++sample;
            }
            for (std::size_t index = 0; index < channels.size(); ++index) {
                const Channel& channel = channels[index];
                const float value = channel.interpolator.at(phase);
                sum[frame * 2] += value * (gains[index].left += gains[index].left_step);
                sum[frame * 2 + 1] += value * (gains[index].right += gains[index].right_step);
            }
            phase += step;
        }
    }
};

// A low frequency oscillator, which moves the pitch of a sound's tones within the range each has (its bytes 8 and 9), as the random pitch of a step 27
// does. Its record: a number, what it moves (4 is the pitch), a byte that is always 0, its shape, the part of a turn that a square is up (of 2048), its
// depth (of 1024), flags, where it starts (of 2048 to a turn) and how far it goes in a 240th of a second (of 2^27). Fitted to recordings of the console:
// a sine starts at its top, flag 1 turns it upside down, and with flag 2 it starts at random.
struct Oscillator {
    enum Shape { None = 0, Sine = 1, Square = 2, Triangle = 4 };  // not known: 3 and 5, which do nothing here
    static constexpr int kPitch = 4;
    int shape = None;
    float depth = 0.0f, up = 0.5f;
    double place = 0.0, advance = 0.0;  // in turns; for each frame

    float at(int frame) const {
        const double turns = place + advance * frame, part = turns - std::floor(turns);
        switch (shape) {
            case Sine: return depth * static_cast<float>(std::cos(2 * 3.14159265358979 * part));
            case Square: return part < up ? depth : -depth;
            case Triangle: return depth * static_cast<float>(std::abs(4 * part - 2) - 1);
            default: return 0.0f;
        }
    }
};

struct SoundVoice {
    // a sample being played
    struct Note {
        std::uint32_t at = 0, loop_at = ~0u;
        float rate = 0.0f, volume = 1.0f, pan = 0.0f;
        float bend = 0.0f, below = 0.0f, above = 0.0f;  // the bend it started with, and the semitones that -1 and 1 are for it
        Decoder decoder;
        std::int16_t samples[kFrameSamples] = {};
        int sample = kFrameSamples;
        bool last_frame = false, over = false;
        double phase = 1.0;
        Interpolator interpolator;
        Envelope envelope;

        // the flags of a frame: 1 the last one, 2 go on from the loop's start, 4 the loop's start
        bool next(const SoundBank& bank) {
            if (sample >= kFrameSamples) {
                if (last_frame) {
                    if (loop_at == ~0u) {
                        return false;
                    }
                    at = loop_at;
                }
                if (at + static_cast<std::uint64_t>(kFrameBytes) > bank.samples.size()) {
                    return false;
                }
                const std::uint8_t* bytes = &bank.samples[at];
                if (bytes[1] & 4) {
                    loop_at = at;
                }
                last_frame = (bytes[1] & 1) != 0;
                if (last_frame && !(bytes[1] & 2)) {
                    loop_at = ~0u;
                }
                decoder.frame(bytes, samples);
                sample = 0;
                at += kFrameBytes;
            }
            interpolator.push(samples[sample++]);
            return true;
        }
    };

    std::shared_ptr<SoundBank> bank;
    std::uint32_t steps_at = 0, steps = 0, step = 0;
    std::int64_t round_start = -1;            // the step a round goes back to
    std::int64_t wait_frames = 0;
    bool waited = false;                      // the wait of the step at `step` is over
    float sound_volume = 1.0f, sound_pan = 0.0f;
    int group = 0;
    float volume = 1.0f, pan = 0.0f, pitch = 1.0f;
    float fade = 1.0f, fade_goal = 1.0f, fade_step = 0.0f;
    bool stops_at_fade_end = false, paused = false, over = false, released = false;
    std::vector<Note> notes;
    std::vector<std::unique_ptr<SoundVoice>> children;  // the sounds its steps started
    float child_volume = 1.0f;
    float bend = 0.0f;                        // of the tones to come, from -1 to 1: how much of the range each has below and above its note
    std::array<Oscillator, 4> oscillators;
    std::uint32_t* random_state = nullptr;
    int depth = 0;

    bool open(const std::shared_ptr<SoundBank>& from, int index, std::uint32_t* random) {
        const std::uint8_t* record = from ? from->sound(index) : nullptr;
        if (record == nullptr) {
            return false;
        }
        bank = from;
        random_state = random;
        sound_volume = static_cast<float>(record[0]) / 127.0f;
        group = record[1];
        sound_pan = static_cast<float>(read_number<std::int16_t>(record + 2));
        steps = record[4];
        const auto first = read_number<std::uint32_t>(record + 8);
        steps_at = bank->steps_at + first;
        return first <= bank->steps * 8u && steps * 8u <= bank->steps * 8u - first;
    }

    std::uint32_t random_below(std::uint32_t limit) {
        *random_state = *random_state * 1664525u + 1013904223u;
        return limit ? (*random_state >> 8) % limit : 0;
    }

    void play_tone(std::uint32_t offset) {
        const std::uint8_t* tone = bank->tone(offset);
        if (tone == nullptr || notes.size() >= kMaximumNotes) {
            return;
        }
        Note note;
        note.volume = static_cast<float>(std::min<int>(tone[1], 127)) / 127.0f;
        note.rate = tone_rate(tone);
        note.bend = bend;
        note.below = static_cast<float>(tone[8]);
        note.above = static_cast<float>(tone[9]);
        note.pan = static_cast<float>(read_number<std::int16_t>(tone + 4));
        note.envelope.first = read_number<std::uint16_t>(tone + 10);
        note.envelope.second = read_number<std::uint16_t>(tone + 12);
        note.at = read_number<std::uint32_t>(tone + 16);
        notes.push_back(note);
    }

    void play_child(std::uint32_t offset) {
        const std::uint8_t* data = bank->tone(offset);
        if (data == nullptr || children.size() >= 8 || depth >= 4) {
            return;
        }
        auto child = std::make_unique<SoundVoice>();
        child->depth = depth + 1;
        if (child->open(bank, read_number<std::int32_t>(data + 12), random_state)) {
            child->child_volume = static_cast<float>(read_number<std::int32_t>(data)) / 127.0f;
            children.push_back(std::move(child));
        }
    }

    void start_oscillator(std::uint32_t offset) {
        const std::uint8_t* record = bank->tone(offset);
        if (record == nullptr || record[0] >= oscillators.size() || record[1] != Oscillator::kPitch) {
            return;
        }
        Oscillator& oscillator = oscillators[record[0]];
        const auto flags = read_number<std::uint16_t>(record + 8);
        oscillator.shape = record[3];
        oscillator.up = static_cast<float>(read_number<std::int16_t>(record + 4)) / 2048.0f;
        oscillator.depth = static_cast<float>(read_number<std::int16_t>(record + 6)) / ((flags & 1) ? -1024.0f : 1024.0f);
        oscillator.place = ((flags & 2) ? random_below(2048) : read_number<std::uint16_t>(record + 10)) / 2048.0;
        oscillator.advance = read_number<std::uint32_t>(record + 12) / 134217728.0 / kFramesPerTick;
    }

    // the samples of a note for each frame, at a frame of those being mixed
    double advance_at(const Note& note, int frame) const {
        float bent = note.bend;
        for (const Oscillator& oscillator : oscillators) {
            bent += oscillator.at(frame);
        }
        bent = std::clamp(bent, -1.0f, 1.0f);
        return register_pitch(static_cast<double>(note.rate * semitones(bent * (bent < 0.0f ? note.below : note.above))) * pitch);
    }

    // The steps that are due. Kinds: 1 a tone, 4 an oscillator, 5 another sound of the bank, 21 and 22 the ends of a round, 25 and 39 one of the next groups of steps at
    // random (the argument's low byte says how many, the next how many steps each has), 26 a wait at random up to its argument, 27 a pitch at random for
    // the tones to come: up to so many hundredths of the semitones that a tone allows below (its byte 8) and above it (byte 9). In a recording of the
    // console, sounds with 100 hundredths of 1 and 3 semitones were heard from 75 hundredths of one below to 297 above. The others (the oscillators
    // of volume and pan, the ranges of kind 31) are not played yet.
    void run_steps(int frames) {
        wait_frames -= frames;
        for (int count = 0; step < steps && wait_frames <= 0 && count < 256; ++count) {
            const std::uint8_t* entry = bank->block.data() + steps_at + step * 8;
            const auto word = read_number<std::uint32_t>(entry);
            const auto delay = read_number<std::int32_t>(entry + 4);
            const std::uint32_t kind = word >> 24, argument = word & 0xFFFFFF;
            if (!waited && delay > 0) {
                waited = true;
                wait_frames += static_cast<std::int64_t>(delay) * SoundMixer::kRate / kTicksPerSecond;
                if (wait_frames > 0) {
                    break;
                }
            }
            waited = false;
            ++step;
            if (kind == 25 || kind == 39) {
                const std::uint32_t choices = argument & 0xFF, size = std::max<std::uint32_t>(1, (argument >> 8) & 0xFF);
                const std::uint32_t first = step + random_below(choices) * size;
                for (std::uint32_t chosen = first; chosen < std::min(first + size, steps); ++chosen) {
                    const auto choice = read_number<std::uint32_t>(bank->block.data() + steps_at + chosen * 8);
                    start_step(choice >> 24, choice & 0xFFFFFF);
                }
                step = std::min(steps, step + choices * size);
            } else if (kind == 26) {
                wait_frames += static_cast<std::int64_t>(random_below(argument + 1)) * SoundMixer::kRate / kTicksPerSecond;
            } else if (kind == 21) {
                round_start = step;
            } else if (kind == 22 && round_start >= 0) {
                step = static_cast<std::uint32_t>(round_start);
                wait_frames = std::max<std::int64_t>(wait_frames, SoundMixer::kRate / kTicksPerSecond);
            } else {
                start_step(kind, argument);
            }
        }
    }

    void start_step(std::uint32_t kind, std::uint32_t argument) {
        if (kind == 1) {
            play_tone(argument);
        } else if (kind == 4) {
            start_oscillator(argument);
        } else if (kind == 5) {
            play_child(argument);
        } else if (kind == 27) {
            bend = (static_cast<float>(random_below(2 * argument + 1)) - static_cast<float>(argument)) / 100.0f;
        }
    }

    void release() {
        released = true;
        for (Note& note : notes) {
            note.envelope.release();
        }
        for (auto& child : children) {
            child->release();
        }
    }

    void mix(float* sum, int frames, float master) {
        if (paused || over) {
            return;
        }
        if (!released) {
            run_steps(frames);
        }
        const float fade_from = fade;
        if (fade_step != 0.0f) {
            fade += fade_step * static_cast<float>(frames);
            if ((fade_step > 0.0f) == (fade >= fade_goal)) {
                fade = fade_goal;
                fade_step = 0.0f;
                over = stops_at_fade_end;
            }
        }
        const float gain_from = amplitude(fade_from), gain_change = (amplitude(fade) - gain_from) / static_cast<float>(frames);
        for (Note& note : notes) {
            float left, right;
            pan_gains(sound_pan + pan + note.pan, left, right);
            const float level = kSoundGain * amplitude(master * volume * sound_volume * note.volume);
            double advance = 0.0;
            for (int frame = 0; frame < frames && !note.over; ++frame) {
                if (frame % kFramesPerTick == 0) {
                    advance = advance_at(note, frame);
                }
                for (; note.phase >= 1.0 && !note.over; note.phase -= 1.0) {
                    note.over = !note.next(*bank);
                }
                const float envelope = note.envelope.next();
                note.over = note.over || (note.envelope.silent());
                if (!note.over) {
                    const float value = note.interpolator.at(note.phase) * envelope * level *
                                        (gain_from + gain_change * static_cast<float>(frame));
                    sum[frame * 2] += value * left;
                    sum[frame * 2 + 1] += value * right;
                    note.phase += advance;
                }
            }
        }
        std::erase_if(notes, [](const Note& note) { return note.over; });
        for (Oscillator& oscillator : oscillators) {
            oscillator.place += oscillator.advance * frames;
        }
        for (auto& child : children) {
            child->volume = volume * fade;
            child->pan = pan;
            child->pitch = pitch;
            child->mix(sum, frames, master * child->child_volume);
        }
        std::erase_if(children, [](const std::unique_ptr<SoundVoice>& child) { return child->over; });
        if (notes.empty() && children.empty() && (released || step >= steps)) {
            over = true;
        }
    }
};

SoundMixer::SoundMixer(ReadSectors read_sectors) : m_read_sectors(std::move(read_sectors)) {}
SoundMixer::~SoundMixer() { stop(); }

float SoundMixer::group_volume(int group) const {
    float volume = 1.0f;
    for (int each : {group, kEverything}) {
        const auto found = m_group_volumes.find(each);
        volume *= found != m_group_volumes.end() ? found->second : 1.0f;
    }
    return volume;
}

int SoundMixer::command(int command, const void* payload, int size) {
    std::int32_t words[16] = {};
    const int count = payload != nullptr ? std::min<int>(size / 4, 16) : 0;
    std::memcpy(words, payload, static_cast<std::size_t>(count) * 4);
    std::lock_guard<std::mutex> lock(m_mutex);
    const auto voice = m_voices.find(words[0]);
    const bool named = count > 0 && voice != m_voices.end();
    switch (command) {
        case kInit:
            m_streams.clear();
            m_voices.clear();
            m_banks.clear();
            m_group_volumes.clear();
            return 0;
        case kBankLoad: {
            auto bank = std::make_shared<SoundBank>();
            if (!bank->load(m_read_sectors, static_cast<std::uint32_t>(words[0]))) {
                return 0;
            }
            m_banks[m_next_bank] = bank;
            return m_next_bank++;
        }
        case kBankUnload: {
            const auto found = m_banks.find(words[0]);
            if (found != m_banks.end()) {
                std::erase_if(m_voices, [&](const auto& entry) { return entry.second->bank == found->second; });
                m_banks.erase(found);
            }
            return 0;
        }
        case kSetMasterVolume: m_group_volumes[words[0]] = static_cast<float>(words[1]) / kFullVolume; return 0;
        case kPauseSound:
        case kContinueSound:
            if (named) {
                voice->second->paused = command == kPauseSound;
            }
            return 0;
        case kStopSound:
            if (named) {
                voice->second->paused = false;
                voice->second->release();
            }
            return 0;
        case kPauseGroup:
        case kContinueGroup:  // a mask of the groups
            for (auto& entry : m_voices) {
                if (words[0] & (1 << (entry.second->group & 31))) {
                    entry.second->paused = command == kPauseGroup;
                }
            }
            return 0;
        case kStopAllStreams: m_streams.clear(); return 0;
        case kIsStillPlaying: return named && !voice->second->over ? words[0] : 0;
        case kDoesSoundLoop: {
            const auto found = m_banks.find(words[0]);
            const std::uint8_t* record = found != m_banks.end() ? found->second->sound(words[1]) : nullptr;
            return record != nullptr ? record[6] & 1 : 0;
        }
        case kSetSoundParameters:
            if (named) {
                if (words[1] & kHasVolume) voice->second->volume = static_cast<float>(words[2]) / kFullVolume;
                if (words[1] & kHasPan) voice->second->pan = static_cast<float>(words[3]);
                if (words[1] & kHasPitch) voice->second->pitch = semitones(static_cast<float>(words[4]));
            }
            return 0;
        case kFadeSound:  // to a volume in some ticks; a negative volume is silence and then the end
            if (named) {
                SoundVoice& fading = *voice->second;
                fading.stops_at_fade_end = words[1] < 0;
                fading.fade_goal = words[1] < 0 ? 0.0f : static_cast<float>(words[1]) / kFullVolume;
                const float frames = static_cast<float>(std::max(words[2], 1)) * kRate / kTicksPerSecond;
                fading.fade_step = (fading.fade_goal - fading.fade) / frames;
                if (fading.fade_step == 0.0f && fading.stops_at_fade_end) {
                    fading.over = true;
                }
            }
            return 0;
        case kPlaySound: return start_voice(words, count);
        case kExtension: return extension(words[1], words + 2, count - 2);
        case kExtensionWithData: return words[1] == kStreamStart ? start_stream(words + 3, count - 3) : 0;
        default: return 0;
    }
}

int SoundMixer::extension(int subcommand, const std::int32_t* words, int count) {
    if (subcommand == kStreamsStopAll) {
        m_streams.clear();
        return 0;
    }
    const auto found = count > 0 ? m_streams.find(words[0]) : m_streams.end();
    if (found == m_streams.end()) {
        return 0;
    }
    SoundStream& stream = *found->second;
    switch (subcommand) {
        case kStreamStop: m_streams.erase(found); return 0;
        case kStreamPause: stream.paused = true; return 0;
        case kStreamContinue: stream.paused = false; return 0;
        case kStreamParameters:
            if (words[1] & kHasVolume) stream.volume = static_cast<float>(words[2]) / kFullVolume;
            if (words[1] & kHasPan) stream.pan = static_cast<float>(words[3]);
            if (words[1] & kHasPitch) stream.pitch = semitones(static_cast<float>(words[4]));
            return 0;
        case kStreamSlot:
            if (words[1] >= 0 && words[1] < 6) {
                stream.slot_volumes[words[1]] = static_cast<float>(words[2]) / kFullVolume;
                stream.slot_pans[words[1]] = static_cast<float>(words[3]);
            }
            return 0;
        case kStreamIsReady: return 1;
        case kStreamIsPlaying:
            if (stream.over) {
                m_streams.erase(found);
                return 0;
            }
            return words[0];
        default: return 0;
    }
}

int SoundMixer::start_stream(const std::int32_t* words, int count) {
    if (count < 5) {
        return 0;
    }
    auto stream = std::make_unique<SoundStream>();
    if (!stream->open(m_read_sectors, static_cast<std::uint32_t>(words[0]))) {
        return 0;
    }
    stream->volume = static_cast<float>(words[1]) / kFullVolume;
    stream->pan = static_cast<float>(words[2]);
    stream->group = words[3];
    stream->loops = (words[4] & kStreamLoops) != 0;
    stream->paused = (words[4] & 1) != 0;  // the game lets it go once it has been told that the stream is ready
    m_streams[m_next_sound] = std::move(stream);
    return m_next_sound++;
}

int SoundMixer::start_voice(const std::int32_t* words, int count) {
    static std::uint32_t random_state = 12345;
    if (count < 11) {
        return 0;
    }
    const auto bank = m_banks.find(words[0]);
    auto voice = std::make_unique<SoundVoice>();
    if (bank == m_banks.end() || !voice->open(bank->second, static_cast<std::int16_t>(words[4] & 0xFFFF), &random_state)) {
        return 0;
    }
    const int flags = words[10];
    if (flags & kStartHasVolume) voice->volume = static_cast<float>(words[2]) / kFullVolume;
    if (flags & kStartHasPan) voice->pan = static_cast<float>(words[3]);
    if (flags & kStartHasPitch) voice->pitch = semitones(static_cast<float>(static_cast<std::int16_t>(words[8] & 0xFFFF)) / kPitchUnitsPerSemitone);
    m_voices[m_next_sound] = std::move(voice);
    return m_next_sound++;
}

void SoundMixer::render(std::int16_t* samples, int frames) {
    std::lock_guard<std::mutex> lock(m_mutex);
    m_sum.assign(static_cast<std::size_t>(frames) * 2, 0.0f);
    for (auto& entry : m_streams) {
        entry.second->mix(m_read_sectors, m_sum.data(), frames, group_volume(entry.second->group));
    }
    for (auto& entry : m_voices) {
        entry.second->mix(m_sum.data(), frames, group_volume(entry.second->group));
    }
    std::erase_if(m_voices, [](const auto& entry) { return entry.second->over; });
    for (std::size_t index = 0; index < m_sum.size(); ++index) {
        samples[index] = static_cast<std::int16_t>(std::clamp(m_sum[index], -32768.0f, 32767.0f));
    }
}

bool SoundMixer::start(const char* wave_path, Sink sink) {
    stop();
    m_sink = std::move(sink);
    if (wave_path != nullptr) {
        m_wave = std::fopen(wave_path, "wb");
        if (m_wave == nullptr) {
            return false;
        }
        m_wave_bytes = 0;
        write_wave(nullptr, 0);
    }
    m_stop = false;
    m_thread = std::thread([this] { run(); });
    return true;
}

void SoundMixer::stop() {
    m_stop = true;
    if (m_thread.joinable()) {
        m_thread.join();
    }
    if (m_wave != nullptr) {
        std::fclose(m_wave);
        m_wave = nullptr;
    }
}

void SoundMixer::run() {
    auto due = std::chrono::steady_clock::now();
    std::int16_t samples[kChunkFrames * 2];
    while (!m_stop) {
        render(samples, kChunkFrames);
        if (m_sink) {
            m_sink(samples, kChunkFrames);
        }
        if (m_wave != nullptr) {
            write_wave(samples, kChunkFrames);
        }
        due += std::chrono::microseconds(1000000LL * kChunkFrames / kRate);
        std::this_thread::sleep_until(due);
    }
}

// Appends the samples and brings the header's sizes up to date.
void SoundMixer::write_wave(const std::int16_t* samples, int frames) {
    m_wave_bytes += static_cast<std::uint32_t>(frames) * 4;
    struct {
        char riff[4] = {'R', 'I', 'F', 'F'};
        std::uint32_t riff_bytes;
        char kind[8] = {'W', 'A', 'V', 'E', 'f', 'm', 't', ' '};
        std::uint32_t format_bytes = 16;
        std::uint16_t format = 1, channels = 2;
        std::uint32_t rate = kRate, bytes_per_second = kRate * 4;
        std::uint16_t frame_bytes = 4, sample_bits = 16;
        char data[4] = {'d', 'a', 't', 'a'};
        std::uint32_t data_bytes;
    } header;
    header.riff_bytes = 36 + m_wave_bytes;
    header.data_bytes = m_wave_bytes;
    if (frames > 0) {
        std::fseek(m_wave, 0, SEEK_END);
        std::fwrite(samples, 4, static_cast<std::size_t>(frames), m_wave);
    }
    std::fseek(m_wave, 0, SEEK_SET);
    std::fwrite(&header, sizeof header, 1, m_wave);
    std::fflush(m_wave);
}

}  // namespace sly2::host
