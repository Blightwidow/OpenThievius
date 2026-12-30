// SPDX-License-Identifier: AGPL-3.0-or-later
// What a translated VU1 program (port/tools/vu1_translate.cpp) is made of: an instruction at an address, whose operands and stall are known when it is
// compiled, and the ways out of the program.
#pragma once

#include "vu1_instructions.h"

namespace sly2::host {

using namespace vu1_detail;

// Gives the cycles it waited for Q or P, kLatency - 1 when that many or more.
template <uint64_t words, uint32_t address, uint32_t stall>
[[gnu::always_inline]] inline uint32_t Do(Machine &machine) {
    static constexpr Instruction instruction = TakeApart(words);
    machine.pc = address;
    return std::min<uint32_t>(Perform(machine, instruction, stall, kMasks[instruction.upper_mask], kMasks[instruction.mask]), kLatency - 1);
}

[[gnu::always_inline]] inline Vu1End End(Machine &machine, uint32_t next) {
    machine.end(next);
    machine.keep_registers();
    return Vu1End::kEnded;
}

[[gnu::always_inline]] inline Vu1End Fail(Machine &machine) {
    machine.keep_registers();
    return Vu1End::kFailed;
}

[[gnu::noinline]] inline Vu1End InterpretRest(Machine machine, const Pipeline &before, int32_t branch) {  // a copy: the caller's stays in registers
    const bool ended = Interpret(machine, before, branch);
    machine.keep_registers();
    return ended ? Vu1End::kEnded : Vu1End::kFailed;
}

[[gnu::always_inline]] inline Vu1End GoOn(Machine &machine, uint32_t address, const Pipeline &before, int32_t branch) {
    machine.pc = address;
    return InterpretRest(machine, before, branch);
}

void use_translated_vu1_programs();  // the translated file's

}  // namespace sly2::host
