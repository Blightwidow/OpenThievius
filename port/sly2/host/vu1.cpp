// SPDX-License-Identifier: AGPL-3.0-or-later
// The VU1 interpreter: see vu1.h.

#include <memory>
#include <unordered_map>

#include "vu1_instructions.h"

namespace sly2::host {

using namespace vu1_detail;

namespace {

// An instruction as it is reached with certain results on their way. What it waits for them is then always the same, and so is what is on its
// way to the next one, unless it waits for Q or P too: so a program's steps are found once, and lead to one another.
struct Step {
    uint64_t words = 0;
    uint32_t address = 0, stall = 0;
    Words upper_mask, lower_mask;
    Instruction instruction;
    Pipeline before;
    Step *next[kLatency] = {};  // the instruction after it, by the cycles it waited for Q or P (kLatency - 1: that many or more)
    Step *jump = nullptr;       // the last one a branch led to
    uint32_t jump_wait = 0;     // when it had waited so long
};

struct StepKey {
    uint64_t words;
    uint32_t address;
    Pipeline before;
    bool operator==(const StepKey &) const = default;
};

struct StepHash {
    size_t operator()(const StepKey &key) const {
        uint64_t hash = key.words * 0x9E3779B97F4A7C15 ^ key.address;
        for (const Results &results : key.before.results) {
            for (const uint8_t value : {results.upper, results.upper_mask, results.lower, results.lower_mask, results.integer}) hash = (hash ^ value) * 0x100000001B3;
        }
        return static_cast<size_t>(hash ^ hash >> 32);
    }
};

}  // namespace

struct Vu1Instructions {
    std::unordered_map<StepKey, std::unique_ptr<Step>, StepHash> steps;

    Step *find(uint64_t words, uint32_t address, const Pipeline &before) {
        std::unique_ptr<Step> &step = steps[StepKey{words, address, before}];
        if (step == nullptr) {
            step = std::make_unique<Step>();
            step->words = words;
            step->address = address;
            step->instruction = TakeApart(words);
            step->before = before;
            step->stall = before.stall(step->instruction);
            step->upper_mask = kMasks[step->instruction.upper_mask];
            step->lower_mask = kMasks[step->instruction.mask];
        }
        return step.get();
    }
};

namespace {

constexpr size_t kMostSteps = 0x10000;  // far more than the game's programs have

Pipeline After(const Step &step, uint32_t wait) {
    Pipeline pipeline = step.before;
    pipeline.pass(std::min<uint32_t>(step.stall + wait, kOnTheirWay) + 1, ResultsOf(step.instruction));
    return pipeline;
}

const Vu1Native *g_native = nullptr;
size_t g_native_count = 0;

}  // namespace

bool vu1_detail::Interpret(Machine &machine, const Pipeline &before, int32_t branch) {
    Vu1 &vu = machine.vu;
    Vu1Instructions &instructions = *vu.instructions;
    if (instructions.steps.size() > kMostSteps) instructions.steps.clear();
    const auto words_at = [&vu](uint32_t address) {
        uint64_t words;
        std::memcpy(&words, &vu.program[address / 4], 8);
        return words;
    };
    bool ending = false;
    Step *step = instructions.find(words_at(machine.pc), machine.pc, before);
    while (machine.cycle < kCycleLimit) {
        const Instruction &instruction = step->instruction;
        if (!instruction.valid) return false;
        const uint32_t wait = std::min<uint32_t>(Perform(machine, instruction, step->stall, step->upper_mask, step->lower_mask), kLatency - 1);
        const bool jumps = branch >= 0;
        const uint32_t pc = machine.pc = jumps ? static_cast<uint32_t>(branch) : (machine.pc + 8) & kProgramMask;
        branch = machine.target;
        if (ending) {
            machine.end(pc);
            return true;
        }
        ending = instruction.ends;

        const uint64_t words = words_at(pc);
        if (!jumps) {
            Step *&next = step->next[wait];
            if (next == nullptr || next->words != words) next = instructions.find(words, pc, After(*step, wait));
            step = next;
        } else {
            if (step->jump == nullptr || step->jump->address != pc || step->jump_wait != wait || step->jump->words != words) {
                step->jump = instructions.find(words, pc, After(*step, wait));
                step->jump_wait = wait;
            }
            step = step->jump;
        }
    }
    return false;
}

void vu1_use_native(const Vu1Native *programs, size_t count) {
    g_native = programs;
    g_native_count = count;
}

uint64_t vu1_program_hash(const uint32_t *program, uint32_t bytes) {
    uint64_t hash = bytes;
    for (uint32_t index = 0; index < bytes / 8; ++index) {
        uint64_t words;
        std::memcpy(&words, &program[index * 2], 8);
        hash = (hash ^ words) * 0x9E3779B97F4A7C15;
        hash ^= hash >> 32;
    }
    return hash;
}

Vu1::Vu1() : instructions(std::make_unique<Vu1Instructions>()) {}
Vu1::~Vu1() = default;

bool Vu1::run(uint32_t start) {
    vf[0].f[0] = vf[0].f[1] = vf[0].f[2] = 0;
    vf[0].f[3] = 1;
    vi[0] = 0;
    if (changed) {
        changed = false;
        native = nullptr;
        for (size_t index = 0; index < g_native_count && native == nullptr; ++index) {
            if (vu1_program_hash(program, g_native[index].bytes) == g_native[index].hash) native = &g_native[index];
        }
    }
    if (native != nullptr) {
        const Vu1End end = native->run(*this, start & kProgramMask);
        if (end != Vu1End::kNoSuchStart) return end == Vu1End::kEnded;
    }
    FlagPipeline mac_flags, clip_flags;
    Machine machine(*this, mac_flags, clip_flags);
    machine.pc = start & kProgramMask;
    const bool ended = Interpret(machine, Pipeline(), -1);
    machine.keep_registers();
    return ended;
}

uint32_t vu1_packet_quadwords(const Vu1 &vu, uint32_t address) {
    uint32_t total = 0;
    while (total < kVu1Quadwords) {
        uint64_t tag;
        std::memcpy(&tag, vu.data[(address + total) & kDataMask], 8);
        const uint32_t loops = tag & 0x7FFF, format = (tag >> 58) & 3;
        uint32_t registers = (tag >> 60) & 15;
        if (registers == 0) registers = 16;
        total += 1 + (format == 0 ? loops * registers : format == 1 ? (loops * registers + 1) / 2 : loops);
        if ((tag >> 15 & 1) != 0) return total <= kVu1Quadwords ? total : 0;
    }
    return 0;
}

}  // namespace sly2::host
