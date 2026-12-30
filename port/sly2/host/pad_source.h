// SPDX-License-Identifier: AGPL-3.0-or-later
// Connects the host pad services (pad_services.h) to the port's pad state (platform/pad.h).

#pragma once

#include <functional>

#include "platform/pad.h"

namespace sly2::host {

// What the platform layer provides: a snapshot of the pad at a port and slot (taken between frames or under its own lock),
// and where rumble goes.
using PadSnapshot = std::function<openrac::platform::Pad(int port, int slot)>;
using PadRumble = std::function<void(int port, int slot, bool small_motor, std::uint8_t large_motor)>;
using PadPresence = std::function<bool(int port, int slot)>;

// Installs the adapter as the source of sly2_host_set_pad_source. The functions must outlive their use by the game; call
// with empty ones to remove it. The snapshot is taken once for each read the game makes; without a presence it is also taken each time the
// game asks whether the pad is there.
void use_platform_pad(PadSnapshot snapshot, PadRumble rumble, PadPresence presence = {});

}  // namespace sly2::host
