// SPDX-License-Identifier: AGPL-3.0-or-later
// Reads the world for scripted play: see play_guide.h.

#include "play_guide.h"

#include "sw.h"
#include "beacon.h"
#include "cm.h"
#include "button.h"
#include "goalpatrol.h"
#include "goals.h"
#include "guardscriptbeh.h"
#include "job.h"
#include "jsg.h"
#include "seqnode.h"
#include "clock.h"
#include "jt.h"
#include "jmp.h"
#include "joy.h"
#include "po.h"
#include "pzo_hide.h"
#include "swfind.h"
#include "stgswitch.h"
#include "targetlist.h"
#include "xfm.h"

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <map>
#include <vector>

struct JMP;
struct VOLUME;
extern "C" {
void SetJmpState(JMP *jump, int kind, int direction, void *body);
GOAL *FindStepGoal(STEPGUARD *guard, s32 kind);
extern SW g_sw;
extern s32 g_clevel;
PO *PpoSwFocusBase(SW *);
QW PosLoWorld(LO *);
LO *PloFindSwObject_thunk(SW *world, int search, int oid, LO *context);
QW ConvertAloPos(LO *from, LO *to, QW position);
s32 IdCurrentLevel(void);
int FIsLoInWorld(LO *);
int FIsBasicDerivedFrom(BASIC *, int);
int FVolumeContainsPoint(VOLUME *, QW);
LEVELID *PdescFromLevelRow(int);
void RestartAtTaskOid(void *unused, void *level, int oid);
void RequestTransition(SW *sw, void *level, int spawnId, int spawnParentId, unsigned flags, int blotId);
}

namespace sly2::host {

namespace {

constexpr int kTaskLimit = 512;
constexpr int kBeaconClass = 0x6B;
constexpr int kReadsBetweenLines = 60;
constexpr int kTaskClosed = 0, kTaskOpen = 1;
constexpr int kReached = -1;  // a volume asks for it of a task that opens there: the tasks before it are over then
constexpr int kRaisedMark = 21861;  // what the arrow over a job's start points at: it hangs above the place
constexpr float kMarkRaised = 350;
constexpr float kAboveGoal = 40;  // the player falls the rest of the way
constexpr float kFloorsApart = 3;  // a guard on another floor is further away than it looks
constexpr int kOnFoot = 0;         // GetJtKind; below it a sequence drives the character
constexpr int kJumpKindFall = 11;  // the fall the game starts after its own move to a safe point (WarpJtToSafePoint)

const char *name_of_state(int state);

struct Point {
    float x = 0, y = 0, z = 0;
};

double seconds_run() {
    static const auto start = std::chrono::steady_clock::now();
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
}

Point place_of(LO *object) {
    const QW position = PosLoWorld(object);
    Point point;
    __builtin_memcpy(&point, &position, sizeof point);
    return point;
}

// A volume button (alarm-button/FAbsorbButtonWkr_file.cpp): a volume of 0x70 bytes, its centre at 0x50 of them, then the button. It asks for the
// state of a task, or starts a sequence, when the player enters it.
struct VolumeButton : XFM {
    u8 before[0x50];
    QW centre;
    float radiusSquared;
    u8 after[0xC];
    BTN button;
};
static_assert(__builtin_offsetof(VolumeButton, button) - __builtin_offsetof(VolumeButton, before) == 0x70);
constexpr int kVolumeButtonClass = 24;
constexpr int kAttachPointClass = 35;

struct TaskRequest {
    s32 task, state;
};

void print_requests(int count, const u8 *requests) {
    for (int request = 0; request < count; ++request) {
        TaskRequest wanted;
        __builtin_memcpy(&wanted, requests + request * sizeof wanted, sizeof wanted);
        std::fprintf(stderr, ", task %d %s", wanted.task, name_of_state(wanted.state));
    }
}

// The points the player can hold on to that start a sequence or ask for the state of a task when grabbed.
void trace_attach_points() {
    static LO *points[kTaskLimit];
    const int count = CploFindSwObjectsByClass(&g_sw, 5, kAttachPointClass, nullptr, kTaskLimit, points);
    for (int index = 0; index < count && index < kTaskLimit; ++index) {
        const ATTACHPT *point = static_cast<ATTACHPT *>(points[index]);
        if (point->jsg == 0 && point->ctaskreq == 0) continue;
        const Point place = place_of(points[index]);
        std::fprintf(stderr, "play: point %d at %.0f %.0f %.0f", point->oid, place.x, place.y, place.z);
        print_requests(point->ctaskreq, point->ataskreq);
        if (point->jsg != 0) std::fprintf(stderr, ", sequence %d", reinterpret_cast<LO *>(point->jsg)->oid);
        std::fprintf(stderr, "\n");
    }
}

template <typename Object>
int count_reachable(const DL &list) {
    int count = 0;
    for (Object *object = static_cast<Object *>(list.head); object != nullptr; object = static_cast<Object *>(object->dleTarget.next)) ++count;
    return count;
}

template <typename Object>
void trace_reachable_list(const char *kind, DL &list) {
    for (Object *object = static_cast<Object *>(list.head); object != nullptr; object = static_cast<Object *>(object->dleTarget.next)) {
        LO *place_holder = reinterpret_cast<LO *>(object);
        const Point place = place_of(place_holder);
        const TARGET *target = object;
        std::fprintf(stderr, "play: %s %d at %.0f %.0f %.0f, radius %.0f, for %#x, group %#llx, priority %d%s\n", kind, place_holder->oid,
                     place.x, place.y, place.z, place_holder->radius, unsigned(target->grfTarget),
                     static_cast<unsigned long long>(target->group), int(target->priority), FIsLoInWorld(place_holder) ? "" : ", hidden");
    }
}

// Everything a character can reach for with circle, again when their number changes: the lists BuildJtTargetList goes through.
void trace_reachable() {
    static int known = 0;
    const int count = count_reachable<TGTOBJA>(g_sw.dlAttachCrv) + count_reachable<TGTOBJB>(g_sw.dlAttachCyl) + count_reachable<TGTOBJB>(g_sw.dlAttachPt) +
                      count_reachable<TGTOBJC>(g_sw.dlAttachZone) + count_reachable<TGTOBJA>(g_sw.dlPipe) + count_reachable<TGTOBJA>(g_sw.dlCrv) +
                      count_reachable<TGTOBJB>(g_sw.dlAttachFlat);
    if (count == known) return;
    known = count;
    trace_reachable_list<TGTOBJA>("rope", g_sw.dlAttachCrv);
    trace_reachable_list<TGTOBJB>("pole", g_sw.dlAttachCyl);
    trace_reachable_list<TGTOBJB>("point", g_sw.dlAttachPt);
    trace_reachable_list<TGTOBJC>("zone", g_sw.dlAttachZone);
    trace_reachable_list<TGTOBJA>("pipe", g_sw.dlPipe);
    trace_reachable_list<TGTOBJA>("curve", g_sw.dlCrv);
    trace_reachable_list<TGTOBJB>("flat", g_sw.dlAttachFlat);
}

// The arrows over what a job asks for, each time one appears, moves or goes.
void trace_beacons(unsigned long long read) {
    static std::map<const void *, std::string> known;
    static LO *beacons[kTaskLimit];
    const int count = CploFindSwObjectsByClass(&g_sw, 5, kBeaconClass, nullptr, kTaskLimit, beacons);
    for (int index = 0; index < count && index < kTaskLimit; ++index) {
        const BEACON *beacon = static_cast<BEACON *>(beacons[index]);
        const Point place = beacon->target != nullptr ? place_of(beacon->target) : Point{};
        char line[200];
        std::snprintf(line, sizeof line, "beacon %d, %s, kind %d, target %d at %.0f %.0f %.0f, raised by %.0f, parts %d %d %d", beacon->oid,
                      FIsLoInWorld(beacons[index]) ? "shown" : "hidden", int(beacon->kind), beacon->target ? beacon->target->oid : -1, place.x, place.y,
                      place.z, beacon->height, beacon->head ? beacon->head->oid : -1, beacon->beam ? beacon->beam->oid : -1,
                      beacon->base ? beacon->base->oid : -1);
        std::string &before = known[beacon];
        if (before == line) continue;
        before = line;
        std::fprintf(stderr, "play: read %llu %s\n", read, line);
    }
}

// The objects a hit breaks: where they are, the stage each is at and how many it has, again when a stage changes.
void trace_breakables(unsigned long long read) {
    static std::map<const void *, int> stages;  // by address: several objects share an object id
    static LO *breakables[kTaskLimit];
    const int count = CploFindSwObjectsByClass(&g_sw, 5, CID_STGSWITCH, nullptr, kTaskLimit, breakables);
    for (int index = 0; index < count && index < kTaskLimit; ++index) {
        const STGSWITCH *breakable = static_cast<STGSWITCH *>(breakables[index]);
        const auto known = stages.find(breakable);
        if (known != stages.end() && known->second == breakable->istage) continue;
        stages[breakable] = breakable->istage;
        const Point place = place_of(breakables[index]);
        std::fprintf(stderr, "play: read %llu breakable %d at %.0f %.0f %.0f, stage %d of %d\n", read, breakable->oid, place.x, place.y, place.z,
                     breakable->istage, breakable->cstage);
    }
}

// What circle would take now, the best first.
void trace_candidates() {
    for (int index = 0; index < g_sw.ctgt; ++index) {
        const TGT &candidate = g_sw.atgt[index];
        float place[4];
        __builtin_memcpy(place, &candidate.pos, sizeof place);
        std::fprintf(stderr, "play:   can reach %d at %.0f %.0f %.0f, distance %.0f, priority %d\n", reinterpret_cast<LO *>(candidate.oid)->oid, place[0],
                     place[1], place[2], candidate.sRank, candidate.iRank);
    }
}

// A point of the world inside a volume's shape: its centre, or the first of a grid over its sphere (an L-shaped volume leaves its centre out).
bool find_inside(VolumeButton *volume, Point &found) {
    constexpr int kSteps = 8;
    float centre[4];
    __builtin_memcpy(centre, &volume->centre, sizeof centre);
    const float radius = __builtin_sqrtf(volume->radiusSquared);
    for (int step = -1; step < kSteps * kSteps * kSteps; ++step) {
        float local[4] = {centre[0], centre[1], centre[2], 1.0f};
        if (step >= 0) {
            const int place[3] = {step % kSteps, step / kSteps % kSteps, step / kSteps / kSteps};
            for (int axis = 0; axis < 3; ++axis) local[axis] += radius * ((2 * place[axis] + 1) / float(kSteps) - 1);
        }
        QW position;
        __builtin_memcpy(&position, local, sizeof position);
        position = ConvertAloPos(volume, nullptr, position);
        if (!FVolumeContainsPoint(reinterpret_cast<VOLUME *>(volume), position)) continue;
        __builtin_memcpy(&found, &position, sizeof found);
        return true;
    }
    return false;
}

void trace_volume_buttons() {
    static LO *buttons[kTaskLimit];
    const int count = CploFindSwObjectsByClass(&g_sw, 5, kVolumeButtonClass, nullptr, kTaskLimit, buttons);
    for (int index = 0; index < count && index < kTaskLimit; ++index) {
        VolumeButton *volume = static_cast<VolumeButton *>(buttons[index]);
        Point inside;
        const bool open = find_inside(volume, inside);
        std::fprintf(stderr, "play: volume %d%s at %.0f %.0f %.0f, radius %.0f", volume->oid, open ? "" : " (no inside found)", inside.x, inside.y, inside.z,
                     __builtin_sqrtf(volume->radiusSquared));
        print_requests(volume->button.ctaskreq, volume->button.ataskreq);
        if (volume->button.pjsg != nullptr) std::fprintf(stderr, ", sequence %d", static_cast<LO *>(volume->button.pjsg)->oid);
        std::fprintf(stderr, "\n");
    }
}

// A playable character: where it is, the kind of its state (GetJtKind: 0 on foot), what it holds on to and the way its stick is pushed.
void print_character(JT *character) {
    const Point place = place_of(character);
    const JOY *stick = character->pjoy;
    std::fprintf(stderr, "%d at %.0f %.0f %.0f, state %d, attach %d kind %d on %d, %s, stick %.2f to %.2f\n", character->oid, place.x, place.y,
                 place.z, character->Slot89(), character->field_0x4CC, character->attachKind,
                 character->field_0x4D4 ? reinterpret_cast<LO *>(character->field_0x4D4)->oid : -1,
                 character->psoSurface ? "on a surface" : "in the air", stick ? stick->uStick : 0.0f, stick ? stick->radStick : 0.0f);
}

constexpr int kSequenceClass = 114;
constexpr int kPatrolGuardClass = 63;
constexpr int kAnyDerivedClass = 0x405;  // CploFindSwObjectsByClass: the whole world, and the classes made from the one named
constexpr int kArgumentsShown = 5;

// A record of a sequence: its place, its kind (JSGEK in the game's stepguard-jsg/AddJsgContext_file.cpp), then its first arguments.
std::string text_of_record(const JSG *sequence, const JSGE *record) {
    char text[160];
    int used = std::snprintf(text, sizeof text, "record %d kind 0x%X%s", static_cast<int>(record - static_cast<const JSGE *>(sequence->ajsge)),
                             record->jsgek, record->fAsync ? " (goes on)" : "");
    for (int index = 0; index < kArgumentsShown; ++index) used += std::snprintf(text + used, sizeof text - used, " %d", record->arg[index].n);
    return text;
}

// Every sequence of the level, record by record.
void trace_sequence_records(LO *const *sequences, int count) {
    for (int index = 0; index < count; ++index) {
        const JSG *sequence = static_cast<const JSG *>(sequences[index]);
        const JSGE *records = static_cast<const JSGE *>(sequence->ajsge);
        for (int place = 0; records != nullptr && place < sequence->cjsge; ++place)
            std::fprintf(stderr, "script: sequence %d %s\n", sequence->oid, text_of_record(sequence, &records[place]).c_str());
    }
}

// The command a guard's script is at (PCMDK in the game's script.h), when it has changed; the whole script when it starts.
void trace_guard_script(unsigned long long read, LO *guard) {
    static std::map<const LO *, const PCMD *> places;
    static std::map<const LO *, const SCRIPT *> scripts;
    const auto *behaviour = static_cast<const GUARDSCRIPTBEH *>(FindStepGoal(reinterpret_cast<STEPGUARD *>(guard), GOALCID_Script));
    const SCRIPT *script = behaviour == nullptr ? nullptr : behaviour->pscript;
    const PCMD *command = behaviour == nullptr ? nullptr : behaviour->pcmd;
    if (script != nullptr && scripts[guard] != script) {
        for (const PCMDNODE *node = static_cast<const PCMDNODE *>(script->slPcmd.pvFirst); node != nullptr; node = node->pcmdNext)
            std::fprintf(stderr, "play:   guard %d script command kind %d object %d\n", guard->oid, node->pcmd.type, node->pcmd.oid);
    }
    scripts[guard] = script;
    const auto known = places.find(guard);
    if (known != places.end() && known->second == command) return;
    places[guard] = command;
    if (command == nullptr) std::fprintf(stderr, "play: read %llu guard %d has no script command\n", read, guard->oid);
    else std::fprintf(stderr, "play: read %llu guard %d at script command kind %d object %d\n", read, guard->oid, command->type, command->oid);
}

// Where a guard on a patrol path is and what it does there (GOALPATROLSTATE in the game's goalpatrol.h), when that has changed.
void trace_patrol(unsigned long long read, LO *guard) {
    static std::map<const LO *, std::array<int, 3>> known;
    const auto *patrol = static_cast<const GOALPATROL *>(FindStepGoal(reinterpret_cast<STEPGUARD *>(guard), GOALCID_AnimB6));
    if (patrol == nullptr) return;
    const std::array<int, 3> now{patrol->state, patrol->inodeCur, patrol->inodeTarget};
    const auto before = known.find(guard);
    if (before != known.end() && before->second == now && read % kReadsBetweenLines != 0) return;
    known[guard] = now;
    const Point place = place_of(guard);
    std::fprintf(stderr, "play: read %llu guard %d patrols, state %d, node %d to %d of %d, at %.0f %.0f %.0f, %s\n", read, guard->oid, patrol->state,
                 patrol->inodeCur, patrol->inodeTarget, patrol->ppath == nullptr ? -1 : patrol->ppath->cnode, place.x, place.y, place.z,
                 FIsLoInWorld(guard) ? "in the world" : "hidden");
}

// What a guard does, one bit of each state it is in, when that has changed.
void trace_guard_state(unsigned long long read, LO *guard) {
    static std::map<const LO *, unsigned long long> known;
    const unsigned long long now = static_cast<const STEPGUARD *>(guard)->grfsgs;
    const auto before = known.find(guard);
    if (before != known.end() && before->second == now) return;
    known[guard] = now;
    const Point place = place_of(guard);
    std::fprintf(stderr, "play: read %llu guard %d is in states %#llx at %.0f %.0f %.0f, %s\n", read, guard->oid, now, place.x, place.y, place.z,
                 FIsLoInWorld(guard) ? "in the world" : "hidden");
}

void trace_patrols(unsigned long long read) {
    static LO *guards[kTaskLimit];
    int count = CploFindSwObjectsByClass(&g_sw, kAnyDerivedClass, CID_STEPGUARD, nullptr, kTaskLimit, guards);
    for (int index = 0; index < count && index < kTaskLimit; ++index) trace_guard_state(read, guards[index]);
    for (int index = 0; index < count && index < kTaskLimit; ++index) trace_patrol(read, guards[index]);
}

// The record each thread of a running sequence is at, when it has changed: the game waits there.
void trace_sequences(unsigned long long read, bool new_level) {
    static std::map<const SEQNODE *, const JSGE *> places;
    static LO *sequences[kTaskLimit];
    const int found = CploFindSwObjectsByClass(&g_sw, 5, kSequenceClass, nullptr, kTaskLimit, sequences);
    const int count = found < kTaskLimit ? found : kTaskLimit;
    if (new_level && std::getenv("SLY2_TRACE_SCRIPTS") != nullptr) trace_sequence_records(sequences, count);
    std::map<const SEQNODE *, const JSGE *> now;
    for (int index = 0; index < count; ++index) {
        JSG *sequence = static_cast<JSG *>(sequences[index]);
        if (sequence->fRunning == 0) continue;
        for (SEQNODE *thread = static_cast<SEQNODE *>(sequence->dlSeqnode.head); thread != nullptr;
             thread = static_cast<SEQNODE *>(thread->dleJsg.next)) {
            now[thread] = thread->precCur;
            if (thread->ploDC != nullptr) trace_guard_script(read, static_cast<LO *>(thread->ploD8));
            if (read % kReadsBetweenLines == 0 && thread->ploDrive != nullptr) {
                std::fprintf(stderr, "play:   sequence %d drives ", sequence->oid);
                print_character(static_cast<JT *>(thread->ploDrive));
            }
            const auto known = places.find(thread);
            if (thread->precCur == nullptr || (known != places.end() && known->second == thread->precCur)) continue;
            std::fprintf(stderr, "play: read %llu sequence %d at %s\n", read, sequence->oid, text_of_record(sequence, thread->precCur).c_str());
        }
    }
    places.swap(now);
}

// The volumes whose sphere the player is in: the shape inside it is what counts, and only while the volume is in the world.
void trace_volumes_around(PO *player) {
    static LO *buttons[kTaskLimit];
    const QW place = PosLoWorld(player);
    const int count = CploFindSwObjectsByClass(&g_sw, 5, kVolumeButtonClass, nullptr, kTaskLimit, buttons);
    for (int index = 0; index < count && index < kTaskLimit; ++index) {
        VolumeButton *volume = static_cast<VolumeButton *>(buttons[index]);
        float local[4], centre[4], squared = 0;
        const QW position = ConvertAloPos(nullptr, volume, place);
        __builtin_memcpy(local, &position, sizeof local);
        __builtin_memcpy(centre, &volume->centre, sizeof centre);
        for (int axis = 0; axis < 3; ++axis) squared += (local[axis] - centre[axis]) * (local[axis] - centre[axis]);
        if (squared > volume->radiusSquared) continue;
        std::fprintf(stderr, "play:   volume %d %s, player %s its shape\n", volume->oid, FIsLoInWorld(volume) ? "in the world" : "hidden",
                     FVolumeContainsPoint(reinterpret_cast<VOLUME *>(volume), place) ? "in" : "out of");
    }
}

// Moves the player, who then falls if not on foot.
void move_player(const Point &target) {
    PO *player = PpoSwFocusBase(&g_sw);
    if (player == nullptr) return;
    const float place[4] = {target.x, target.y, target.z, 1.0f};
    QW position;
    __builtin_memcpy(&position, place, sizeof position);
    player->TranslateToPos(position);
    if (!FIsBasicDerivedFrom(player, CID_JT)) return;
    // A character that holds a ledge or a point would be pulled back to it: let go, as the game does.
    JT *character = static_cast<JT *>(player);
    if (character->Slot89() > kOnFoot) SetJmpState(static_cast<JMP *>(character->PvJmp()), kJumpKindFall, 0, nullptr);
}

void enter_volume(int number) {
    static LO *buttons[kTaskLimit];
    const int count = CploFindSwObjectsByClass(&g_sw, 5, kVolumeButtonClass, nullptr, kTaskLimit, buttons);
    for (int index = 0; index < count && index < kTaskLimit; ++index) {
        Point inside;
        if (buttons[index]->oid != number || !find_inside(static_cast<VolumeButton *>(buttons[index]), inside)) continue;
        std::fprintf(stderr, "play: volume %d is at %.0f %.0f %.0f\n", number, inside.x, inside.y, inside.z);
        move_player(inside);
        return;
    }
    std::fprintf(stderr, "play: volume %d has no place to enter\n", number);
}

// What an open task waits for the player at.
struct Goal {
    const void *object = nullptr;
    const char *kind = "";
    int number = -1, task = -1;
    Point place;
};

const TASK *find_task(int number) {
    static LO *tasks[kTaskLimit];
    const int count = CploFindSwObjectsByClass(&g_sw, 5, CID_TASK, nullptr, kTaskLimit, tasks);
    for (int index = 0; index < count && index < kTaskLimit; ++index)
        if (tasks[index]->oid == number) return static_cast<TASK *>(tasks[index]);
    return nullptr;
}

// Whether a task is to be done now: of the job the player is in, if there is one.
bool task_is_current(const TASK *task) {
    return task != nullptr && task->state == kTaskOpen && (g_sw.pjobCurrent == nullptr || task->job == g_sw.pjobCurrent);
}

// Whether a task waits for one that is to be done now.
bool task_is_next(const TASK *task) {
    if (task == nullptr || task->state != kTaskClosed) return false;
    for (int before = 0; before < task->cprereq; ++before)
        if (task_is_current(task->aprereq[before])) return true;
    return false;
}

int open_task_asked_for(int count, const u8 *requests) {
    for (int request = 0; request < count; ++request) {
        TaskRequest wanted;
        __builtin_memcpy(&wanted, requests + request * sizeof wanted, sizeof wanted);
        const TASK *task = find_task(wanted.task);
        if (wanted.state == kReached ? task_is_next(task) : task_is_current(task)) return wanted.task;
    }
    return -1;
}

std::vector<Goal> goals_of_open_tasks() {
    std::vector<Goal> goals;
    static LO *objects[kTaskLimit];
    int count = CploFindSwObjectsByClass(&g_sw, 5, kVolumeButtonClass, nullptr, kTaskLimit, objects);
    for (int index = 0; index < count && index < kTaskLimit; ++index) {
        VolumeButton *volume = static_cast<VolumeButton *>(objects[index]);
        const int task = open_task_asked_for(volume->button.ctaskreq, volume->button.ataskreq);
        Goal goal{volume, "volume", volume->oid, task, {}};
        if (task != -1 && FIsLoInWorld(volume) && find_inside(volume, goal.place)) goals.push_back(goal);
    }
    count = CploFindSwObjectsByClass(&g_sw, 5, kAttachPointClass, nullptr, kTaskLimit, objects);
    for (int index = 0; index < count && index < kTaskLimit; ++index) {
        const ATTACHPT *point = static_cast<ATTACHPT *>(objects[index]);
        const int task = open_task_asked_for(point->ctaskreq, point->ataskreq);
        if (task != -1 && FIsLoInWorld(objects[index])) goals.push_back({point, "point", point->oid, task, place_of(objects[index])});
    }
    if (!goals.empty()) return goals;  // an arrow may stand over another job's start
    count = CploFindSwObjectsByClass(&g_sw, 5, kBeaconClass, nullptr, kTaskLimit, objects);
    for (int index = 0; index < count && index < kTaskLimit; ++index) {
        LO *target = static_cast<BEACON *>(objects[index])->target;
        if (target == nullptr || !FIsLoInWorld(objects[index])) continue;
        Point place = place_of(target);
        if (target->oid == kRaisedMark) place.z -= kMarkRaised;
        goals.push_back({target, "arrow", target->oid, -1, place});
    }
    return goals;
}

// Moves a player who has control to the goal tried least; of those, the first.
void advance() {
    static std::map<const void *, int> tries;
    PO *player = PpoSwFocusBase(&g_sw);
    if (player == nullptr || !FIsBasicDerivedFrom(player, CID_JT)) return;
    const JT *character = static_cast<const JT *>(player);
    if (character->pseqnode != nullptr || static_cast<JT *>(player)->Slot89() < kOnFoot) return;
    const Goal *best = nullptr;
    const std::vector<Goal> goals = goals_of_open_tasks();
    for (const Goal &goal : goals)
        if (best == nullptr || tries[goal.object] < tries[best->object]) best = &goal;
    if (best == nullptr) {
        std::fprintf(stderr, "play: nothing to advance to\n");
        return;
    }
    ++tries[best->object];
    std::fprintf(stderr, "play: advances to %s %d of task %d at %.0f %.0f %.0f, one of %zu\n", best->kind, best->number, best->task, best->place.x,
                 best->place.y, best->place.z, goals.size());
    move_player({best->place.x, best->place.y, best->place.z + kAboveGoal});
}

const char *name_of_state(int state) {
    static const char *const names[] = {"closed", "open", "done", "over", "left"};
    return state >= 0 && state < 5 ? names[state] : "reached";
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

bool play_task_opened(int task) {
    const TASK *known = find_task(task);
    return known != nullptr && known->state > 0;
}

bool play_find(int object, float &x, float &y) {
    LO *found = nullptr;
    PO *player = PpoSwFocusBase(&g_sw);
    if (player != nullptr) {
        static LO *guards[kTaskLimit];
        const int count = CploFindSwObjectsByClass(&g_sw, kAnyDerivedClass, CID_STEPGUARD, nullptr, kTaskLimit, guards);
        const Point here = place_of(player);
        float nearest = 0;
        for (int index = 0; index < count && index < kTaskLimit; ++index) {
            if (!FIsLoInWorld(guards[index])) continue;
            // the guards that come one after the other in a fight share their number
            if (object != InputScript::kNearestGuard && guards[index]->oid != object) continue;
            const Point there = place_of(guards[index]);
            const float distance = __builtin_hypotf(there.x - here.x, there.y - here.y) + __builtin_fabsf(there.z - here.z) * kFloorsApart;
            if (found != nullptr && distance >= nearest) continue;
            found = guards[index];
            nearest = distance;
        }
    }
    if (found == nullptr && object != InputScript::kNearestGuard) found = PloFindSwObject_thunk(&g_sw, kAnyDerivedClass, object, nullptr);
    if (found == nullptr || !FIsLoInWorld(found)) return false;
    const Point place = place_of(found);
    x = place.x;
    y = place.y;
    return true;
}

void play_change(const std::string &name, const std::array<float, 3> &numbers) {
    if (name == "advance") return advance();
    std::fprintf(stderr, "play: %s %g %g %g\n", name.c_str(), numbers[0], numbers[1], numbers[2]);
    if (name == "place") {
        move_player({numbers[0], numbers[1], numbers[2]});
    } else if (name == "enter") {
        enter_volume(static_cast<int>(numbers[0]));
    } else if (name == "restart") {
        RestartAtTaskOid(nullptr, PdescFromLevelRow(IdCurrentLevel()), static_cast<int>(numbers[0]));
    } else if (name == "level") {
        const int row = static_cast<int>(numbers[0]);
        if (row >= 0 && row < g_clevel) RequestTransition(&g_sw, PdescFromLevelRow(row), OID_SPAWN_DEFAULT, -1, 4, -1);
    }
}

// SLY2_TRACE_OBJECT=ID: each read at which that object stands somewhere else, whoever moves it.
void trace_followed_object(unsigned long long read) {
    static const char *const wanted = std::getenv("SLY2_TRACE_OBJECT");
    if (wanted == nullptr) return;
    LO *object = PloFindSwObject_thunk(&g_sw, 0x405, std::atoi(wanted), nullptr);
    if (object == nullptr) return;
    static Point known;
    const Point place = place_of(object);
    if (__builtin_memcmp(&place, &known, sizeof place) == 0) return;
    known = place;
    std::fprintf(stderr, "play: read %llu object %d at %.1f %.1f %.1f\n", read, object->oid, place.x, place.y, place.z);
}

void play_trace(unsigned long long read) {
    static std::map<int, int> states;  // of each task, by its object id
    static int level = -1;
    if (IdCurrentLevel() != level) {
        level = IdCurrentLevel();
        states.clear();
        std::fprintf(stderr, "play: read %llu level %d of %d\n", read, level, g_clevel);
    }
    trace_followed_object(read);
    PO *player = PpoSwFocusBase(&g_sw);
    if (player == nullptr) return;
    trace_sequences(read, states.empty());
    trace_patrols(read);
    static LO *tasks[kTaskLimit];
    const int count = CploFindSwObjectsByClass(&g_sw, 5, CID_TASK, nullptr, kTaskLimit, tasks);
    for (int index = 0; index < count && index < kTaskLimit; ++index) {
        const TASK *task = static_cast<TASK *>(tasks[index]);
        const auto known = states.find(task->oid);
        if (known != states.end() && known->second == task->state) continue;
        if (states.empty()) {
            trace_volume_buttons();
            trace_attach_points();
        }
        states[task->oid] = task->state;
        std::fprintf(stderr, "play: read %llu task %d %s, job %d", read, task->oid, name_of_state(task->state), task->job ? task->job->oid : -1);
        if (task->levelRow != -1) std::fprintf(stderr, ", in level %d", task->levelRow);
        if (task->ploMarker != nullptr) {
            const Point marker = place_of(task->ploMarker);
            std::fprintf(stderr, ", marker %.0f %.0f %.0f", marker.x, marker.y, marker.z);
        }
        for (int before = 0; before < task->cprereq; ++before) std::fprintf(stderr, "%s %d", before ? "" : ", after", task->aprereq[before]->oid);
        std::fprintf(stderr, "\n");
    }
    if (FIsBasicDerivedFrom(player, CID_JT)) {  // each change of what the character does, however short
        static std::array<int, 4> known{};
        JT *character = static_cast<JT *>(player);
        const int jump = static_cast<const JMP *>(character->PvJmp())->state;
        const std::array<int, 4> now{character->Slot89(), character->field_0x4CC, character->attachKind, jump};
        if (now != known) {
            known = now;
            std::fprintf(stderr, "play: read %llu now, jump %d, ", read, jump);
            print_character(character);
        }
    }
    if (read % kReadsBetweenLines != 0) return;
    const Point place = place_of(player);
    std::fprintf(stderr, "play: read %llu player %d at %.0f %.0f %.0f, job %d, task %d, clock %.3f of %.3f s\n", read, player->oid, place.x, place.y, place.z,
                 g_sw.pjobCurrent ? g_sw.pjobCurrent->oid : -1, g_sw.ptaskCurrent ? g_sw.ptaskCurrent->oid : -1, g_2dded0.tReal, seconds_run());
    if (FIsBasicDerivedFrom(player, CID_JT)) {
        std::fprintf(stderr, "play:   character ");
        print_character(static_cast<JT *>(player));
    }
    trace_breakables(read);
    trace_beacons(read);
    trace_reachable();
    trace_candidates();
    trace_volumes_around(player);
}

}  // namespace sly2::host
