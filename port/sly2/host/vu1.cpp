// SPDX-License-Identifier: AGPL-3.0-or-later
// The VU1 interpreter: see vu1.h.

#include "vu1.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <memory>
#include <unordered_map>

namespace sly2::host {
namespace {

constexpr uint32_t kProgramMask = kVu1ProgramBytes - 8;
constexpr uint32_t kDataMask = kVu1Quadwords - 1;
constexpr uint32_t kCycleLimit = 4000000;  // more than a frame of the console's clock
constexpr int kLatency = 4;                // of the vector units, loads and flags
constexpr uint32_t kMaximum = 0x7F7FFFFF;  // the largest number: there are no infinities
constexpr uint32_t kEndBit = 1u << 30, kImmediateBit = 1u << 31;

// four components at a time
using Floats = float __attribute__((vector_size(16)));
using Words = uint32_t __attribute__((vector_size(16)));
using Integers = int32_t __attribute__((vector_size(16)));

Floats Every(float value) { return Floats{value, value, value, value}; }

// a component mask of an instruction (bit 3 is x, bit 0 is w) as whole words
constexpr uint32_t Whole(int mask, int bit) { return (mask >> bit & 1) != 0 ? 0xFFFFFFFF : 0; }
#define SLY2_MASK(mask) Words{Whole(mask, 3), Whole(mask, 2), Whole(mask, 1), Whole(mask, 0)}
const Words kMasks[16] = {SLY2_MASK(0), SLY2_MASK(1), SLY2_MASK(2), SLY2_MASK(3), SLY2_MASK(4), SLY2_MASK(5), SLY2_MASK(6), SLY2_MASK(7),
                          SLY2_MASK(8), SLY2_MASK(9), SLY2_MASK(10), SLY2_MASK(11), SLY2_MASK(12), SLY2_MASK(13), SLY2_MASK(14), SLY2_MASK(15)};
#undef SLY2_MASK

Words Choose(Words mask, Words yes, Words no) { return (yes & mask) | (no & ~mask); }

uint32_t Bits(float value) {
    uint32_t bits;
    std::memcpy(&bits, &value, 4);
    return bits;
}

float Number(uint32_t bits) {
    float value;
    std::memcpy(&value, &bits, 4);
    return value;
}

// an operand or a result as the unit has it: a denormal is zero, an exponent of 255 the largest number
float Clean(float value) {
    const uint32_t bits = Bits(value), exponent = bits & 0x7F800000;
    if (exponent == 0) return Number(bits & 0x80000000);
    if (exponent == 0x7F800000) return Number((bits & 0x80000000) | kMaximum);
    return value;
}

Floats Clean(Floats value) {
    const Words bits = (Words)value, exponent = bits & 0x7F800000, sign = bits & 0x80000000;
    const Words kept = Choose((Words)(exponent == 0), sign, bits);
    return (Floats)Choose((Words)(exponent == 0x7F800000), sign | kMaximum, kept);
}

int32_t SignExtend(uint32_t value, int bits) { return static_cast<int32_t>(value << (32 - bits)) >> (32 - bits); }

// MAX and MINI compare the numbers' bits as sign and magnitude
Integers Order(Words bits) { return (Integers)Choose((Words)((Integers)bits < 0), -(bits & 0x7FFFFFFF), bits); }

int32_t ToFixed(float value, int fraction_bits) {
    const double scaled = static_cast<double>(Clean(value)) * (1 << fraction_bits);
    if (scaled >= 2147483647.0) return 0x7FFFFFFF;
    if (scaled <= -2147483648.0) return INT32_MIN;
    return static_cast<int32_t>(scaled);
}

// Flags on their way: each shows four cycles after its instruction. They are looked at only when an instruction reads the flags or changes
// them otherwise, or when the queue is full: at most two results come in a cycle, so the oldest of eight has shown by then.
struct FlagPipeline {
    uint32_t cycles[8], values[8];
    uint32_t first = 0, end = 0;

    template <typename Apply>
    void push(uint32_t cycle, uint32_t value, Apply apply) {
        if (end - first == 8) apply(values[first++ % 8]);
        cycles[end % 8] = cycle;
        values[end++ % 8] = value;
    }

    template <typename Apply>
    void settle(uint32_t cycle, Apply apply) {
        while (first != end && cycles[first % 8] <= cycle) apply(values[first++ % 8]);
    }
};

struct Machine;
struct Instruction;
using Operation = Floats (*)(Machine &machine, const Instruction &instruction);  // gives what its destination register gets

constexpr int kAccumulator = 32, kNowhere = 33;  // registers beside the 32: ACC, and one that takes what goes nowhere
constexpr int kNoWait = 16;                      // an integer register that is always ready

// An instruction taken apart.
struct Instruction {
    Operation upper = nullptr, lower = nullptr;
    uint32_t low = 0;
    int32_t immediate = 0;
    // what it waits for: registers and the components of each
    uint8_t wait_register[4] = {}, wait_mask[4] = {};
    uint8_t wait_integer[2] = {kNoWait, kNoWait};
    uint8_t loaded_integer = kNoWait;  // the integer register it loads, which shows as late as a vector register
    bool waits_for_q = false, waits_for_p = false;
    bool valid = true, ends = false, sets_i = false;
    uint8_t upper_fs = 0, upper_ft = 0, upper_target = kNowhere, upper_mask = 0;
    uint8_t is = 0, it = 0, id = 0, mask = 0, from = 0, to = 0, lower_target = kNowhere;
};

struct Machine {
    Vu1 &vu;
    uint32_t cycle = 0, pc = 0;
    int32_t target = -1;                // of a branch the instruction takes
    Floats registers[34];
    FlagPipeline mac_flags, clip_flags;
    uint32_t q_cycle = 0, p_cycle = 0;
    float q_next = 0, p_next = 0;
    bool q_pending = false, p_pending = false;
    uint32_t clip_newest;               // CLIP shifts the newest flags, shown or not
    int old_register = -1;              // the integer register the last instruction changed, for a branch right after it
    uint16_t old_value = 0;
    uint32_t old_cycle = 0;

    explicit Machine(Vu1 &unit) : vu(unit), clip_newest(unit.clip) {
        std::memcpy(registers, unit.vf, sizeof unit.vf);
        std::memcpy(&registers[kAccumulator], &unit.acc, 16);
        registers[kNowhere] = Floats{};
    }

    void keep_registers() {
        std::memcpy(vu.vf, registers, sizeof vu.vf);
        std::memcpy(&vu.acc, &registers[kAccumulator], 16);
    }

    void show_mac(uint32_t mac) {
        const uint32_t now = ((mac & 0x000F) != 0 ? 1 : 0) | ((mac & 0x00F0) != 0 ? 2 : 0) | ((mac & 0x0F00) != 0 ? 4 : 0) | ((mac & 0xF000) != 0 ? 8 : 0);
        vu.mac = mac;
        vu.status = (vu.status & 0xFF0) | now | (now << 6);
    }
    void push_mac(uint32_t mac) { mac_flags.push(cycle + kLatency, mac, [this](uint32_t value) { show_mac(value); }); }
    void settle_mac() { mac_flags.settle(cycle, [this](uint32_t value) { show_mac(value); }); }
    void push_clip(uint32_t clip) {
        clip_newest = clip;
        clip_flags.push(cycle + kLatency, clip, [this](uint32_t value) { vu.clip = value; });
    }
    uint32_t clip() {
        clip_flags.settle(cycle, [this](uint32_t value) { vu.clip = value; });
        return vu.clip;
    }
    float q() {
        if (q_pending && q_cycle <= cycle) {
            q_pending = false;
            vu.q = q_next;
        }
        return vu.q;
    }
    float p() {
        if (p_pending && p_cycle <= cycle) {
            p_pending = false;
            vu.p = p_next;
        }
        return vu.p;
    }

    uint32_t integer(uint32_t reg) const { return vu.vi[reg]; }

    void write_integer(uint32_t reg, uint32_t value, bool shows_to_branch = false) {
        if (reg == 0) return;
        if (!shows_to_branch) {
            old_register = static_cast<int>(reg);
            old_value = vu.vi[reg];
            old_cycle = cycle;
        }
        vu.vi[reg] = static_cast<uint16_t>(value);
    }

    uint16_t branch_integer(uint32_t reg) const {
        return static_cast<int>(reg) == old_register && cycle == old_cycle + 1 ? old_value : vu.vi[reg];
    }

    uint32_t *quadword(uint32_t address) { return vu.data[address & kDataMask]; }

    Floats load(uint32_t address) {
        Floats value;
        std::memcpy(&value, quadword(address), 16);
        return value;
    }

    void store(uint32_t address, uint32_t mask, Words value) {
        Words old;
        std::memcpy(&old, quadword(address), 16);
        old = Choose(kMasks[mask], value, old);
        std::memcpy(quadword(address), &old, 16);
    }

    void load_integer(uint32_t reg, uint32_t mask, uint32_t address) {
        uint32_t value = 0;
        for (int component = 3; component >= 0; --component) {
            if ((mask & (8u >> component)) != 0) value = quadword(address)[component];  // the first one named stays
        }
        write_integer(reg, value, true);
    }

    void start_divide(float value, int cycles, uint32_t flags) {
        q();
        settle_mac();
        q_next = Clean(value);
        q_cycle = cycle + cycles;
        q_pending = true;
        vu.status = (vu.status & ~0x30u) | flags | (flags << 6);
    }

    void start_function(float value, int cycles) {
        p();
        p_next = Clean(value);
        p_cycle = cycle + cycles;
        p_pending = true;
    }

    void advance_random() {
        const uint32_t x = (vu.r >> 4) & 1, y = (vu.r >> 22) & 1;
        vu.r = 0x3F800000 | (((vu.r << 1) ^ x ^ y) & 0x7FFFFF);
    }

    bool run();
};

// ---- the upper half ----

enum Arithmetic { kAdd, kSub, kMul, kMadd, kMsub };
enum Operand { kX, kY, kZ, kW, kVector, kQ, kI };

template <Operand operand>
Floats Second(Machine &machine, const Instruction &instruction) {
    if constexpr (operand == kQ) return Every(machine.q());
    else if constexpr (operand == kI) return Every(machine.vu.i);
    else if constexpr (operand == kVector) return machine.registers[instruction.upper_ft];
    else return Every(machine.registers[instruction.upper_ft][operand]);
}

// One arithmetic operation of the four components, with its flags.
template <Arithmetic arithmetic>
Floats Calculate(Machine &machine, uint32_t mask, Floats a, Floats b) {
    const Floats left = Clean(a), right = Clean(b);
    Floats result;
    if constexpr (arithmetic == kAdd) result = left + right;
    else if constexpr (arithmetic == kSub) result = left - right;
    else if constexpr (arithmetic == kMul) result = left * right;
    else if constexpr (arithmetic == kMadd) result = Clean(machine.registers[kAccumulator]) + Clean(left * right);
    else result = Clean(machine.registers[kAccumulator]) - Clean(left * right);
    const Words raw = (Words)result, exponent = raw & 0x7F800000, none = (Words)(exponent == 0);
    constexpr Words kZero = {8, 4, 2, 1};
    const Words flags = (none & kZero) | ((Words)((Integers)raw < 0) & (kZero << 4)) | (none & (Words)((raw & 0x7FFFFF) != 0) & (kZero << 8))  // underflow
                        | ((Words)(exponent == 0x7F800000) & (kZero << 12));                                                                 // overflow
    machine.push_mac(__builtin_reduce_or(flags & kMasks[mask]));
    return Clean(result);
}

template <Arithmetic arithmetic, Operand operand>
Floats Arithmetically(Machine &machine, const Instruction &instruction) {
    return Calculate<arithmetic>(machine, instruction.upper_mask, machine.registers[instruction.upper_fs], Second<operand>(machine, instruction));
}

template <bool maximum, Operand operand>
Floats Extreme(Machine &machine, const Instruction &instruction) {
    const Words a = (Words)machine.registers[instruction.upper_fs], b = (Words)Second<operand>(machine, instruction);
    return (Floats)Choose((Words)(maximum ? Order(a) >= Order(b) : Order(a) <= Order(b)), a, b);
}

template <Arithmetic arithmetic>
Floats Outer(Machine &machine, const Instruction &instruction) {
    const Floats a = machine.registers[instruction.upper_fs], b = machine.registers[instruction.upper_ft];
    return Calculate<arithmetic>(machine, 0xE, Floats{a[1], a[2], a[0], 0}, Floats{b[2], b[0], b[1], 0});
}

template <int fraction>
Floats FromFixed(Machine &machine, const Instruction &instruction) {
    return __builtin_convertvector((Integers)machine.registers[instruction.upper_fs], Floats) * (1.0f / (1 << fraction));
}

template <int fraction>
Floats Fixed(Machine &machine, const Instruction &instruction) {
    const Floats a = machine.registers[instruction.upper_fs];
    return (Floats)Integers{ToFixed(a[0], fraction), ToFixed(a[1], fraction), ToFixed(a[2], fraction), ToFixed(a[3], fraction)};
}

Floats Absolute(Machine &machine, const Instruction &instruction) { return (Floats)((Words)machine.registers[instruction.upper_fs] & 0x7FFFFFFF); }

Floats Clip(Machine &machine, const Instruction &instruction) {
    const Floats a = Clean(machine.registers[instruction.upper_fs]);
    const float limit = std::fabs(Clean(machine.registers[instruction.upper_ft][3]));
    const Words above = (Words)(a > limit) & Words{1, 4, 16, 0}, below = (Words)(a < -limit) & Words{2, 8, 32, 0};
    machine.push_clip(((machine.clip_newest << 6) | __builtin_reduce_or(above | below)) & 0xFFFFFF);
    return {};
}

Floats Nothing(Machine &, const Instruction &) { return {}; }

template <Arithmetic arithmetic>
Operation ByLane(uint32_t lane) {
    static constexpr Operation kLanes[4] = {Arithmetically<arithmetic, kX>, Arithmetically<arithmetic, kY>, Arithmetically<arithmetic, kZ>, Arithmetically<arithmetic, kW>};
    return kLanes[lane & 3];
}

template <bool maximum>
Operation ExtremeByLane(uint32_t lane) {
    static constexpr Operation kLanes[4] = {Extreme<maximum, kX>, Extreme<maximum, kY>, Extreme<maximum, kZ>, Extreme<maximum, kW>};
    return kLanes[lane & 3];
}

void TakeUpperApart(uint32_t word, Instruction &instruction) {
    const uint32_t op = word & 0x3F, dest = (word >> 21) & 15, ft = (word >> 16) & 31, fs = (word >> 11) & 31, fd = (word >> 6) & 31;
    instruction.upper_fs = fs;
    instruction.upper_ft = ft;
    const auto wait = [&](uint32_t fs_mask, uint32_t ft_mask) {
        instruction.wait_register[0] = fs;
        instruction.wait_mask[0] = fs_mask;
        instruction.wait_register[1] = ft;
        instruction.wait_mask[1] = ft_mask;
    };
    const auto writes = [&](uint32_t reg, uint32_t mask) {
        instruction.upper_target = reg == 0 ? kNowhere : reg;
        instruction.upper_mask = mask;
    };
    const uint32_t lane = 8u >> (op & 3);
    if (op < 0x3C) {
        writes(fd, dest);
        wait(dest, op < 0x1C ? lane : op >= 0x28 ? dest : 0);
        switch (op) {
            case 0x00: case 0x01: case 0x02: case 0x03: instruction.upper = ByLane<kAdd>(op); return;
            case 0x04: case 0x05: case 0x06: case 0x07: instruction.upper = ByLane<kSub>(op); return;
            case 0x08: case 0x09: case 0x0A: case 0x0B: instruction.upper = ByLane<kMadd>(op); return;
            case 0x0C: case 0x0D: case 0x0E: case 0x0F: instruction.upper = ByLane<kMsub>(op); return;
            case 0x10: case 0x11: case 0x12: case 0x13: instruction.upper = ExtremeByLane<true>(op); return;
            case 0x14: case 0x15: case 0x16: case 0x17: instruction.upper = ExtremeByLane<false>(op); return;
            case 0x18: case 0x19: case 0x1A: case 0x1B: instruction.upper = ByLane<kMul>(op); return;
            case 0x1C: instruction.upper = Arithmetically<kMul, kQ>; return;
            case 0x1D: instruction.upper = Extreme<true, kI>; return;
            case 0x1E: instruction.upper = Arithmetically<kMul, kI>; return;
            case 0x1F: instruction.upper = Extreme<false, kI>; return;
            case 0x20: instruction.upper = Arithmetically<kAdd, kQ>; return;
            case 0x21: instruction.upper = Arithmetically<kMadd, kQ>; return;
            case 0x22: instruction.upper = Arithmetically<kAdd, kI>; return;
            case 0x23: instruction.upper = Arithmetically<kMadd, kI>; return;
            case 0x24: instruction.upper = Arithmetically<kSub, kQ>; return;
            case 0x25: instruction.upper = Arithmetically<kMsub, kQ>; return;
            case 0x26: instruction.upper = Arithmetically<kSub, kI>; return;
            case 0x27: instruction.upper = Arithmetically<kMsub, kI>; return;
            case 0x28: instruction.upper = Arithmetically<kAdd, kVector>; return;
            case 0x29: instruction.upper = Arithmetically<kMadd, kVector>; return;
            case 0x2A: instruction.upper = Arithmetically<kMul, kVector>; return;
            case 0x2B: instruction.upper = Extreme<true, kVector>; return;
            case 0x2C: instruction.upper = Arithmetically<kSub, kVector>; return;
            case 0x2D: instruction.upper = Arithmetically<kMsub, kVector>; return;
            case 0x2E:  // OPMSUB: crossed components
                writes(fd, 0xE);
                wait(0xE, 0xE);
                instruction.upper = Outer<kMsub>;
                return;
            case 0x2F: instruction.upper = Extreme<false, kVector>; return;
            default: instruction.valid = false; instruction.upper = Nothing; return;
        }
    }
    const uint32_t special = ((word >> 4) & 0x7C) | (word & 3);
    const auto accumulates = [&](Operation operation) {
        writes(kAccumulator, dest);
        instruction.upper = operation;
    };
    const auto converts = [&](Operation operation) {
        writes(ft, dest);
        instruction.upper = operation;
    };
    wait(dest, special < 0x10 || (special >= 0x18 && special < 0x1C) ? lane : special >= 0x28 ? dest : 0);
    switch (special) {
        case 0x00: case 0x01: case 0x02: case 0x03: accumulates(ByLane<kAdd>(special)); return;
        case 0x04: case 0x05: case 0x06: case 0x07: accumulates(ByLane<kSub>(special)); return;
        case 0x08: case 0x09: case 0x0A: case 0x0B: accumulates(ByLane<kMadd>(special)); return;
        case 0x0C: case 0x0D: case 0x0E: case 0x0F: accumulates(ByLane<kMsub>(special)); return;
        case 0x10: converts(FromFixed<0>); return;
        case 0x11: converts(FromFixed<4>); return;
        case 0x12: converts(FromFixed<12>); return;
        case 0x13: converts(FromFixed<15>); return;
        case 0x14: converts(Fixed<0>); return;
        case 0x15: converts(Fixed<4>); return;
        case 0x16: converts(Fixed<12>); return;
        case 0x17: converts(Fixed<15>); return;
        case 0x18: case 0x19: case 0x1A: case 0x1B: accumulates(ByLane<kMul>(special)); return;
        case 0x1C: accumulates(Arithmetically<kMul, kQ>); return;
        case 0x1D: converts(Absolute); return;
        case 0x1E: accumulates(Arithmetically<kMul, kI>); return;
        case 0x1F: wait(0xE, 1); instruction.upper = Clip; return;
        case 0x20: accumulates(Arithmetically<kAdd, kQ>); return;
        case 0x21: accumulates(Arithmetically<kMadd, kQ>); return;
        case 0x22: accumulates(Arithmetically<kAdd, kI>); return;
        case 0x23: accumulates(Arithmetically<kMadd, kI>); return;
        case 0x24: accumulates(Arithmetically<kSub, kQ>); return;
        case 0x25: accumulates(Arithmetically<kMsub, kQ>); return;
        case 0x26: accumulates(Arithmetically<kSub, kI>); return;
        case 0x27: accumulates(Arithmetically<kMsub, kI>); return;
        case 0x28: accumulates(Arithmetically<kAdd, kVector>); return;
        case 0x29: accumulates(Arithmetically<kMadd, kVector>); return;
        case 0x2A: accumulates(Arithmetically<kMul, kVector>); return;
        case 0x2C: accumulates(Arithmetically<kSub, kVector>); return;
        case 0x2D: accumulates(Arithmetically<kMsub, kVector>); return;
        case 0x2E:
            accumulates(Outer<kMul>);
            instruction.upper_mask = 0xE;
            wait(0xE, 0xE);
            return;
        case 0x2F: case 0x30: wait(0, 0); instruction.upper = Nothing; return;  // NOP
        default: instruction.valid = false; instruction.upper = Nothing; return;
    }
}

// ---- the lower half ----

#define SLY2_LOWER []([[maybe_unused]] Machine & machine, [[maybe_unused]] const Instruction &instruction) -> Floats

int32_t BranchTo(const Machine &machine, const Instruction &instruction) {
    return static_cast<int32_t>((machine.pc + 8 + instruction.immediate * 8) & kProgramMask);
}

template <typename Condition>
Floats BranchOnSign(Machine &machine, const Instruction &instruction, Condition condition) {
    if (condition(static_cast<int16_t>(machine.branch_integer(instruction.is)))) machine.target = BranchTo(machine, instruction);
    return {};
}

float SumOfSquares(Floats value) {
    const Floats source = Clean(value);
    return Clean(Clean(Clean(source[0] * source[0]) + Clean(source[1] * source[1])) + Clean(source[2] * source[2]));
}

template <bool root>
Floats Divide(Machine &machine, const Instruction &instruction) {
    const float single = Clean(machine.registers[instruction.is][instruction.from]), divisor = Clean(machine.registers[instruction.it][instruction.to]);
    const float below = root ? std::sqrt(std::fabs(divisor)) : divisor;
    uint32_t flags = root && divisor < 0 ? 0x10 : 0;
    float value;
    if (below == 0) {  // the largest number, with the signs' product; 0/0 is invalid, anything else a division by zero
        flags |= single == 0 ? 0x10 : 0x20;
        value = Number(((Bits(single) ^ Bits(divisor)) & 0x80000000) | kMaximum);
    } else {
        value = single / below;
    }
    machine.start_divide(value, root ? 13 : 7, flags);
    return {};
}

// An elementary function of one component, whose result P takes.
template <typename Function>
Floats Elementary(Machine &machine, const Instruction &instruction, int cycles, Function function) {
    machine.start_function(function(Clean(machine.registers[instruction.is][instruction.from])), cycles);
    return {};
}

void TakeLowerFunctionApart(uint32_t word, Instruction &instruction);

void TakeLowerApart(uint32_t word, Instruction &instruction) {
    const uint32_t op = word >> 25, dest = (word >> 21) & 15, it = (word >> 16) & 31, is = (word >> 11) & 31;
    const int32_t offset = SignExtend(word & 0x7FF, 11), immediate15 = (word & 0x7FF) | ((word >> 10) & 0x7800),
                  immediate12 = (word & 0x7FF) | ((word >> 10) & 0x800), immediate24 = word & 0xFFFFFF;
    instruction.low = word;
    instruction.is = is & 15;
    instruction.it = it & 15;
    instruction.id = (word >> 6) & 15;
    instruction.mask = dest;
    instruction.from = (word >> 21) & 3;
    instruction.to = (word >> 23) & 3;
    instruction.immediate = offset;
    const auto wait_vector = [&](uint32_t reg, uint32_t mask) {
        instruction.wait_register[2] = reg;
        instruction.wait_mask[2] = mask;
    };
    const auto waits = [&](uint32_t first, uint32_t second = kNoWait) {
        instruction.wait_integer[0] = first;
        instruction.wait_integer[1] = second;
    };
    const uint32_t first = is & 15, second = it & 15;
    switch (op) {
        case 0x00:
            waits(first);
            instruction.lower_target = it == 0 ? kNowhere : it;
            instruction.lower = SLY2_LOWER { return machine.load(machine.integer(instruction.is) + instruction.immediate); };
            return;
        case 0x01:
            wait_vector(is, dest);
            waits(second);
            instruction.is = is;
            instruction.lower = SLY2_LOWER {
                machine.store(machine.integer(instruction.it) + instruction.immediate, instruction.mask, (Words)machine.registers[instruction.is]);
                return {};
            };
            return;
        case 0x04:
            waits(first);
            instruction.loaded_integer = it & 15;
            instruction.lower = SLY2_LOWER {
                machine.load_integer(instruction.it, instruction.mask, machine.integer(instruction.is) + instruction.immediate);
                return {};
            };
            return;
        case 0x05:
            waits(first, second);
            instruction.lower = SLY2_LOWER {
                machine.store(machine.integer(instruction.is) + instruction.immediate, instruction.mask, Words{} + machine.integer(instruction.it));
                return {};
            };
            return;
        case 0x08: case 0x09:
            waits(first);
            instruction.immediate = op == 0x08 ? immediate15 : -immediate15;
            instruction.lower = SLY2_LOWER { machine.write_integer(instruction.it, machine.integer(instruction.is) + instruction.immediate); return {}; };
            return;
        case 0x10:
            instruction.immediate = immediate24;
            instruction.lower = SLY2_LOWER { machine.write_integer(1, (machine.clip() & 0xFFFFFF) == static_cast<uint32_t>(instruction.immediate), true); return {}; };
            return;
        case 0x11:
            instruction.immediate = immediate24;
            instruction.lower = SLY2_LOWER { machine.push_clip(instruction.immediate); return {}; };
            return;
        case 0x12:
            instruction.immediate = immediate24;
            instruction.lower = SLY2_LOWER { machine.write_integer(1, (machine.clip() & instruction.immediate) != 0, true); return {}; };
            return;
        case 0x13:
            instruction.immediate = immediate24;
            instruction.lower = SLY2_LOWER { machine.write_integer(1, ((machine.clip() | instruction.immediate) & 0xFFFFFF) == 0xFFFFFF, true); return {}; };
            return;
        case 0x14:
            instruction.immediate = immediate12;
            instruction.lower = SLY2_LOWER {
                machine.settle_mac();
                machine.write_integer(instruction.it, (machine.vu.status & 0xFFF) == static_cast<uint32_t>(instruction.immediate), true);
                return {};
            };
            return;
        case 0x15:
            instruction.immediate = immediate12;
            instruction.lower = SLY2_LOWER {
                machine.settle_mac();
                machine.vu.status = (machine.vu.status & 0x3F) | (instruction.immediate & 0xFC0);
                return {};
            };
            return;
        case 0x16:
            instruction.immediate = immediate12;
            instruction.lower = SLY2_LOWER {
                machine.settle_mac();
                machine.write_integer(instruction.it, machine.vu.status & instruction.immediate, true);
                return {};
            };
            return;
        case 0x17:
            instruction.immediate = immediate12;
            instruction.lower = SLY2_LOWER {
                machine.settle_mac();
                machine.write_integer(instruction.it, (machine.vu.status | instruction.immediate) & 0xFFF, true);
                return {};
            };
            return;
        case 0x18:
            waits(first);
            instruction.lower = SLY2_LOWER {
                machine.settle_mac();
                machine.write_integer(instruction.it, (machine.vu.mac & 0xFFFF) == machine.integer(instruction.is), true);
                return {};
            };
            return;
        case 0x1A:
            waits(first);
            instruction.lower = SLY2_LOWER {
                machine.settle_mac();
                machine.write_integer(instruction.it, machine.vu.mac & machine.integer(instruction.is), true);
                return {};
            };
            return;
        case 0x1B:
            waits(first);
            instruction.lower = SLY2_LOWER {
                machine.settle_mac();
                machine.write_integer(instruction.it, machine.vu.mac | machine.integer(instruction.is), true);
                return {};
            };
            return;
        case 0x1C: instruction.lower = SLY2_LOWER { machine.write_integer(instruction.it, machine.clip() & 0xFFF, true); return {}; }; return;
        case 0x20: instruction.lower = SLY2_LOWER { machine.target = BranchTo(machine, instruction); return {}; }; return;
        case 0x21:
            instruction.lower = SLY2_LOWER {
                machine.write_integer(instruction.it, (machine.pc + 16) / 8);
                machine.target = BranchTo(machine, instruction);
                return {};
            };
            return;
        case 0x24:
            waits(first);
            instruction.lower = SLY2_LOWER { machine.target = static_cast<int32_t>((machine.integer(instruction.is) * 8) & kProgramMask); return {}; };
            return;
        case 0x25:
            waits(first);
            instruction.lower = SLY2_LOWER {
                const uint32_t to = machine.integer(instruction.is) * 8;
                machine.write_integer(instruction.it, (machine.pc + 16) / 8);
                machine.target = static_cast<int32_t>(to & kProgramMask);
                return {};
            };
            return;
        case 0x28:
            waits(first, second);
            instruction.lower = SLY2_LOWER {
                if (machine.branch_integer(instruction.it) == machine.branch_integer(instruction.is)) machine.target = BranchTo(machine, instruction);
                return {};
            };
            return;
        case 0x29:
            waits(first, second);
            instruction.lower = SLY2_LOWER {
                if (machine.branch_integer(instruction.it) != machine.branch_integer(instruction.is)) machine.target = BranchTo(machine, instruction);
                return {};
            };
            return;
        case 0x2C: waits(first); instruction.lower = SLY2_LOWER { return BranchOnSign(machine, instruction, [](int value) { return value < 0; }); }; return;
        case 0x2D: waits(first); instruction.lower = SLY2_LOWER { return BranchOnSign(machine, instruction, [](int value) { return value > 0; }); }; return;
        case 0x2E: waits(first); instruction.lower = SLY2_LOWER { return BranchOnSign(machine, instruction, [](int value) { return value <= 0; }); }; return;
        case 0x2F: waits(first); instruction.lower = SLY2_LOWER { return BranchOnSign(machine, instruction, [](int value) { return value >= 0; }); }; return;
        case 0x40: TakeLowerFunctionApart(word, instruction); return;
        default: instruction.valid = false; instruction.lower = Nothing; return;
    }
}

void TakeLowerFunctionApart(uint32_t word, Instruction &instruction) {
    const uint32_t dest = (word >> 21) & 15, it = (word >> 16) & 31, is = (word >> 11) & 31, function = word & 0x3F;
    const uint32_t integer_is = is & 15, integer_it = it & 15;
    const auto waits = [&](uint32_t first, uint32_t second = kNoWait) {
        instruction.wait_integer[0] = first;
        instruction.wait_integer[1] = second;
    };
    if (function < 0x3C) {
        waits(integer_is, function != 0x32 ? integer_it : static_cast<uint32_t>(kNoWait));
        switch (function) {
            case 0x30:
                instruction.lower = SLY2_LOWER { machine.write_integer(instruction.id, machine.integer(instruction.is) + machine.integer(instruction.it)); return {}; };
                return;
            case 0x31:
                instruction.lower = SLY2_LOWER { machine.write_integer(instruction.id, machine.integer(instruction.is) - machine.integer(instruction.it)); return {}; };
                return;
            case 0x32:
                instruction.immediate = SignExtend((word >> 6) & 31, 5);
                instruction.lower = SLY2_LOWER { machine.write_integer(instruction.it, machine.integer(instruction.is) + instruction.immediate); return {}; };
                return;
            case 0x34:
                instruction.lower = SLY2_LOWER { machine.write_integer(instruction.id, machine.integer(instruction.is) & machine.integer(instruction.it)); return {}; };
                return;
            case 0x35:
                instruction.lower = SLY2_LOWER { machine.write_integer(instruction.id, machine.integer(instruction.is) | machine.integer(instruction.it)); return {}; };
                return;
            default: instruction.valid = false; instruction.lower = Nothing; return;
        }
    }
    const uint32_t from_mask = 8u >> instruction.from, to_mask = 8u >> instruction.to;
    // `is` or `it` below names a vector register, unless said to be an integer one
    const auto vector_is = [&](uint32_t mask) {
        instruction.is = is;
        instruction.wait_register[2] = is;
        instruction.wait_mask[2] = mask;
    };
    const auto vector_it = [&](uint32_t mask) {
        instruction.it = it;
        instruction.wait_register[3] = it;
        instruction.wait_mask[3] = mask;
    };
    const auto writes = [&] { instruction.lower_target = it == 0 ? kNowhere : it; };
    const auto elementary = [&](uint32_t mask, Operation operation) {
        vector_is(mask);
        instruction.waits_for_p = true;
        instruction.lower = operation;
    };
    switch (((word >> 4) & 0x7C) | (word & 3)) {
        case 0x30: writes(); vector_is(dest); instruction.lower = SLY2_LOWER { return machine.registers[instruction.is]; }; return;
        case 0x31:  // MR32 reads the next component
            writes();
            vector_is(((dest << 3) | (dest >> 1)) & 15);
            instruction.lower = SLY2_LOWER {
                const Floats source = machine.registers[instruction.is];
                return __builtin_shufflevector(source, source, 1, 2, 3, 0);
            };
            return;
        case 0x34:
            writes();
            waits(integer_is);
            instruction.lower = SLY2_LOWER {
                const uint32_t address = machine.integer(instruction.is);
                machine.write_integer(instruction.is, address + 1);
                return machine.load(address);
            };
            return;
        case 0x35:
            vector_is(dest);
            waits(integer_it);
            instruction.lower = SLY2_LOWER {
                const uint32_t address = machine.integer(instruction.it);
                machine.store(address, instruction.mask, (Words)machine.registers[instruction.is]);
                machine.write_integer(instruction.it, address + 1);
                return {};
            };
            return;
        case 0x36:
            writes();
            waits(integer_is);
            instruction.lower = SLY2_LOWER {
                machine.write_integer(instruction.is, machine.integer(instruction.is) - 1);
                return machine.load(machine.integer(instruction.is));
            };
            return;
        case 0x37:
            vector_is(dest);
            waits(integer_it);
            instruction.lower = SLY2_LOWER {
                machine.write_integer(instruction.it, machine.integer(instruction.it) - 1);
                machine.store(machine.integer(instruction.it), instruction.mask, (Words)machine.registers[instruction.is]);
                return {};
            };
            return;
        case 0x38: vector_is(from_mask); vector_it(to_mask); instruction.waits_for_q = true; instruction.lower = Divide<false>; return;
        case 0x39:
            vector_it(to_mask);
            instruction.waits_for_q = true;
            instruction.lower = SLY2_LOWER {
                const float value = Clean(machine.registers[instruction.it][instruction.to]);
                machine.start_divide(std::sqrt(std::fabs(value)), 7, value < 0 ? 0x10 : 0);
                return {};
            };
            return;
        case 0x3A: vector_is(from_mask); vector_it(to_mask); instruction.waits_for_q = true; instruction.lower = Divide<true>; return;
        case 0x3B: instruction.waits_for_q = true; instruction.lower = Nothing; return;  // WAITQ
        case 0x3C:
            vector_is(from_mask);
            instruction.lower = SLY2_LOWER { machine.write_integer(instruction.it, Bits(machine.registers[instruction.is][instruction.from]) & 0xFFFF); return {}; };
            return;
        case 0x3D:
            writes();
            waits(integer_is);
            instruction.lower = SLY2_LOWER { return (Floats)(Integers{} + static_cast<int16_t>(machine.integer(instruction.is))); };
            return;
        case 0x3E:
            waits(integer_is);
            instruction.loaded_integer = it & 15;
            instruction.lower = SLY2_LOWER { machine.load_integer(instruction.it, instruction.mask, machine.integer(instruction.is)); return {}; };
            return;
        case 0x3F:
            waits(integer_is, integer_it);
            instruction.lower = SLY2_LOWER { machine.store(machine.integer(instruction.is), instruction.mask, Words{} + machine.integer(instruction.it)); return {}; };
            return;
        case 0x40: writes(); instruction.lower = SLY2_LOWER { machine.advance_random(); return Every(Number(machine.vu.r)); }; return;
        case 0x41: writes(); instruction.lower = SLY2_LOWER { return Every(Number(machine.vu.r)); }; return;
        case 0x42:
            vector_is(from_mask);
            instruction.lower = SLY2_LOWER { machine.vu.r = 0x3F800000 | (Bits(machine.registers[instruction.is][instruction.from]) & 0x7FFFFF); return {}; };
            return;
        case 0x43:
            vector_is(from_mask);
            instruction.lower = SLY2_LOWER {
                machine.vu.r = 0x3F800000 | ((machine.vu.r ^ Bits(machine.registers[instruction.is][instruction.from])) & 0x7FFFFF);
                return {};
            };
            return;
        case 0x64: writes(); instruction.lower = SLY2_LOWER { return Every(machine.p()); }; return;
        case 0x68: instruction.lower = SLY2_LOWER { machine.write_integer(instruction.it, machine.vu.top, true); return {}; }; return;
        case 0x69: instruction.lower = SLY2_LOWER { machine.write_integer(instruction.it, machine.vu.itop, true); return {}; }; return;
        case 0x6C:
            waits(integer_is);
            instruction.lower = SLY2_LOWER {
                if (machine.vu.kick != nullptr) machine.vu.kick(machine.vu.kick_context, machine.integer(instruction.is) & kDataMask);
                return {};
            };
            return;
        case 0x70: elementary(0xF, SLY2_LOWER { machine.start_function(SumOfSquares(machine.registers[instruction.is]), 11); return {}; }); return;
        case 0x71:
            elementary(0xF, SLY2_LOWER {
                const float square = SumOfSquares(machine.registers[instruction.is]);
                machine.start_function(square != 0 ? 1.0f / square : Number(kMaximum), 18);
                return {};
            });
            return;
        case 0x72: elementary(0xF, SLY2_LOWER { machine.start_function(std::sqrt(SumOfSquares(machine.registers[instruction.is])), 18); return {}; }); return;
        case 0x73:
            elementary(0xF, SLY2_LOWER {
                const float square = SumOfSquares(machine.registers[instruction.is]);
                machine.start_function(square != 0 ? 1.0f / std::sqrt(square) : Number(kMaximum), 24);
                return {};
            });
            return;
        case 0x74:
            elementary(0xF, SLY2_LOWER {
                const Floats source = Clean(machine.registers[instruction.is]);
                machine.start_function(source[0] != 0 ? std::atan2(source[1], source[0]) : 0, 54);
                return {};
            });
            return;
        case 0x75:
            elementary(0xF, SLY2_LOWER {
                const Floats source = Clean(machine.registers[instruction.is]);
                machine.start_function(source[0] != 0 ? std::atan2(source[2], source[0]) : 0, 54);
                return {};
            });
            return;
        case 0x76:
            elementary(0xF, SLY2_LOWER {
                const Floats source = Clean(machine.registers[instruction.is]);
                machine.start_function(source[0] + source[1] + source[2] + source[3], 12);
                return {};
            });
            return;
        case 0x78: elementary(from_mask, SLY2_LOWER { return Elementary(machine, instruction, 12, [](float value) { return std::sqrt(std::fabs(value)); }); }); return;
        case 0x79:
            elementary(from_mask, SLY2_LOWER {
                return Elementary(machine, instruction, 18, [](float value) { return value != 0 ? 1.0f / std::sqrt(std::fabs(value)) : Number(kMaximum); });
            });
            return;
        case 0x7A:
            elementary(from_mask, SLY2_LOWER { return Elementary(machine, instruction, 12, [](float value) { return value != 0 ? 1.0f / value : Number(kMaximum); }); });
            return;
        case 0x7B: instruction.waits_for_p = true; instruction.lower = Nothing; return;  // WAITP
        case 0x7C: elementary(from_mask, SLY2_LOWER { return Elementary(machine, instruction, 29, [](float value) { return std::sin(value); }); }); return;
        case 0x7D: elementary(from_mask, SLY2_LOWER { return Elementary(machine, instruction, 54, [](float value) { return std::atan(value); }); }); return;
        case 0x7E: elementary(from_mask, SLY2_LOWER { return Elementary(machine, instruction, 44, [](float value) { return std::exp(-value); }); }); return;
        default: instruction.valid = false; instruction.lower = Nothing; return;
    }
}

#undef SLY2_LOWER

Instruction TakeApart(uint64_t words) {
    const uint32_t low = static_cast<uint32_t>(words), high = static_cast<uint32_t>(words >> 32);
    Instruction instruction;
    instruction.sets_i = (high & kImmediateBit) != 0;
    instruction.ends = (high & kEndBit) != 0;
    TakeUpperApart(high, instruction);
    if (instruction.sets_i) {
        instruction.low = low;
        instruction.lower = Nothing;
    } else {
        TakeLowerApart(low, instruction);
    }
    return instruction;
}

}  // namespace

namespace {

// What an instruction leaves on its way: registers that can be read kLatency cycles after it.
struct Results {
    uint8_t upper = kNowhere, upper_mask = 0, lower = kNowhere, lower_mask = 0, integer = kNoWait;
    bool operator==(const Results &) const = default;
};

// The results on their way when an instruction is reached: those of one, two and three cycles before. Older ones can be read.
constexpr int kOnTheirWay = kLatency - 1;
struct Pipeline {
    Results results[kOnTheirWay];
    bool operator==(const Pipeline &) const = default;

    void pass(uint32_t cycles, const Results &newest) {
        for (; cycles != 0; --cycles) {
            std::copy_backward(results, results + kOnTheirWay - 1, results + kOnTheirWay);
            results[0] = Results();
        }
        results[0] = newest;
    }

    // the cycles an instruction waits for them
    uint32_t stall(const Instruction &instruction) const {
        for (int age = 0; age < kOnTheirWay; ++age) {
            const Results &before = results[age];
            for (int index = 0; index < 4; ++index) {
                const int reg = instruction.wait_register[index], mask = instruction.wait_mask[index];
                if ((reg == before.upper && (mask & before.upper_mask) != 0) || (reg == before.lower && (mask & before.lower_mask) != 0)) return kOnTheirWay - age;
            }
            if (before.integer != kNoWait && (instruction.wait_integer[0] == before.integer || instruction.wait_integer[1] == before.integer)) return kOnTheirWay - age;
        }
        return 0;
    }
};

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
    const Instruction &instruction = step.instruction;
    Results results;
    if (instruction.upper_target != kNowhere) {
        results.upper = instruction.upper_target;
        results.upper_mask = instruction.upper_mask;
    }
    if (instruction.lower_target != kNowhere) {
        results.lower = instruction.lower_target;
        results.lower_mask = instruction.mask;
    }
    results.integer = instruction.loaded_integer;
    Pipeline pipeline = step.before;
    pipeline.pass(std::min<uint32_t>(step.stall + wait, kOnTheirWay) + 1, results);
    return pipeline;
}

bool Machine::run() {
    Vu1Instructions &instructions = *vu.instructions;
    if (instructions.steps.size() > kMostSteps) instructions.steps.clear();
    const auto words_at = [this](uint32_t address) {
        uint64_t words;
        std::memcpy(&words, &vu.program[address / 4], 8);
        return words;
    };
    int32_t branch = -1;  // taken after the instruction that follows it
    bool ending = false;
    Step *step = instructions.find(words_at(pc), pc, Pipeline());
    while (cycle < kCycleLimit) {
        const Instruction &instruction = step->instruction;
        if (!instruction.valid) return false;
        cycle += step->stall;
        uint32_t wait = 0;
        if (instruction.waits_for_q && q_pending && q_cycle > cycle) wait = q_cycle - cycle;
        if (instruction.waits_for_p && p_pending && p_cycle > cycle) wait = std::max(wait, p_cycle - cycle);
        cycle += wait;

        target = -1;
        const Floats upper_result = instruction.upper(*this, instruction);
        const Floats lower_result = instruction.lower(*this, instruction);
        Floats &lower_target = registers[instruction.lower_target], &upper_target = registers[instruction.upper_target];
        lower_target = (Floats)Choose(step->lower_mask, (Words)lower_result, (Words)lower_target);
        upper_target = (Floats)Choose(step->upper_mask, (Words)upper_result, (Words)upper_target);  // both to one register: the upper half's stays
        if (instruction.sets_i) vu.i = Number(instruction.low);
        ++cycle;
        const bool jumps = branch >= 0;
        pc = jumps ? static_cast<uint32_t>(branch) : (pc + 8) & kProgramMask;
        branch = target;
        if (ending) {
            vu.pc = pc;
            cycle += 64;  // the pipelines empty before anything else starts
            settle_mac();
            clip();
            q();
            p();
            return true;
        }
        ending = instruction.ends;

        const uint64_t words = words_at(pc);
        wait = std::min<uint32_t>(wait, kLatency - 1);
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

}  // namespace

Vu1::Vu1() : instructions(std::make_unique<Vu1Instructions>()) {}
Vu1::~Vu1() = default;

bool Vu1::run(uint32_t start) {
    vf[0].f[0] = vf[0].f[1] = vf[0].f[2] = 0;
    vf[0].f[3] = 1;
    vi[0] = 0;
    Machine machine(*this);
    machine.pc = start & kProgramMask;
    const bool ended = machine.run();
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
