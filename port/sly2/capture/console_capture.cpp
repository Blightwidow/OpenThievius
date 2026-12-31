// SPDX-License-Identifier: AGPL-3.0-or-later
// Runs the original game from an input script of the port, to compare the two. It is no part of the port: port/tools/console_capture.py
// compiles it into the owner's own copy of the PCSX2-based emulator that port/sly2/scratch/reference/README.md names, and calls it.
//
// The game's own function that reads the controller, scePadRead, is made to pass through a few instructions of ours in memory the game does
// not use. They count the reads, so that a script's times mean the same here as in the port (host/input_script.h), and call one function of the
// game when asked to: that is how `level`, `restart` and `place` work. A save state holds the change, and goes on counting. The two functions that send
// a command to the sound chip's program leave a copy of it for sound.log in the same way.
//
// Settings come from the environment (the tool sets them): CAPTURE_DIRECTORY, CAPTURE_SCRIPT, CAPTURE_FRAMES, CAPTURE_EVERY (frames between
// pictures, 0 for none), CAPTURE_FROM (a state to start from), CAPTURE_STATE (where to write one at the end), CAPTURE_WATCH (words of the memory to
// log with each picture: "0x3E138C+0xF04 0x2DE50C", where each + follows the pointer read so far).

#include "console_capture.h"
#include "input_script.h"

#include "GS/GS.h"
#include "MTGS.h"
#include "Memory.h"
#include "R5900.h"
#include "SIO/Pad/Pad.h"
#include "SIO/Pad/PadBase.h"
#include "SIO/Pad/PadDualshock2.h"
#include "VMManager.h"

#include "common/Error.h"

#ifdef __APPLE__
#include <CoreFoundation/CoreFoundation.h>
#endif

#include <algorithm>
#include <array>
#include <atomic>
#include <bit>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <map>
#include <mutex>
#include <sstream>
#include <string>
#include <vector>

void (*g_capture_sound)(int left, int right) = nullptr;  // called by the mixer for each sample of the console's output (Mixer.cpp of the copy)

namespace {

using openrac::platform::Button;
using openrac::platform::Pad;

// The US disc (SCUS-97316): addresses from sly2-decomp's symbols, offsets from its headers.
constexpr u32 kReadController = 0x002432D0;    // scePadRead
constexpr u32 kRequestTransition = 0x0022B490;
constexpr u32 kRestartAtTask = 0x001651D8;     // RestartAtTaskOid
constexpr u32 kWorld = 0x003DD490;             // g_sw
constexpr u32 kCamera = 0x002DDF40;            // g_cm
constexpr u32 kClockSeconds = 0x002DDF0C;      // CLOCK::tReal of g_2dded0
constexpr u32 kLevelTable = 0x003E1C40;        // g_alevelid, a pointer
constexpr u32 kLevelCount = 0x003E1C38;        // g_clevel
constexpr u32 kWorldTasks = 0x3B00;            // SW::dlTask: the tasks that are open
constexpr u32 kWorldLevel = 0x3C80;
constexpr u32 kWorldFocus = 0x3EFC;            // SW::ppoFocusBase: the player
constexpr u32 kCameraPlace = 0x90;             // CM::mat, row 3
constexpr u32 kObjectVtable = 0xC, kObjectNumber = 0x18, kObjectFrame = 0x60;  // LO; the frame's world matrix is at 0x40 of it
constexpr u32 kTaskState = 0x54, kTaskJob = 0x7C, kTaskNext = 0x88, kTaskLevel = 0xBC;
constexpr u32 kSlotSize = 8, kTranslateSlot = 29;
constexpr u32 kLevelSize = 0x40;
constexpr int kDefaultSpawn = 0x189;

// Our instructions and their data, below the game's program.
constexpr u32 kPatch = 0x000F8000, kPatchEnd = 0x000F8200;
constexpr u32 kReads = 0x000F8100, kFunction = 0x000F8104, kArguments = 0x000F8110;  // of 16 bytes each
constexpr int kArgumentCount = 6;
// The functions that send the sound chip's program a command, and what we keep of each: its number, its size and the first words it carries.
constexpr u32 kSendSoundAndWait = 0x002325E0, kSendSound = 0x00232838;
constexpr u32 kSoundPatches = 0x000F8200, kSoundPatchSize = 0x100, kSoundCount = 0x000F8108;
constexpr u32 kSoundRing = 0x000F9000, kSoundsKept = 256, kSoundSize = 64, kSoundWords = 12;

constexpr u32 kMainMemory = 0x02000000;
constexpr int kReadsBetweenLines = 60;
constexpr int kSampleRate = 48000;

bool holds_address(u32 value) { return value >= 0x00100000 && value < kMainMemory && value % 4 == 0; }
u32 word(u32 address) { return address < kMainMemory ? memRead32(address) : 0; }
float number(u32 address) { return std::bit_cast<float>(word(address)); }

struct Call {
    u32 function = 0;
    std::array<std::array<u32, 4>, kArgumentCount> arguments{};

    void set(int index, s32 value) {
        const u32 sign = value < 0 ? 0xFFFFFFFFu : 0;
        arguments[static_cast<std::size_t>(index)] = {static_cast<u32>(value), sign, sign, sign};
    }
};

// The few instructions the patch needs.
enum Register : u32 { kZero = 0, kA0 = 4, kA1 = 5, kT5 = 13, kT6 = 14, kStack = 29, kReturn = 31 };
constexpr u32 with_offset(u32 operation, u32 base, u32 target, u32 offset) { return operation << 26 | base << 21 | target << 16 | (offset & 0xFFFF); }
constexpr u32 load_upper(u32 target, u32 value) { return with_offset(0x0F, 0, target, value); }
constexpr u32 add(u32 target, u32 base, int value) { return with_offset(0x09, base, target, static_cast<u32>(value)); }
constexpr u32 load_word(u32 target, u32 base, u32 offset) { return with_offset(0x23, base, target, offset); }
constexpr u32 store_word(u32 target, u32 base, u32 offset) { return with_offset(0x2B, base, target, offset); }
constexpr u32 load_quad(u32 target, u32 base, u32 offset) { return with_offset(0x1E, base, target, offset); }
constexpr u32 store_quad(u32 target, u32 base, u32 offset) { return with_offset(0x1F, base, target, offset); }
constexpr u32 jump(u32 address) { return 0x02u << 26 | address >> 2; }
constexpr u32 call_register(u32 target) { return target << 21 | kReturn << 11 | 0x09; }
constexpr u32 kNothing = 0;

void write_code(u32 address, const std::vector<u32> &code) {
    for (std::size_t index = 0; index < code.size(); ++index) memWrite32(address + static_cast<u32>(index) * 4, code[index]);
    Cpu->Clear(address, static_cast<u32>(code.size()));
}

bool is_patched() { return word(kReadController) == jump(kPatch); }

// Once the game's program is in memory. False while it is not, or when something else is where the patch goes.
bool patch() {
    if (is_patched()) return true;
    const u32 first = word(kReadController), second = word(kReadController + 4);
    if (first >> 16 != add(kStack, kStack, 0) >> 16) return false;  // the function begins by making room on the stack
    for (u32 address = kPatch; address < kPatchEnd; address += 4) {
        if (word(address) != 0) return false;
    }
    constexpr u32 kHigh = (kReads + 0x8000) >> 16;
    const auto low = [](u32 address) { return address - (kHigh << 16); };
    std::vector<u32> code = {add(kStack, kStack, -128), store_quad(kReturn, kStack, 0)};
    for (u32 index = 0; index < 3; ++index) code.push_back(store_quad(kA0 + index, kStack, 16 + index * 16));
    // only the first controller counts: port and slot are 0
    const std::size_t other_port = code.size();
    code.insert(code.end(), {kNothing, kNothing});
    const std::size_t other_slot = code.size();
    code.insert(code.end(), {kNothing, load_upper(kT5, kHigh), load_word(kT6, kT5, low(kReads)), add(kT6, kT6, 1), store_word(kT6, kT5, low(kReads)),
                             load_word(kT6, kT5, low(kFunction))});
    const std::size_t no_call = code.size();
    code.insert(code.end(), {kNothing, store_word(kZero, kT5, low(kFunction))});
    for (u32 index = 0; index < kArgumentCount; ++index) code.push_back(load_quad(kA0 + index, kT5, low(kArguments + index * 16)));
    code.insert(code.end(), {call_register(kT6), kNothing});
    const std::size_t end = code.size();
    const auto branch = [&](std::size_t from, u32 operation, u32 left) { code[from] = with_offset(operation, left, kZero, static_cast<u32>(end - from - 1)); };
    branch(other_port, 5, kA0);  // when not zero
    branch(other_slot, 5, kA1);
    branch(no_call, 4, kT6);  // when zero
    for (u32 index = 0; index < 3; ++index) code.push_back(load_quad(kA0 + index, kStack, 16 + index * 16));
    code.insert(code.end(), {load_quad(kReturn, kStack, 0), add(kStack, kStack, 128), first, jump(kReadController + 8), second});
    write_code(kPatch, code);
    write_code(kReadController, {jump(kPatch), kNothing});
    return true;
}

constexpr u32 load_address(u32 target, u32 address, bool first) {
    const u32 high = (address + 0x8000) >> 16;
    return first ? load_upper(target, high) : add(target, target, static_cast<int>(address - (high << 16)));
}

// Makes a function that sends a sound command leave a copy of it in the ring first.
bool patch_sound(u32 function, u32 place) {
    if (word(function) == jump(place)) return true;
    const u32 first = word(function), second = word(function + 4);
    if (first >> 16 != add(kStack, kStack, 0) >> 16) return false;
    for (u32 address = place; address < place + kSoundPatchSize; address += 4) {
        if (word(address) != 0) return false;
    }
    constexpr u32 kT7 = 15, kA2 = 6;
    const auto shift_left = [](u32 target, u32 source, u32 count) { return source << 16 | target << 11 | count << 6; };
    std::vector<u32> code = {load_address(kT5, kSoundCount, true), load_address(kT5, kSoundCount, false), load_word(kT6, kT5, 0), add(kT7, kT6, 1),
                             store_word(kT7, kT5, 0), with_offset(0x0C, kT6, kT6, kSoundsKept - 1), shift_left(kT6, kT6, 6),
                             load_address(kT7, kSoundRing, true), load_address(kT7, kSoundRing, false), kT7 << 21 | kT6 << 16 | kT7 << 11 | 0x21,
                             store_word(kA0, kT7, 0), store_word(kA1, kT7, 4), with_offset(0x04, kA2, kZero, kSoundWords * 2 + 1), kNothing};
    for (u32 index = 0; index < kSoundWords; ++index) {
        code.push_back(load_word(kT6, kA2, index * 4));
        code.push_back(store_word(kT6, kT7, 8 + index * 4));
    }
    code.insert(code.end(), {first, jump(function + 8), second});
    write_code(place, code);
    write_code(function, {jump(place), kNothing});
    return true;
}

bool patch_sounds() {
    if (word(kSendSound) != jump(kSoundPatches)) {
        for (u32 address = kSoundRing; address < kSoundRing + kSoundsKept * kSoundSize; address += 4) {
            if (word(address) != 0) return false;
        }
    }
    return patch_sound(kSendSound, kSoundPatches) && patch_sound(kSendSoundAndWait, kSoundPatches + kSoundPatchSize);
}

class Sound {
public:
    void start(const std::string &path) {
        m_file = std::fopen(path.c_str(), "wb");
        write_header();
    }
    void add_sample(int left, int right) {
        const auto clip = [](int value) { return static_cast<s16>(std::clamp(value, -0x8000, 0x7FFF)); };
        const s16 frame[2] = {clip(left), clip(right)};
        const std::lock_guard<std::mutex> lock(m_mutex);
        if (m_file == nullptr) return;
        std::fwrite(frame, sizeof frame, 1, m_file);
        ++m_frames;
    }
    u32 frames() {
        const std::lock_guard<std::mutex> lock(m_mutex);
        return m_frames;
    }
    void stop() {
        const std::lock_guard<std::mutex> lock(m_mutex);
        if (m_file == nullptr) return;
        std::rewind(m_file);
        write_header();
        std::fclose(m_file);
        m_file = nullptr;
    }

private:
    void write_header() {
        if (m_file == nullptr) return;
        const u32 size = m_frames * 4;
        const auto put = [this](u32 value, std::size_t bytes) { std::fwrite(&value, bytes, 1, m_file); };
        std::fwrite("RIFF", 4, 1, m_file);
        put(size + 36, 4);
        std::fwrite("WAVEfmt ", 8, 1, m_file);
        put(16, 4), put(1, 2), put(2, 2), put(kSampleRate, 4), put(kSampleRate * 4, 4), put(4, 2), put(16, 2);
        std::fwrite("data", 4, 1, m_file);
        put(size, 4);
    }
    std::mutex m_mutex;
    std::FILE *m_file = nullptr;
    u32 m_frames = 0;
};

Sound s_sound;
std::atomic<bool> s_finished{false};

class Capture {
public:
    int run();

private:
    void hold(const Pad &pad);
    void change(const std::string &name, const std::array<float, 3> &numbers);
    sly2::host::Situation situation() const;
    void trace(u64 read);
    void follow_script();
    void log_watched_words(const char *watched) const;
    void log_sounds();

    std::FILE *m_log = nullptr;
    std::FILE *m_sounds = nullptr;
    u32 m_sounds_logged = 0;
    sly2::host::InputScript m_script;
    bool m_has_script = false;
    bool m_started = false;  // reads count from when there is a player: the console takes seconds to load what the port has at once
    std::deque<Call> m_calls;
    u32 m_first_read = 0, m_next_read = 0;
    std::map<s32, s32> m_tasks;  // the state of each task seen open in this level
    std::map<s32, u32> m_task_places;
    s32 m_level = -2;
};

const char *setting(const char *name) {
    const char *value = std::getenv(name);
    return value != nullptr && *value != 0 ? value : nullptr;
}

void Capture::hold(const Pad &pad) {
    using Input = PadDualshock2::Inputs;
    static constexpr std::pair<Button, Input> kButtons[] = {
        {Button::Up, Input::PAD_UP},         {Button::Right, Input::PAD_RIGHT},   {Button::Down, Input::PAD_DOWN},   {Button::Left, Input::PAD_LEFT},
        {Button::Triangle, Input::PAD_TRIANGLE}, {Button::Circle, Input::PAD_CIRCLE}, {Button::Cross, Input::PAD_CROSS}, {Button::Square, Input::PAD_SQUARE},
        {Button::Select, Input::PAD_SELECT}, {Button::Start, Input::PAD_START},   {Button::L1, Input::PAD_L1},       {Button::L2, Input::PAD_L2},
        {Button::R1, Input::PAD_R1},         {Button::R2, Input::PAD_R2},         {Button::L3, Input::PAD_L3},       {Button::R3, Input::PAD_R3}};
    for (const auto &[button, input] : kButtons) {
        const bool held = (pad.buttons & static_cast<u16>(button)) == 0;
        ::Pad::SetControllerState(0, input, held ? 1.0f : 0.0f);
    }
    ::Pad::GetPad(0)->SetRawAnalogs({pad.left_x, pad.left_y}, {pad.right_x, pad.right_y});
}

void Capture::change(const std::string &name, const std::array<float, 3> &numbers) {
    std::fprintf(m_log, "play: %s %g %g %g\n", name.c_str(), numbers[0], numbers[1], numbers[2]);
    const s32 value = static_cast<s32>(numbers[0]);
    Call call;
    if (name == "level" || name == "restart") {
        const bool restarts = name == "restart";
        const s32 row = restarts ? static_cast<s32>(word(kWorld + kWorldLevel)) : value;
        if (row < 0 || row >= static_cast<s32>(word(kLevelCount))) return;
        const s32 level = static_cast<s32>(word(kLevelTable) + static_cast<u32>(row) * kLevelSize);
        call.function = restarts ? kRestartAtTask : kRequestTransition;
        call.set(0, restarts ? 0 : static_cast<s32>(kWorld));
        call.set(1, level);
        call.set(2, restarts ? value : kDefaultSpawn);
        call.set(3, -1), call.set(4, 4), call.set(5, -1);
    } else if (name == "place") {
        const u32 player = word(kWorld + kWorldFocus);
        if (!holds_address(player)) return;
        const u32 slot = word(player + kObjectVtable) + kTranslateSlot * kSlotSize;
        call.function = word(slot + 4);
        call.set(0, static_cast<s32>(player) + static_cast<s16>(word(slot)));
        call.arguments[1] = {std::bit_cast<u32>(numbers[0]), std::bit_cast<u32>(numbers[1]), std::bit_cast<u32>(numbers[2]), std::bit_cast<u32>(1.0f)};
    } else {
        std::fprintf(m_log, "play: %s is not done here; use place with the point the port's trace gives\n", name.c_str());
        return;
    }
    m_calls.push_back(call);
}

sly2::host::Situation Capture::situation() const {
    sly2::host::Situation now;
    const u32 player = word(kWorld + kWorldFocus);
    if (!holds_address(player) || !holds_address(word(player + kObjectFrame))) return now;
    const u32 place = word(player + kObjectFrame) + 0x70;
    now.known = true;
    now.x = number(place), now.y = number(place + 4);
    now.ahead_x = now.x - number(kCamera + kCameraPlace), now.ahead_y = now.y - number(kCamera + kCameraPlace + 4);
    return now;
}

// The same lines as the port's SLY2_TRACE_PLAY, as far as they go, so that two logs can be laid side by side.
void Capture::trace(u64 read) {
    const s32 level = static_cast<s32>(word(kWorld + kWorldLevel));
    if (level != m_level) {
        m_level = level;
        m_tasks.clear(), m_task_places.clear();
        std::fprintf(m_log, "play: read %llu level %d of %u\n", static_cast<unsigned long long>(read), level, word(kLevelCount));
    }
    const u32 player = word(kWorld + kWorldFocus);
    if (!holds_address(player)) return;
    u32 task = word(kWorld + kWorldTasks);
    for (int count = 0; holds_address(task) && count < 512; ++count, task = word(task + kTaskNext)) m_task_places[static_cast<s32>(word(task + kObjectNumber))] = task;
    for (const auto &[task_number, address] : m_task_places) {
        if (static_cast<s32>(word(address + kObjectNumber)) != task_number) continue;  // the level has gone
        const s32 state = static_cast<s32>(word(address + kTaskState));
        const auto known = m_tasks.find(task_number);
        if (known != m_tasks.end() && known->second == state) continue;
        m_tasks[task_number] = state;
        static const char *const names[] = {"closed", "open", "done", "over", "left"};
        const u32 job = word(address + kTaskJob);
        std::fprintf(m_log, "play: read %llu task %d %s, job %d", static_cast<unsigned long long>(read), task_number, state >= 0 && state < 5 ? names[state] : "unset",
                     holds_address(job) ? static_cast<s32>(word(job + kObjectNumber)) : -1);
        if (word(address + kTaskLevel) != 0xFFFFFFFFu) std::fprintf(m_log, ", in level %d", static_cast<s32>(word(address + kTaskLevel)));
        std::fprintf(m_log, "\n");
    }
    if (read % kReadsBetweenLines == 0 && holds_address(word(player + kObjectFrame))) {
        const u32 place = word(player + kObjectFrame) + 0x70;
        std::fprintf(m_log, "play: read %llu player %d at %.0f %.0f %.0f, clock %.3f of %.3f s\n", static_cast<unsigned long long>(read), static_cast<s32>(word(player + kObjectNumber)),
                     number(place), number(place + 4), number(place + 8), number(kClockSeconds), static_cast<double>(s_sound.frames()) / kSampleRate);
    }
}

// Sets what is held for the read to come, once for each read the game has made.
void Capture::follow_script() {
    if (!m_started) {
        m_first_read = word(kReads);
        m_started = holds_address(word(kWorld + kWorldFocus));
        if (!m_started) return;
    }
    const u32 reads = word(kReads) - m_first_read;
    for (; m_next_read <= reads; ++m_next_read) {
        trace(m_next_read);
        if (m_has_script) hold(m_script.pad(m_next_read, situation()));
    }
    if (m_calls.empty() || word(kFunction) != 0) return;
    const Call &call = m_calls.front();
    for (u32 argument = 0; argument < kArgumentCount; ++argument) {
        for (u32 part = 0; part < 4; ++part) memWrite32(kArguments + argument * 16 + part * 4, call.arguments[argument][part]);
    }
    memWrite32(kFunction, call.function);
    m_calls.pop_front();
}

void Capture::log_watched_words(const char *watched) const {
    std::istringstream words(watched);
    for (std::string chain; words >> chain;) {
        const char *rest = chain.c_str();
        char *end = nullptr;
        u32 address = static_cast<u32>(std::strtoul(rest, &end, 0));
        while (*end == '+') address = word(address) + static_cast<u32>(std::strtoul(end + 1, &end, 0));
        std::fprintf(m_log, "watch: %s at 0x%08X is 0x%08X, %g\n", chain.c_str(), address, word(address), static_cast<double>(number(address)));
    }
}

// The sound commands since the last call, in the words of the port's SLY2_TRACE_SOUND but for the answer, which is not known here.
void Capture::log_sounds() {
    const u32 count = word(kSoundCount);
    if (count - m_sounds_logged > kSoundsKept) {
        std::fprintf(m_sounds, "%u commands were lost\n", count - m_sounds_logged - kSoundsKept);
        m_sounds_logged = count - kSoundsKept;
    }
    for (; m_sounds_logged != count; ++m_sounds_logged) {
        const u32 entry = kSoundRing + m_sounds_logged % kSoundsKept * kSoundSize;
        const u32 words = std::min(word(entry + 4) / 4, kSoundWords);
        std::fprintf(m_sounds, "sound %02x ->? @%.3f:", word(entry), static_cast<double>(s_sound.frames()) / kSampleRate);
        for (u32 index = 0; index < words; ++index) std::fprintf(m_sounds, " %x", word(entry + 8 + index * 4));
        std::fprintf(m_sounds, "\n");
    }
}

int Capture::run() {
    const std::string directory = setting("CAPTURE_DIRECTORY");
    m_log = std::fopen((directory + "/trace.log").c_str(), "w");
    m_sounds = std::fopen((directory + "/sound.log").c_str(), "w");
    if (m_log == nullptr || m_sounds == nullptr) return EXIT_FAILURE;
    if (const char *path = setting("CAPTURE_SCRIPT")) {
        std::string reason;
        if (!m_script.load(path, reason)) {
            std::fprintf(stderr, "the input script: %s\n", reason.c_str());
            return EXIT_FAILURE;
        }
        m_script.set_action([this](const std::string &name, const std::array<float, 3> &numbers) { change(name, numbers); });
        m_script.set_task_opened([this](int task) {
            const auto known = m_tasks.find(task);
            return known != m_tasks.end() && known->second > 0;
        });
        m_has_script = true;
    }
    Error error;
    if (const char *state = setting("CAPTURE_FROM"); state != nullptr && !VMManager::LoadState(state, &error)) {
        std::fprintf(stderr, "the state cannot be loaded: %s\n", error.GetDescription().c_str());
        return EXIT_FAILURE;
    }
    s_sound.start(directory + "/sound.wav");
    g_capture_sound = [](int left, int right) { s_sound.add_sample(left, right); };
    const auto number_of = [](const char *name) { const char *value = setting(name); return value ? std::strtoul(value, nullptr, 10) : 0; };
    const unsigned long frames = number_of("CAPTURE_FRAMES"), every = number_of("CAPTURE_EVERY");
    bool patched = false, sounds_patched = false;
    for (unsigned long frame = 1; frame <= frames && VMManager::GetState() != VMState::Shutdown; ++frame) {
        VMManager::FrameAdvance(1);
        VMManager::Execute();
        if (!patched && patch()) {
            patched = true;
            std::fprintf(m_log, "capture: the controller is ours from frame %lu\n", frame);
        }
        if (!sounds_patched && patch_sounds()) {
            sounds_patched = true;
            m_sounds_logged = word(kSoundCount);  // a state that was saved with the patch has counted on
        }
        if (sounds_patched) log_sounds();
        if (patched) follow_script();
        if (every != 0 && frame % every == 0) {
            char name[64];
            std::snprintf(name, sizeof name, "/picture-%06lu.png", frame);
            const std::string path = directory + name;
            std::fprintf(m_log, "capture: frame %lu, read %u, sample %u\n", frame, m_next_read, s_sound.frames());
            if (const char *watched = setting("CAPTURE_WATCH")) log_watched_words(watched);
            MTGS::RunOnGSThread([path]() { GSQueueSnapshot(path, 0); });
        }
        std::fflush(m_log);
    }
    g_capture_sound = nullptr;
    s_sound.stop();
    bool saved = true;
    if (const char *state = setting("CAPTURE_STATE")) {
        VMManager::SaveState(state, false, false, [&saved](const std::string &reason) {
            saved = false;
            std::fprintf(stderr, "the state cannot be written: %s\n", reason.c_str());
        });
        VMManager::WaitForSaveStateFlush();
    }
    if (!patched) std::fprintf(stderr, "the game's controller function was never found\n");
    if (!sounds_patched) std::fprintf(stderr, "the game's sound commands were never found\n");
    std::fclose(m_log);
    std::fclose(m_sounds);
    return saved && patched ? EXIT_SUCCESS : EXIT_FAILURE;
}

}  // namespace

#ifndef __linux__
// The runner prints these counters, which the emulator only has on Linux.
namespace mvu_test_hooks {
void EnableVu1InstructionCount(bool) {}
void GetVu1InstructionCount(u64 &instructions, u64 &dispatches) { instructions = dispatches = 0; }
}  // namespace mvu_test_hooks
#endif

bool capture_wanted() { return setting("CAPTURE_DIRECTORY") != nullptr; }

int run_capture() {
    static Capture capture;
    return capture.run();
}

void capture_finished() { s_finished = true; }

void wait_for_capture() {
#ifdef __APPLE__
    constexpr double kSecondsBetweenLooks = 0.05;
    while (!s_finished) CFRunLoopRunInMode(kCFRunLoopDefaultMode, kSecondsBetweenLooks, false);
#endif
}
