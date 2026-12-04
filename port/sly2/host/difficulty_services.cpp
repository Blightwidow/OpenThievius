// SPDX-License-Identifier: AGPL-3.0-or-later
// OnDifficultyEvent (0x154A90) on a host. The decompilation's draft (nonmatching/new_154a80, an m2c dump) reads and writes the difficulty record and
// the event's object at retail's 4-byte-pointer offsets, so it cannot be staged; this does what the function does over the real types.
//
// What it does: the difficulty record keeps the three last "suck" values (how well the player is doing, 0 to 1) as paths into the game's save data.
// Event 3 (a game is loaded) points the record at its parameters and makes the paths "suck_history/mission_0" to "mission_2". Event 34 (a job
// ended) moves mission_1 to mission_0 and mission_2 to mission_1 and stores the ended job's own suck value as mission_2. Events 16 and 29 add the
// parameters' kill step to the suck value; event 37 adds the tick step when the task's job is the current one and the task has just been completed
// once (state 2, one completion).

#include "cref.h"
#include "gamesave.h"
#include "job.h"
#include "sw.h"

struct SAVEPATH;

// the record and its parameters, as OnDifficultyGameLoad_file.cpp declares them (the paths hold pointers: a host's are 8 bytes)
struct DIFFPARAMS {
    float field_0x0;
    float field_0x4;
    float killStep;  // 0x8: added to the suck value by events 16 and 29
    float tickStep;  // 0xC: added by event 37
};

struct DIFFICULTY {
    int nBreak;
    int nPrize;
    void* path0;
    void* path1;
    void* path2;
    DIFFPARAMS* pparams;
};

// the object whose word at 0xA8 points at the suck value, as GetSuck and ChangeSuck read it (OnDifficultyGameLoad_file.cpp)
struct SUCKER {
    unsigned char unknown_0x0[0xA8];
    float* psuck;
};

extern "C" {
extern unsigned int D_002BDC00[];  // the parameters
void AddSuck(void* difficulty, float step);
CRef RefGetGameSaveValue(void* path, SAVEDATA* data);
CRef RefSetGameSaveValue(SAVEPATH* path, CRef* value, SAVEDATA* data);
extern SW B_003DD490;
}
SAVEPATH* PsavepathNew(const char* first, ...);

namespace {

constexpr int kEventGameLoaded = 3;
constexpr int kEventKilledA = 16;
constexpr int kEventKilledB = 29;
constexpr int kEventJobEnded = 34;
constexpr int kEventTaskState = 37;

void Store(void* path, const CRef& value) {
    CRef copy(value);
    CRef result = RefSetGameSaveValue(static_cast<SAVEPATH*>(path), &copy, &B_003D4A60);
    (void)result;
}

}  // namespace

extern "C" void OnDifficultyEvent(DIFFICULTY* difficulty, int event, void* argument) {
    switch (event) {
        case kEventGameLoaded:
            difficulty->pparams = reinterpret_cast<DIFFPARAMS*>(D_002BDC00);
            difficulty->path0 = PsavepathNew("suck_history", "mission_0", 0);
            difficulty->path1 = PsavepathNew("suck_history", "mission_1", 0);
            difficulty->path2 = PsavepathNew("suck_history", "mission_2", 0);
            break;
        case kEventJobEnded: {
            Store(difficulty->path0, RefGetGameSaveValue(difficulty->path1, &B_003D4A60));
            Store(difficulty->path1, RefGetGameSaveValue(difficulty->path2, &B_003D4A60));
            CRef suck(0, TAGK_F32);
            suck.m_tag.m_g = *static_cast<SUCKER*>(argument)->psuck;
            Store(difficulty->path2, suck);
            break;
        }
        case kEventTaskState: {
            TASK* task = static_cast<TASK*>(argument);
            if (static_cast<void*>(B_003DD490.pjobCurrent) == static_cast<void*>(task->job) && task->state == 2 && task->cComplete == 1)
                AddSuck(difficulty, difficulty->pparams->tickStep);
            break;
        }
        case kEventKilledA:
        case kEventKilledB:
            AddSuck(difficulty, difficulty->pparams->killStep);
            break;
        default:
            break;
    }
}
