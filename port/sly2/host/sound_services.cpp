// SPDX-License-Identifier: AGPL-3.0-or-later
// Host sound module: see sound_services.h.

#include "sound_services.h"

#include <cstring>
#include <deque>
#include <map>
#include <mutex>

extern "C" int sceCdSync(int mode);

namespace {

// the command numbers the game's wrappers send (src/sdk)
enum Command {
    kInit = 0,
    kBankLoad = 3,
    kBankUnload = 6,
    kResolveBankXrefs = 8,
    kSetMasterVolume = 9,
    kGetMasterVolume = 10,
    kSetPlaybackMode = 11,
    kStopSound = 0x15,
};
constexpr int kPlaySoundVolPanPmpb = 0x3B;
constexpr int kStreamSafeCheckCdIdle = 0x36;
constexpr int kSoundIsStillPlaying = 0x19;
constexpr int kExternalCommand = 0x68;
constexpr int kMaximumVolume = 0x400;
constexpr int kMaximumPayload = 0x200;

struct PendingCallback {
    void (*function)(int, uint64_t);
    int result;
    uint64_t argument;
};

std::recursive_mutex g_mutex;
Sly2SoundObserver g_observer = nullptr;
void* g_observer_context = nullptr;
unsigned g_flags = 0;
std::map<int, int> g_master_volume;
int g_playback_mode = 0;
int g_next_sound = 1;
int g_sounds_started = 0;
int g_next_bank = 1;
std::map<int, bool> g_banks;
int g_commands = 0;
std::deque<PendingCallback> g_pending;

int ReadInt(const void* payload, int size, int index) {
    int value = 0;
    if (payload != nullptr && size >= (index + 1) * 4) {
        std::memcpy(&value, static_cast<const char*>(payload) + index * 4, sizeof value);
    }
    return value;
}

int Execute(int command, const void* payload, int size) {
    ++g_commands;
    int result = 0;
    switch (command) {
        case kSetMasterVolume:
            g_master_volume[ReadInt(payload, size, 0)] = ReadInt(payload, size, 1);
            break;
        case kGetMasterVolume: {
            const auto found = g_master_volume.find(ReadInt(payload, size, 0));
            result = found != g_master_volume.end() ? found->second : kMaximumVolume;
            break;
        }
        case kSetPlaybackMode:
            g_playback_mode = ReadInt(payload, size, 0);
            break;
        case kPlaySoundVolPanPmpb:
            result = g_next_sound++;
            ++g_sounds_started;
            break;
        case kBankUnload:
            g_banks.erase(ReadInt(payload, size, 0));
            break;
        case kSoundIsStillPlaying:
        case kStreamSafeCheckCdIdle:
        default:
            break;
    }
    if (g_observer != nullptr) {
        g_observer(g_observer_context, command, payload, size, result);
    }
    return result;
}

}  // namespace

extern "C" {

void sly2_host_sound_set_observer(Sly2SoundObserver observer, void* context) {
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    g_observer = observer;
    g_observer_context = context;
}

void sly2_host_sound_reset(void) {
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    g_flags = 0;
    g_master_volume.clear();
    g_playback_mode = 0;
    g_next_sound = 1;
    g_sounds_started = 0;
    g_next_bank = 1;
    g_banks.clear();
    g_commands = 0;
    g_pending.clear();
}

unsigned sly2_host_sound_flags(void) { return g_flags; }

int sly2_host_sound_master_volume(int group) {
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    const auto found = g_master_volume.find(group);
    return found != g_master_volume.end() ? found->second : kMaximumVolume;
}

int sly2_host_sound_playback_mode(void) { return g_playback_mode; }
int sly2_host_sound_sounds_started(void) { return g_sounds_started; }
int sly2_host_sound_banks_loaded(void) {
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    return static_cast<int>(g_banks.size());
}
int sly2_host_sound_commands(void) { return g_commands; }
int sly2_host_sound_callbacks_pending(void) {
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    return static_cast<int>(g_pending.size());
}

void snd_StartSoundSystem(unsigned flags) {
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    sly2_host_sound_reset();
    g_flags = flags;
    Execute(kInit, &flags, sizeof flags);
}

int snd_FlushSoundCommands(void) {
    std::unique_lock<std::recursive_mutex> lock(g_mutex);
    const bool had_work = !g_pending.empty();
    // a callback may send more commands, which queue behind these for the next flush
    std::deque<PendingCallback> ready;
    ready.swap(g_pending);
    lock.unlock();
    for (const PendingCallback& callback : ready) {
        callback.function(callback.result, callback.argument);
    }
    return had_work ? 1 : 0;
}

int snd_GotReturns__Fv(void) { return 1; }

void snd_PostMessage__Fv(void) { snd_FlushSoundCommands(); }

int snd_BankLoadByLoc(int, int) {
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    int block[2] = {0, 0};
    const int bank = g_next_bank++;
    g_banks[bank] = true;
    Execute(kBankLoad, block, sizeof block);
    return bank;
}

int snd_SendIOPCommandAndWait(int command, int size, void* payload) {
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    // the external command (0x68) carries a 12-byte header and then its own bytes: nothing here interprets them
    return Execute(command, payload, command == kExternalCommand ? 0xC : (size > kMaximumPayload ? kMaximumPayload : size));
}

int snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl(int command, int size, char* data, void (*callback)(int, uint64_t), uint64_t argument) {
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    const int result = Execute(command, data, command == kExternalCommand ? 0xC : (size > kMaximumPayload ? kMaximumPayload : size));
    if (callback != nullptr) {
        g_pending.push_back({callback, result, argument});
    }
    return result;
}

int snd_StreamSafeCdSync(int mode) { return sceCdSync(mode); }

}  // extern "C"

// Some of the game's units call the same function by its C++ name; their u64 is `unsigned long`.
int snd_SendIOPCommandNoWait(int command, int size, char* data, void (*callback)(int, unsigned long), unsigned long argument) {
    return snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl(command, size, data, reinterpret_cast<void (*)(int, uint64_t)>(callback), argument);
}
