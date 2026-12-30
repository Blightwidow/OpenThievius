// SPDX-License-Identifier: AGPL-3.0-or-later
// Reads the world for scripted play: see play_guide.h.

#include "play_guide.h"

#include "sw.h"
#include "cm.h"
#include "job.h"
#include "po.h"
#include "swfind.h"
#include "button.h"
#include "xfm.h"

#include <cstdio>
#include <map>

extern "C" {
extern SW g_sw;
extern s32 g_clevel;
PO *PpoSwFocusBase(SW *);
QW PosLoWorld(LO *);
QW ConvertAloPos(LO *from, LO *to, QW position);
s32 IdCurrentLevel(void);
LEVELID *PdescFromLevelRow(int);
void RestartAtTaskOid(void *unused, void *level, int oid);
void RequestTransition(SW *sw, void *level, int spawnId, int spawnParentId, unsigned flags, int blotId);
}

namespace sly2::host {

namespace {

constexpr int kTaskLimit = 512;
constexpr int kReadsBetweenLines = 60;

const char *name_of_state(int state);

struct Point {
    float x = 0, y = 0, z = 0;
};

Point place_of(LO *object) {
    const QW position = PosLoWorld(object);
    Point point;
    __builtin_memcpy(&point, &position, sizeof point);
    return point;
}

// A volume button (alarm-button/FAbsorbButtonWkr_file.cpp): a volume of 0x70 bytes, its centre at 0x50 of them, then the button. It asks for the
// state of a task when the player enters it, so it shows where a task is over.
struct VolumeButton : XFM {
    u8 before[0x50];
    QW centre;
    float radiusSquared;
    BTN button;
};
constexpr int kVolumeButtonClass = 24;

struct TaskRequest {
    s32 task, state;
};

void trace_volume_buttons() {
    static LO *buttons[kTaskLimit];
    const int count = CploFindSwObjectsByClass(&g_sw, 5, kVolumeButtonClass, nullptr, kTaskLimit, buttons);
    for (int index = 0; index < count && index < kTaskLimit; ++index) {
        const VolumeButton *volume = static_cast<VolumeButton *>(buttons[index]);
        const QW position = ConvertAloPos(buttons[index], nullptr, volume->centre);
        Point centre;
        __builtin_memcpy(&centre, &position, sizeof centre);
        std::fprintf(stderr, "play: volume %d at %.0f %.0f %.0f, radius %.0f", volume->oid, centre.x, centre.y, centre.z,
                     __builtin_sqrtf(volume->radiusSquared));
        for (int request = 0; request < volume->button.ctaskreq; ++request) {
            TaskRequest wanted;
            __builtin_memcpy(&wanted, volume->button.ataskreq + request * sizeof wanted, sizeof wanted);
            std::fprintf(stderr, ", task %d %s", wanted.task, name_of_state(wanted.state));
        }
        std::fprintf(stderr, "\n");
    }
}

const char *name_of_state(int state) {
    static const char *const names[] = {"closed", "open", "done", "over", "left"};
    return state >= 0 && state < 5 ? names[state] : "unset";
}

}  // namespace

Situation play_situation() {
    Situation situation;
    PO *player = PpoSwFocusBase(&g_sw);
    if (player == nullptr) return situation;
    const Point place = place_of(player);
    float camera[4];
    __builtin_memcpy(camera, &g_cm.mat.row[3], sizeof camera);
    situation.known = true;
    situation.x = place.x;
    situation.y = place.y;
    situation.ahead_x = place.x - camera[0];
    situation.ahead_y = place.y - camera[1];
    return situation;
}

void play_change(const std::string &name, const std::array<float, 3> &numbers) {
    std::fprintf(stderr, "play: %s %g %g %g\n", name.c_str(), numbers[0], numbers[1], numbers[2]);
    if (name == "place") {
        PO *player = PpoSwFocusBase(&g_sw);
        if (player == nullptr) return;
        const float place[4] = {numbers[0], numbers[1], numbers[2], 1.0f};
        QW position;
        __builtin_memcpy(&position, place, sizeof position);
        player->TranslateToPos(position);
    } else if (name == "restart") {
        RestartAtTaskOid(nullptr, PdescFromLevelRow(IdCurrentLevel()), static_cast<int>(numbers[0]));
    } else if (name == "level") {
        const int row = static_cast<int>(numbers[0]);
        if (row >= 0 && row < g_clevel) RequestTransition(&g_sw, PdescFromLevelRow(row), OID_SPAWN_DEFAULT, -1, 4, -1);
    }
}

void play_trace(unsigned long long read) {
    static std::map<int, int> states;  // of each task, by its object id
    static int level = -1;
    if (IdCurrentLevel() != level) {
        level = IdCurrentLevel();
        states.clear();
        std::fprintf(stderr, "play: read %llu level %d of %d\n", read, level, g_clevel);
    }
    PO *player = PpoSwFocusBase(&g_sw);
    if (player == nullptr) return;
    static LO *tasks[kTaskLimit];
    const int count = CploFindSwObjectsByClass(&g_sw, 5, CID_TASK, nullptr, kTaskLimit, tasks);
    for (int index = 0; index < count && index < kTaskLimit; ++index) {
        const TASK *task = static_cast<TASK *>(tasks[index]);
        const auto known = states.find(task->oid);
        if (known != states.end() && known->second == task->state) continue;
        if (states.empty()) trace_volume_buttons();
        states[task->oid] = task->state;
        std::fprintf(stderr, "play: read %llu task %d %s, job %d", read, task->oid, name_of_state(task->state), task->job ? task->job->oid : -1);
        if (task->ploMarker != nullptr) {
            const Point marker = place_of(task->ploMarker);
            std::fprintf(stderr, ", marker %.0f %.0f %.0f", marker.x, marker.y, marker.z);
        }
        for (int before = 0; before < task->cprereq; ++before) std::fprintf(stderr, "%s %d", before ? "" : ", after", task->aprereq[before]->oid);
        std::fprintf(stderr, "\n");
    }
    if (read % kReadsBetweenLines != 0) return;
    const Point place = place_of(player);
    std::fprintf(stderr, "play: read %llu player %d at %.0f %.0f %.0f, job %d, task %d\n", read, player->oid, place.x, place.y, place.z,
                g_sw.pjobCurrent ? g_sw.pjobCurrent->oid : -1, g_sw.ptaskCurrent ? g_sw.ptaskCurrent->oid : -1);
}

}  // namespace sly2::host
