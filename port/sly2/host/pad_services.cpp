// SPDX-License-Identifier: AGPL-3.0-or-later
// Host versions of Sly 2's pad library calls (pad_services.h says what is modelled).

#include "pad_services.h"

#include <cstring>
#include <mutex>

namespace {

constexpr int kStableState = 6;
constexpr int kNotOpenState = 0x63;
constexpr int kReadBufferSize = 32;
constexpr int kModeIdDigital = 4;
constexpr int kModeIdAnalog = 7;
constexpr int kModeCount = 2;
constexpr int kExtendedModes[kModeCount] = {kModeIdDigital, kModeIdAnalog};
constexpr int kActuatorCount = 2;
// The actuator descriptors the game requires (src/joy/InitJoy_file.cpp, UpdateJoy checks each): four values an actuator
// (terms 1 to 4). Term 4 is not asked for there and is zero.
constexpr int kActuators[kActuatorCount][4] = {{1, 2, 0, 0}, {1, 1, 1, 0}};

struct Slot {
    bool opened = false;
    int mode_index = 1;  // into kExtendedModes: the controller starts in analog mode
    bool aligned = false;
};

std::mutex g_mutex;
Slot g_slot;  // port 0, slot 0: the one pad
Sly2HostPadSource g_source{};

bool is_the_pad(int port, int slot) { return port == 0 && slot == 0; }

Sly2HostPadSource source_copy() {
    std::lock_guard<std::mutex> lock(g_mutex);
    return g_source;
}

// True when the slot is open and a pad is present.
bool present(int port, int slot) {
    if (!is_the_pad(port, slot)) {
        return false;
    }
    {
        std::lock_guard<std::mutex> lock(g_mutex);
        if (!g_slot.opened) {
            return false;
        }
    }
    const Sly2HostPadSource source = source_copy();
    if (source.present != nullptr) {
        return source.present(source.user, port, slot) != 0;
    }
    if (source.read == nullptr) {
        return false;
    }
    std::uint8_t buffer[kReadBufferSize];
    return source.read(source.user, port, slot, buffer) != 0;
}

}  // namespace

extern "C" {

void sly2_host_set_pad_source(const Sly2HostPadSource* source) {
    std::lock_guard<std::mutex> lock(g_mutex);
    g_source = source != nullptr ? *source : Sly2HostPadSource{};
}

int scePadInit(int) { return 1; }

int scePadPortOpen(int port, int slot, void*) {
    if (!is_the_pad(port, slot)) {
        return 0;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    g_slot = Slot{};
    g_slot.opened = true;
    return 1;
}

int scePadGetState(int, int) { return 0; }

int func_00243388(int port, int slot) {
    if (!is_the_pad(port, slot)) {
        return kNotOpenState;
    }
    {
        std::lock_guard<std::mutex> lock(g_mutex);
        if (!g_slot.opened) {
            return kNotOpenState;
        }
    }
    return present(port, slot) ? kStableState : 0;
}

int scePadRead(int port, int slot, void* destination) {
    if (!is_the_pad(port, slot)) {
        return 0;
    }
    {
        std::lock_guard<std::mutex> lock(g_mutex);
        if (!g_slot.opened) {
            return 0;
        }
    }
    const Sly2HostPadSource source = source_copy();
    std::uint8_t buffer[kReadBufferSize];
    if (source.read == nullptr || source.read(source.user, port, slot, buffer) == 0) {
        return 0;
    }
    std::memcpy(destination, buffer, kReadBufferSize);
    return kReadBufferSize;
}

int scePadInfoMode(int port, int slot, int term, int index) {
    if (!present(port, slot)) {
        return 0;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    switch (term) {
        case 1:  // the mode id of the controller as it is
            return kExtendedModes[g_slot.mode_index];
        case 2:  // the extended mode id the controller is in
            return kExtendedModes[g_slot.mode_index];
        case 3:  // the index of that mode in the table
            return g_slot.mode_index;
        case 4:  // the number of modes, or the mode id at an index
            if (index == -1) {
                return kModeCount;
            }
            return index >= 0 && index < kModeCount ? kExtendedModes[index] : 0;
        default:
            return 0;
    }
}

int scePadSetMainMode(int port, int slot, int mode, int) {
    if (!present(port, slot) || mode < 0 || mode >= kModeCount) {
        return 0;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    g_slot.mode_index = mode;
    return 1;
}

int scePadInfoAct(int port, int slot, int actuator, int term) {
    if (!present(port, slot)) {
        return 0;
    }
    {
        std::lock_guard<std::mutex> lock(g_mutex);
        if (g_slot.mode_index != 1) {
            return 0;  // only the analog mode has actuators
        }
    }
    if (actuator == -1) {
        return kActuatorCount;
    }
    if (actuator < 0 || actuator >= kActuatorCount || term < 1 || term > 4) {
        return 0;
    }
    return kActuators[actuator][term - 1];
}

int scePadSetActAlign(int port, int slot, std::uint8_t*) {
    if (!present(port, slot)) {
        return 0;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    g_slot.aligned = true;
    return 1;
}

int scePadInfoPressMode(int port, int slot) { return present(port, slot) ? 1 : 0; }
int scePadEnterPressMode(int port, int slot) { return present(port, slot) ? 1 : 0; }

int scePadSetActDirect(int port, int slot, std::uint8_t* data) {
    if (!present(port, slot)) {
        return 0;
    }
    {
        std::lock_guard<std::mutex> lock(g_mutex);
        if (!g_slot.aligned) {
            return 0;  // the SDK requires the actuators to have been set up
        }
    }
    const Sly2HostPadSource source = source_copy();
    if (source.rumble != nullptr) {
        source.rumble(source.user, port, slot, data[0] != 0, data[1]);
    }
    return 1;
}

}  // extern "C"
