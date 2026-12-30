// SPDX-License-Identifier: AGPL-3.0-or-later
#include "options_menu.h"

#include "settings.h"

extern "C" {
void CycleOptionItem(PAUSEITEM *item);
void RefreshOptionItem(PAUSEITEM *item);

static s32 g_camera_kinds[] = {HOSTOPTION_CameraNormal, HOSTOPTION_CameraReversed};

PAUSEITEM sly2_host_camera_item(void) {
    PAUSEITEM item{};
    item.kind = HOSTOPTION_CameraNormal;
    item.pfnActivate = CycleOptionItem;
    item.citemSub = 2;
    item.aitemSub = reinterpret_cast<PAUSEITEM *>(g_camera_kinds);  // CycleOptionItem reads a list of kinds here
    item.pfnEnter = RefreshOptionItem;
    return item;
}

static bool is_camera(int kind) { return kind == HOSTOPTION_CameraNormal || kind == HOSTOPTION_CameraReversed; }

int sly2_host_refresh_option(PAUSEITEM *item) {
    if (!is_camera(item->kind)) return 0;
    item->kind = sly2::host::settings().camera_reversed ? HOSTOPTION_CameraReversed : HOSTOPTION_CameraNormal;
    return 1;
}

int sly2_host_apply_option(PAUSEITEM *item) {
    if (!is_camera(item->kind)) return 0;
    sly2::host::settings().camera_reversed = item->kind == HOSTOPTION_CameraReversed;
    sly2::host::store_settings();
    return 1;
}

const char *sly2_host_option_text(int kind) {
    if (kind == HOSTOPTION_CameraNormal) return "Invert Camera Left/Right: Off";
    if (kind == HOSTOPTION_CameraReversed) return "Invert Camera Left/Right: On";
    return nullptr;
}
}
