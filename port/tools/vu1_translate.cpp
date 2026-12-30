// SPDX-License-Identifier: AGPL-3.0-or-later
// Translates VU1 microprograms to C++ while the port is built (vu1_programs.py finds them on the player's disc and runs this). What it writes is
// made from the game's data and stays in the build's directory.
//
//     vu1_translate PROGRAM START[,START...] [PROGRAM START[,START...] ...] > translated.cpp
//
// PROGRAM is a file with the program memory from its start, START a byte address the game starts it at. What an instruction waits for registers
// depends on the results on their way when it is reached (vu1_instructions.h: Pipeline), so an instruction is written once for each state it can be
// reached in, and its successors are jumps to others. The calls of a subroutine are followed to tell where its return can lead. Whatever is not
// foreseen goes on in the interpreter, from the state the machine is in.

#include <cstdio>
#include <cstdlib>
#include <deque>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <tuple>
#include <vector>

#include "vu1_instructions.h"

using namespace sly2::host;
using namespace sly2::host::vu1_detail;

namespace {

enum class Jump { kNone, kAlways, kPerhaps, kRegister };

struct Code {
    uint64_t words = 0;
    Instruction instruction;
    Jump jump = Jump::kNone;
    bool links = false;
    uint32_t target = 0;  // unless a register has it
    int link_register = 0, jump_register = 0;
};

Code Read(const std::vector<uint64_t> &program, uint32_t address) {
    Code code;
    code.words = program[address / 8];
    code.instruction = TakeApart(code.words);
    if (code.instruction.sets_i) return code;
    const uint32_t low = static_cast<uint32_t>(code.words), operation = low >> 25;
    code.target = (address + 8 + SignExtend(low & 0x7FF, 11) * 8) & kProgramMask;
    code.links = operation == 0x21 || operation == 0x25;
    code.link_register = low >> 16 & 15;
    code.jump_register = low >> 11 & 15;
    if (operation == 0x20 || operation == 0x21) code.jump = Jump::kAlways;
    else if (operation == 0x24 || operation == 0x25) code.jump = Jump::kRegister;
    else if (operation == 0x28 || operation == 0x29 || (operation >= 0x2C && operation <= 0x2F)) code.jump = Jump::kPerhaps;
    return code;
}

// Where the jumps by register can lead: for each, the instructions after the calls whose subroutine reaches it with the same link register.
std::map<uint32_t, std::set<uint32_t>> FindReturns(const std::vector<uint64_t> &program) {
    const uint32_t bytes = static_cast<uint32_t>(program.size() * 8);
    // A program that stops halfway keeps the address to go on at in the data memory: a number it loads, of the instruction behind an end or a jump away. A call or a jump
    // by register that no other call explains may lead to each of them.
    std::set<uint32_t> resumes;
    for (uint32_t address = 0; address < bytes; address += 8) {
        const uint32_t low = static_cast<uint32_t>(program[address / 8]);
        if (Read(program, address).instruction.sets_i || low >> 25 != 0x08 || (low >> 11 & 15) != 0) continue;  // a number to an integer register
        const uint32_t to = ((low & 0x7FF) | (low >> 10 & 0x7800)) * 8;
        if (to < 16 || to >= bytes) continue;
        const Code last = Read(program, to - 16);
        if (last.instruction.ends || (!last.links && (last.jump == Jump::kAlways || last.jump == Jump::kRegister))) resumes.insert(to);
    }
    std::map<uint32_t, std::set<uint32_t>> returns;
    for (uint32_t call = 0; call < bytes; call += 8) {
        const Code caller = Read(program, call);
        if (!caller.links) continue;
        std::vector<uint32_t> open = {caller.target};
        if (caller.jump == Jump::kRegister) open.assign(resumes.begin(), resumes.end());
        std::set<uint32_t> seen;
        while (!open.empty()) {
            const uint32_t address = open.back();
            open.pop_back();
            if (address >= bytes || !seen.insert(address).second) continue;
            const Code code = Read(program, address);
            if (code.jump == Jump::kNone) {
                open.push_back(address + 8);
            } else if (code.links) {
                open.push_back(address + 16);  // a call of its own comes back
            } else if (code.jump == Jump::kRegister) {
                if (code.jump_register == caller.link_register) returns[address].insert(call + 16);
            } else {
                open.push_back(code.target);
                if (code.jump == Jump::kPerhaps) open.push_back(address + 16);
            }
        }
    }
    for (uint32_t address = 0; address < bytes; address += 8) {
        if (Read(program, address).jump == Jump::kRegister && returns.count(address) == 0) returns[address] = resumes;
    }
    return returns;
}

struct Place {
    uint32_t address = 0;
    Pipeline before;
    int32_t branch = -1;  // the address of the branch right before it
    bool ending = false;  // the instruction before it ends the program

    auto key() const {
        std::string bytes;
        for (const Results &results : before.results) {
            for (const uint8_t value : {results.upper, results.upper_mask, results.lower, results.lower_mask, results.integer}) bytes.push_back(static_cast<char>(value));
        }
        return std::make_tuple(address, bytes, branch, ending);
    }
};

class Translator {
public:
    Translator(std::vector<uint64_t> program, std::vector<uint32_t> starts, int number)
        : program_(std::move(program)), starts_(std::move(starts)), returns_(FindReturns(program_)), number_(number) {}

    void write() {
        std::string entries;
        std::set<uint32_t> known(starts_.begin(), starts_.end());
        // a start is also where the program goes on after an end, which is found on the way
        std::deque<uint32_t> new_starts(known.begin(), known.end());
        while (!new_starts.empty()) {
            const uint32_t start = new_starts.front();
            new_starts.pop_front();
            if (start >= size()) continue;
            Place place;
            place.address = start;
            entries += "        case " + std::to_string(start) + ": goto " + label(place) + ";\n";
            while (!open_.empty()) {
                const Place next = open_.front();
                open_.pop_front();
                write(next);
            }
            for (const uint32_t next : ends_) {
                if (known.insert(next).second) new_starts.push_back(next);
            }
            ends_.clear();
        }
        std::printf("[[gnu::flatten]] Vu1End Program%d(Vu1 &vu, uint32_t start) {\n"
                    "    FlagPipeline mac_flags, clip_flags;\n    Machine machine(vu, mac_flags, clip_flags);\n    int32_t taken = -1;\n    uint32_t wait = 0;\n"
                    "    switch (start) {\n%s        default: return Vu1End::kNoSuchStart;\n    }\n%s}\n\n",
                    number_, entries.c_str(), body_.c_str());
        std::fprintf(stderr, "vu1 program of %zu instructions: %zu translated steps\n", program_.size(), labels_.size());
    }

private:
    uint32_t size() const { return static_cast<uint32_t>(program_.size() * 8); }

    std::string label(const Place &place) {
        const auto [found, added] = labels_.emplace(place.key(), labels_.size());
        if (added) open_.push_back(place);
        return "step_" + std::to_string(found->second);
    }

    static std::string text(const Pipeline &pipeline) {
        std::string text = "Pipeline{{";
        for (const Results &results : pipeline.results) {
            char one[64];
            std::snprintf(one, sizeof one, "{%u, %u, %u, %u, %u}, ", results.upper, results.upper_mask, results.lower, results.lower_mask, results.integer);
            text += one;
        }
        return text + "}}";
    }

    static std::string interpret(const std::string &address, const Pipeline &before, const char *branch) {
        return "return GoOn(machine, " + address + ", " + text(before) + ", " + branch + ");";
    }

    // The statement that goes on at an address.
    std::string go(uint32_t address, const Pipeline &before, int32_t branch, bool ending) {
        if (address >= size()) return interpret(std::to_string(address), before, "taken");  // `ending` is never lost: see write
        Place place;
        place.address = address;
        place.before = before;
        place.branch = branch;
        place.ending = ending;
        return "goto " + label(place) + ";";
    }

    void write(const Place &place) {
        const Code code = Read(program_, place.address);
        const Instruction &instruction = code.instruction;
        const std::string name = "step_" + std::to_string(labels_.at(place.key()));
        const uint32_t following = (place.address + 8) & kProgramMask;
        body_ += name + ":\n";
        // A branch behind a branch, an end behind an end or a branch before the end of the memory do not occur in what a compiler or a person writes.
        const bool odd = !instruction.valid || (place.branch >= 0 && code.jump != Jump::kNone) || (place.ending && (code.jump != Jump::kNone || instruction.ends)) ||
                         ((code.jump != Jump::kNone || instruction.ends) && following >= size());
        if (odd) {
            body_ += place.ending ? "    return Vu1End::kFailed;\n" : "    " + interpret(std::to_string(place.address), place.before, place.branch >= 0 ? "taken" : "-1") + "\n";
            return;
        }
        const uint32_t stall = place.before.stall(instruction);
        char step[96];
        std::snprintf(step, sizeof step, "Do<%#llxull, %u, %u>(machine);\n", static_cast<unsigned long long>(code.words), place.address, stall);
        const bool waits = instruction.waits_for_q || instruction.waits_for_p;
        body_ += std::string(waits ? "    wait = " : "    ") + step;
        if (code.jump != Jump::kNone) body_ += "    taken = machine.target;\n";

        const std::optional<Code> branch = place.branch >= 0 ? std::optional<Code>(Read(program_, static_cast<uint32_t>(place.branch))) : std::nullopt;
        if (place.ending) {
            const std::string next = std::to_string(following);
            if (!branch) {
                body_ += "    return End(machine, " + next + ");\n";
                ends_.insert(following);
            } else {
                body_ += "    return End(machine, taken >= 0 ? taken : " + next + ");\n";
                if (branch->jump == Jump::kPerhaps) ends_.insert(following);
                if (branch->jump != Jump::kRegister) ends_.insert(branch->target);
            }
            return;
        }
        const int32_t this_branch = code.jump != Jump::kNone ? static_cast<int32_t>(place.address) : -1;
        std::map<std::string, std::vector<uint32_t>> ways;  // by the cycles waited for Q or P
        for (uint32_t wait = 0; wait < (waits ? static_cast<uint32_t>(kLatency) : 1); ++wait) {
            Pipeline after = place.before;
            after.pass(std::min<uint32_t>(stall + wait, kOnTheirWay) + 1, ResultsOf(instruction));
            std::string way;
            if (!branch) {
                way = go(following, after, this_branch, instruction.ends);
            } else {
                const std::string late = "if (machine.cycle >= kCycleLimit) return Fail(machine); ";
                if (branch->jump == Jump::kAlways) {
                    way = late + go(branch->target, after, -1, instruction.ends);
                } else if (branch->jump == Jump::kPerhaps) {
                    way = "if (taken >= 0) { " + late + go(branch->target, after, -1, instruction.ends) + " } " + go(following, after, -1, instruction.ends);
                } else {
                    way = late + "switch (taken) { ";
                    const auto found = returns_.find(static_cast<uint32_t>(place.branch));
                    if (found != returns_.end() && !instruction.ends) {
                        for (const uint32_t to : found->second) {
                            if (to < size()) way += "case " + std::to_string(to) + ": " + go(to, after, -1, false) + " ";
                        }
                    }
                    way += "default: " + interpret("static_cast<uint32_t>(taken)", after, "-1") + " }";
                }
            }
            ways[way].push_back(wait);
        }
        if (ways.size() == 1) {
            body_ += "    " + ways.begin()->first + "\n";
            return;
        }
        body_ += "    switch (wait) {\n";
        for (const auto &[way, waited] : ways) {
            for (const uint32_t wait : waited) body_ += wait == kLatency - 1 ? "        default:\n" : "        case " + std::to_string(wait) + ":\n";
            body_ += "            " + way + "\n";
        }
        body_ += "    }\n";
    }

    std::vector<uint64_t> program_;
    std::vector<uint32_t> starts_;
    std::map<uint32_t, std::set<uint32_t>> returns_;
    int number_;
    std::map<decltype(Place().key()), size_t> labels_;
    std::deque<Place> open_;
    std::set<uint32_t> ends_;
    std::string body_;
};

}  // namespace

int main(int argument_count, char **arguments) {
    if (argument_count < 3 || argument_count % 2 == 0) {
        std::fprintf(stderr, "usage: vu1_translate PROGRAM START[,START...] ...\n");
        return 2;
    }
    std::puts("// written by port/tools/vu1_translate.cpp from the game's data: not for the repository\n#include \"vu1_native.h\"\n\n"
              "namespace sly2::host {\nnamespace {\n");
    std::string table;
    for (int index = 1; index < argument_count; index += 2) {
        std::FILE *file = std::fopen(arguments[index], "rb");
        if (file == nullptr) {
            std::fprintf(stderr, "no file %s\n", arguments[index]);
            return 1;
        }
        std::vector<uint64_t> program(kVu1ProgramBytes / 8);
        program.resize(std::fread(program.data(), 8, program.size(), file));
        std::fclose(file);
        std::vector<uint32_t> starts;
        for (char *at = arguments[index + 1]; *at != 0;) {
            starts.push_back(static_cast<uint32_t>(std::strtoul(at, &at, 10)));
            if (*at == ',') ++at;
        }
        const int number = index / 2;
        const uint32_t bytes = static_cast<uint32_t>(program.size() * 8);
        char row[96];
        std::snprintf(row, sizeof row, "    {%u, %#llxull, Program%d},\n", bytes, static_cast<unsigned long long>(vu1_program_hash(reinterpret_cast<const uint32_t *>(program.data()), bytes)), number);
        table += row;
        Translator(std::move(program), std::move(starts), number).write();
    }
    std::printf("const Vu1Native kPrograms[] = {\n%s};\n\n}  // namespace\n\nvoid use_translated_vu1_programs() { vu1_use_native(kPrograms, sizeof kPrograms / sizeof kPrograms[0]); }\n\n"
                "}  // namespace sly2::host\n", table.c_str());
    return 0;
}
