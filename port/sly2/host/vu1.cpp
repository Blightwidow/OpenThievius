// SPDX-License-Identifier: AGPL-3.0-or-later
// The VU1 interpreter: see vu1.h.

#include "vu1.h"

#include <cmath>
#include <cstring>

namespace sly2::host {
namespace {

using Vector = Vu1::Vector;

constexpr uint32_t kProgramMask = kVu1ProgramBytes - 8;
constexpr uint32_t kDataMask = kVu1Quadwords - 1;
constexpr uint64_t kCycleLimit = 4000000;  // more than a frame of the console's clock
constexpr int kLatency = 4;                // of the vector units, loads and flags
constexpr uint32_t kMaximum = 0x7F7FFFFF;  // the largest number: there are no infinities
constexpr uint32_t kEndBit = 1u << 30, kImmediateBit = 1u << 31;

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

int32_t SignExtend(uint32_t value, int bits) { return static_cast<int32_t>(value << (32 - bits)) >> (32 - bits); }

// MAX and MINI compare the numbers' bits as sign and magnitude
int32_t Order(uint32_t bits) { return (bits & 0x80000000) != 0 ? -static_cast<int32_t>(bits & 0x7FFFFFFF) : static_cast<int32_t>(bits); }

int32_t ToFixed(float value, int fraction_bits) {
    const double scaled = static_cast<double>(Clean(value)) * (1 << fraction_bits);
    if (scaled >= 2147483647.0) return 0x7FFFFFFF;
    if (scaled <= -2147483648.0) return INT32_MIN;
    return static_cast<int32_t>(scaled);
}

struct Flags {
    uint64_t cycle = 0;  // when they show
    uint32_t value = 0;
    bool pending = false;
};

// The flags' four stages: each cycle has at most one result.
struct FlagPipeline {
    Flags stage[8];
    uint32_t next = 0;

    void push(uint64_t cycle, uint32_t value) { stage[next++ % 8] = {cycle, value, true}; }

    template <typename Apply>
    void settle(uint64_t cycle, Apply apply) {
        for (uint32_t index = 0; index < 8; ++index) {  // oldest first
            Flags &flags = stage[(next + index) % 8];
            if (flags.pending && flags.cycle <= cycle) {
                flags.pending = false;
                apply(flags.value);
            }
        }
    }
};

struct VectorWrite {
    int reg = -1;  // -1: none, 32: ACC
    uint32_t mask = 0;
    Vector value;
};

struct Machine {
    Vu1 &vu;
    uint64_t cycle = 0;
    uint64_t vector_ready[33][4] = {};  // 32: ACC never makes an instruction wait
    uint64_t integer_ready[16] = {};
    FlagPipeline mac_flags, clip_flags;
    uint64_t q_cycle = 0, p_cycle = 0;
    float q_next = 0, p_next = 0;
    bool q_pending = false, p_pending = false;
    uint32_t clip_newest;               // CLIP shifts the newest flags, shown or not
    int old_register = -1;              // the integer register the last instruction changed, for a branch right after it
    uint16_t old_value = 0;
    uint64_t old_cycle = 0;
    bool valid = true;

    explicit Machine(Vu1 &unit) : vu(unit), clip_newest(unit.clip) {}

    void settle() {
        mac_flags.settle(cycle, [this](uint32_t mac) {
            vu.mac = mac;
            uint32_t now = 0;
            if ((mac & 0x000F) != 0) now |= 1;
            if ((mac & 0x00F0) != 0) now |= 2;
            if ((mac & 0x0F00) != 0) now |= 4;
            if ((mac & 0xF000) != 0) now |= 8;
            vu.status = (vu.status & 0xFF0) | now | (now << 6);
        });
        clip_flags.settle(cycle, [this](uint32_t clip) { vu.clip = clip; });
        if (q_pending && q_cycle <= cycle) {
            q_pending = false;
            vu.q = q_next;
        }
        if (p_pending && p_cycle <= cycle) {
            p_pending = false;
            vu.p = p_next;
        }
    }

    void wait_until(uint64_t when) {
        if (when > cycle) cycle = when;
    }

    void need_vector(uint32_t reg, uint32_t mask) {  // mask: bit 3 is x, bit 0 is w, as in the instruction
        if (reg == 0) return;
        for (int component = 0; component < 4; ++component) {
            if ((mask & (8u >> component)) != 0) wait_until(vector_ready[reg][component]);
        }
    }

    void need_integer(uint32_t reg) { wait_until(integer_ready[reg & 15]); }

    void write_integer(uint32_t reg, uint32_t value, bool shows_to_branch = false) {
        reg &= 15;
        if (reg == 0) return;
        if (!shows_to_branch) {
            old_register = static_cast<int>(reg);
            old_value = vu.vi[reg];
            old_cycle = cycle;
        }
        vu.vi[reg] = static_cast<uint16_t>(value);
    }

    uint16_t branch_integer(uint32_t reg) {
        reg &= 15;
        return static_cast<int>(reg) == old_register && cycle == old_cycle + 1 ? old_value : vu.vi[reg];
    }

    void commit(const VectorWrite &write) {
        if (write.reg < 0 || write.reg == 0) return;
        Vector &target = write.reg == 32 ? vu.acc : vu.vf[write.reg];
        for (int component = 0; component < 4; ++component) {
            if ((write.mask & (8u >> component)) == 0) continue;
            target.u[component] = write.value.u[component];
            if (write.reg != 32) vector_ready[write.reg][component] = cycle + kLatency;
        }
    }

    // ---- the upper half ----

    void upper_waits(uint32_t word) {
        const uint32_t op = word & 0x3F, dest = (word >> 21) & 15, ft = (word >> 16) & 31, fs = (word >> 11) & 31;
        if (op < 0x3C) {
            if (op == 0x2E) {  // OPMSUB: crossed components
                need_vector(fs, 0xE);
                need_vector(ft, 0xE);
                return;
            }
            need_vector(fs, dest);
            if (op < 0x1C) need_vector(ft, 8u >> (op & 3));
            else if (op >= 0x28) need_vector(ft, dest);
            return;
        }
        const uint32_t special = ((word >> 4) & 0x7C) | (word & 3);
        if (special == 0x2F || special == 0x30) return;  // NOP
        if (special == 0x1F) {                           // CLIP
            need_vector(fs, 0xE);
            need_vector(ft, 1);
            return;
        }
        if (special == 0x2E) {
            need_vector(fs, 0xE);
            need_vector(ft, 0xE);
            return;
        }
        need_vector(fs, dest);
        if (special < 0x10 || (special >= 0x18 && special < 0x1C)) need_vector(ft, 8u >> (special & 3));
        else if (special >= 0x28) need_vector(ft, dest);
    }

    enum Operation { kAdd, kSub, kMul, kMadd, kMsub };

    // One arithmetic operation of the four components, with its flags.
    VectorWrite arithmetic(Operation operation, int target, uint32_t dest, const Vector &a, const Vector &b) {
        VectorWrite write;
        write.reg = target;
        write.mask = dest;
        uint32_t mac = 0;
        for (int component = 0; component < 4; ++component) {
            const uint32_t bit = 8u >> component;
            if ((dest & bit) == 0) continue;
            const float left = Clean(a.f[component]), right = Clean(b.f[component]);
            float result = 0;
            switch (operation) {
                case kAdd: result = left + right; break;
                case kSub: result = left - right; break;
                case kMul: result = left * right; break;
                case kMadd: result = Clean(vu.acc.f[component]) + Clean(left * right); break;
                case kMsub: result = Clean(vu.acc.f[component]) - Clean(left * right); break;
            }
            const uint32_t raw = Bits(result), exponent = raw & 0x7F800000;
            if (exponent == 0x7F800000) mac |= bit << 12;                          // overflow
            else if (exponent == 0 && (raw & 0x7FFFFF) != 0) mac |= bit << 8;      // underflow
            result = Clean(result);
            if ((Bits(result) & 0x7FFFFFFF) == 0) mac |= bit;
            if ((Bits(result) & 0x80000000) != 0) mac |= bit << 4;
            write.value.f[component] = result;
        }
        mac_flags.push(cycle + kLatency, mac);
        return write;
    }

    static Vector all(float value) {
        Vector vector;
        for (float &component : vector.f) component = value;
        return vector;
    }

    VectorWrite extreme(bool maximum, uint32_t fd, uint32_t dest, const Vector &a, const Vector &b) {
        VectorWrite write;
        write.reg = static_cast<int>(fd);
        write.mask = dest;
        for (int component = 0; component < 4; ++component) {
            const bool first = maximum ? Order(a.u[component]) >= Order(b.u[component]) : Order(a.u[component]) <= Order(b.u[component]);
            write.value.u[component] = first ? a.u[component] : b.u[component];
        }
        return write;
    }

    VectorWrite outer(bool subtract, int target, const Vector &a, const Vector &b) {
        Vector left, right;
        left.f[0] = a.f[1]; left.f[1] = a.f[2]; left.f[2] = a.f[0]; left.f[3] = 0;
        right.f[0] = b.f[2]; right.f[1] = b.f[0]; right.f[2] = b.f[1]; right.f[3] = 0;
        return arithmetic(subtract ? kMsub : kMul, target, 0xE, left, right);
    }

    VectorWrite upper(uint32_t word) {
        const uint32_t op = word & 0x3F, dest = (word >> 21) & 15, ft = (word >> 16) & 31, fs = (word >> 11) & 31, fd = (word >> 6) & 31;
        const Vector &a = vu.vf[fs];
        const Vector &b = vu.vf[ft];
        const int target = static_cast<int>(fd);
        if (op < 0x3C) {
            if (op < 0x1C) {
                const Vector broadcast = all(b.f[op & 3]);
                switch (op >> 2) {
                    case 0: return arithmetic(kAdd, target, dest, a, broadcast);
                    case 1: return arithmetic(kSub, target, dest, a, broadcast);
                    case 2: return arithmetic(kMadd, target, dest, a, broadcast);
                    case 3: return arithmetic(kMsub, target, dest, a, broadcast);
                    case 4: return extreme(true, fd, dest, a, broadcast);
                    case 5: return extreme(false, fd, dest, a, broadcast);
                    default: return arithmetic(kMul, target, dest, a, broadcast);
                }
            }
            switch (op) {
                case 0x1C: return arithmetic(kMul, target, dest, a, all(vu.q));
                case 0x1D: return extreme(true, fd, dest, a, all(vu.i));
                case 0x1E: return arithmetic(kMul, target, dest, a, all(vu.i));
                case 0x1F: return extreme(false, fd, dest, a, all(vu.i));
                case 0x20: return arithmetic(kAdd, target, dest, a, all(vu.q));
                case 0x21: return arithmetic(kMadd, target, dest, a, all(vu.q));
                case 0x22: return arithmetic(kAdd, target, dest, a, all(vu.i));
                case 0x23: return arithmetic(kMadd, target, dest, a, all(vu.i));
                case 0x24: return arithmetic(kSub, target, dest, a, all(vu.q));
                case 0x25: return arithmetic(kMsub, target, dest, a, all(vu.q));
                case 0x26: return arithmetic(kSub, target, dest, a, all(vu.i));
                case 0x27: return arithmetic(kMsub, target, dest, a, all(vu.i));
                case 0x28: return arithmetic(kAdd, target, dest, a, b);
                case 0x29: return arithmetic(kMadd, target, dest, a, b);
                case 0x2A: return arithmetic(kMul, target, dest, a, b);
                case 0x2B: return extreme(true, fd, dest, a, b);
                case 0x2C: return arithmetic(kSub, target, dest, a, b);
                case 0x2D: return arithmetic(kMsub, target, dest, a, b);
                case 0x2E: return outer(true, target, a, b);
                case 0x2F: return extreme(false, fd, dest, a, b);
                default: valid = false; return {};
            }
        }
        const uint32_t special = ((word >> 4) & 0x7C) | (word & 3);
        const Vector broadcast = all(b.f[special & 3]);
        VectorWrite write;
        write.reg = static_cast<int>(ft);
        write.mask = dest;
        switch (special) {
            case 0x00: case 0x01: case 0x02: case 0x03: return arithmetic(kAdd, 32, dest, a, broadcast);
            case 0x04: case 0x05: case 0x06: case 0x07: return arithmetic(kSub, 32, dest, a, broadcast);
            case 0x08: case 0x09: case 0x0A: case 0x0B: return arithmetic(kMadd, 32, dest, a, broadcast);
            case 0x0C: case 0x0D: case 0x0E: case 0x0F: return arithmetic(kMsub, 32, dest, a, broadcast);
            case 0x10: case 0x11: case 0x12: case 0x13: {
                static const float kScale[4] = {1.0f, 1.0f / 16, 1.0f / 4096, 1.0f / 32768};
                for (int component = 0; component < 4; ++component)
                    write.value.f[component] = static_cast<float>(a.i[component]) * kScale[special & 3];
                return write;
            }
            case 0x14: case 0x15: case 0x16: case 0x17: {
                static const int kFraction[4] = {0, 4, 12, 15};
                for (int component = 0; component < 4; ++component) write.value.i[component] = ToFixed(a.f[component], kFraction[special & 3]);
                return write;
            }
            case 0x18: case 0x19: case 0x1A: case 0x1B: return arithmetic(kMul, 32, dest, a, broadcast);
            case 0x1C: return arithmetic(kMul, 32, dest, a, all(vu.q));
            case 0x1D:
                for (int component = 0; component < 4; ++component) write.value.u[component] = a.u[component] & 0x7FFFFFFF;
                return write;
            case 0x1E: return arithmetic(kMul, 32, dest, a, all(vu.i));
            case 0x1F: {
                const float limit = std::fabs(Clean(b.f[3]));
                uint32_t flags = 0;
                for (int component = 0; component < 3; ++component) {
                    if (Clean(a.f[component]) > limit) flags |= 1u << (component * 2);
                    if (Clean(a.f[component]) < -limit) flags |= 2u << (component * 2);
                }
                clip_newest = ((clip_newest << 6) | flags) & 0xFFFFFF;
                clip_flags.push(cycle + kLatency, clip_newest);
                return {};
            }
            case 0x20: return arithmetic(kAdd, 32, dest, a, all(vu.q));
            case 0x21: return arithmetic(kMadd, 32, dest, a, all(vu.q));
            case 0x22: return arithmetic(kAdd, 32, dest, a, all(vu.i));
            case 0x23: return arithmetic(kMadd, 32, dest, a, all(vu.i));
            case 0x24: return arithmetic(kSub, 32, dest, a, all(vu.q));
            case 0x25: return arithmetic(kMsub, 32, dest, a, all(vu.q));
            case 0x26: return arithmetic(kSub, 32, dest, a, all(vu.i));
            case 0x27: return arithmetic(kMsub, 32, dest, a, all(vu.i));
            case 0x28: return arithmetic(kAdd, 32, dest, a, b);
            case 0x29: return arithmetic(kMadd, 32, dest, a, b);
            case 0x2A: return arithmetic(kMul, 32, dest, a, b);
            case 0x2C: return arithmetic(kSub, 32, dest, a, b);
            case 0x2D: return arithmetic(kMsub, 32, dest, a, b);
            case 0x2E: return outer(false, 32, a, b);
            case 0x2F: case 0x30: return {};  // NOP
            default: valid = false; return {};
        }
    }

    // ---- the lower half ----

    void start_divide(float value, int cycles, uint32_t flags) {
        q_next = Clean(value);
        q_cycle = cycle + cycles;
        q_pending = true;
        vu.status = (vu.status & ~0x30u) | flags | (flags << 6);
    }

    void start_function(float value, int cycles) {
        p_next = Clean(value);
        p_cycle = cycle + cycles;
        p_pending = true;
    }

    void lower_waits(uint32_t word) {
        const uint32_t op = word >> 25, dest = (word >> 21) & 15, ft = (word >> 16) & 31, fs = (word >> 11) & 31;
        if (op != 0x40) {
            switch (op) {
                case 0x00: need_integer(fs); break;
                case 0x01: need_vector(fs, dest); need_integer(ft); break;
                case 0x04: case 0x08: case 0x09: case 0x18: case 0x1A: case 0x1B: case 0x24: case 0x25:
                case 0x2C: case 0x2D: case 0x2E: case 0x2F: need_integer(fs); break;
                case 0x05: case 0x28: case 0x29: need_integer(fs); need_integer(ft); break;
                default: break;
            }
            return;
        }
        const uint32_t function = word & 0x3F;
        if (function < 0x3C) {
            need_integer(fs);
            if (function != 0x32) need_integer(ft);
            return;
        }
        const uint32_t fs_component = 8u >> ((word >> 21) & 3), ft_component = 8u >> ((word >> 23) & 3);
        const uint32_t special = ((word >> 4) & 0x7C) | (word & 3);
        switch (special) {
            case 0x30: need_vector(fs, dest); break;
            case 0x31: need_vector(fs, ((dest << 3) | (dest >> 1)) & 15); break;  // MR32 reads the next component
            case 0x34: case 0x36: case 0x3D: case 0x3E: case 0x6C: need_integer(fs); break;
            case 0x35: case 0x37: need_vector(fs, dest); need_integer(ft); break;
            case 0x38: case 0x3A: need_vector(fs, fs_component); need_vector(ft, ft_component); if (q_pending) wait_until(q_cycle); break;
            case 0x39: need_vector(ft, ft_component); if (q_pending) wait_until(q_cycle); break;
            case 0x3B: if (q_pending) wait_until(q_cycle); break;
            case 0x3C: need_vector(fs, fs_component); break;
            case 0x3F: need_integer(fs); need_integer(ft); break;
            case 0x42: case 0x43: need_vector(fs, fs_component); break;
            case 0x70: case 0x71: case 0x72: case 0x73: case 0x74: case 0x75: case 0x76: need_vector(fs, 0xF); if (p_pending) wait_until(p_cycle); break;
            case 0x78: case 0x79: case 0x7A: case 0x7C: case 0x7D: case 0x7E: need_vector(fs, fs_component); if (p_pending) wait_until(p_cycle); break;
            case 0x7B: if (p_pending) wait_until(p_cycle); break;
            default: break;
        }
    }

    void store(uint32_t address, uint32_t dest, const uint32_t *value) {
        uint32_t *quadword = vu.data[address & kDataMask];
        for (int component = 0; component < 4; ++component) {
            if ((dest & (8u >> component)) != 0) quadword[component] = value[component];
        }
    }

    void store_integer(uint32_t address, uint32_t dest, uint32_t value) {
        const uint32_t words[4] = {value, value, value, value};
        store(address, dest, words);
    }

    uint32_t load_integer(uint32_t address, uint32_t dest) {
        for (int component = 0; component < 4; ++component) {
            if ((dest & (8u >> component)) != 0) return vu.data[address & kDataMask][component];
        }
        return 0;
    }

    VectorWrite load(uint32_t reg, uint32_t dest, uint32_t address) {
        VectorWrite write;
        write.reg = static_cast<int>(reg);
        write.mask = dest;
        std::memcpy(write.value.u, vu.data[address & kDataMask], 16);
        return write;
    }

    void advance_random() {
        const uint32_t x = (vu.r >> 4) & 1, y = (vu.r >> 22) & 1;
        vu.r = 0x3F800000 | (((vu.r << 1) ^ x ^ y) & 0x7FFFFF);
    }

    // The lower half of the instruction at `pc`; a taken branch sets *target.
    VectorWrite lower(uint32_t word, uint32_t pc, int32_t *target) {
        const uint32_t op = word >> 25, dest = (word >> 21) & 15, it = (word >> 16) & 31, is = (word >> 11) & 31;
        const int32_t offset = SignExtend(word & 0x7FF, 11);
        const uint32_t immediate15 = (word & 0x7FF) | ((word >> 10) & 0x7800), immediate12 = (word & 0x7FF) | ((word >> 10) & 0x800);
        const uint32_t immediate24 = word & 0xFFFFFF;
        const int32_t destination = static_cast<int32_t>((pc + 8 + offset * 8) & kProgramMask);
        const auto branch_if = [&](bool condition) {
            if (condition) *target = destination;
        };
        const auto signed_register = [&](uint32_t reg) { return static_cast<int16_t>(branch_integer(reg)); };
        switch (op) {
            case 0x00: return load(it, dest, vu.vi[is & 15] + offset);
            case 0x01: store(vu.vi[it & 15] + offset, dest, vu.vf[is].u); return {};
            case 0x04:
                write_integer(it, load_integer(vu.vi[is & 15] + offset, dest), true);
                integer_ready[it & 15] = cycle + kLatency;
                return {};
            case 0x05: store_integer(vu.vi[is & 15] + offset, dest, vu.vi[it & 15]); return {};
            case 0x08: write_integer(it, vu.vi[is & 15] + immediate15); return {};
            case 0x09: write_integer(it, vu.vi[is & 15] - immediate15); return {};
            case 0x10: write_integer(1, (vu.clip & 0xFFFFFF) == immediate24, true); return {};
            case 0x11: clip_newest = immediate24; clip_flags.push(cycle + kLatency, immediate24); return {};
            case 0x12: write_integer(1, (vu.clip & immediate24) != 0, true); return {};
            case 0x13: write_integer(1, ((vu.clip | immediate24) & 0xFFFFFF) == 0xFFFFFF, true); return {};
            case 0x14: write_integer(it, (vu.status & 0xFFF) == immediate12, true); return {};
            case 0x15: vu.status = (vu.status & 0x3F) | (immediate12 & 0xFC0); return {};
            case 0x16: write_integer(it, vu.status & immediate12, true); return {};
            case 0x17: write_integer(it, (vu.status | immediate12) & 0xFFF, true); return {};
            case 0x18: write_integer(it, (vu.mac & 0xFFFF) == vu.vi[is & 15], true); return {};
            case 0x1A: write_integer(it, vu.mac & vu.vi[is & 15], true); return {};
            case 0x1B: write_integer(it, vu.mac | vu.vi[is & 15], true); return {};
            case 0x1C: write_integer(it, vu.clip & 0xFFF, true); return {};
            case 0x20: *target = destination; return {};
            case 0x21: write_integer(it, (pc + 16) / 8); *target = destination; return {};
            case 0x24: *target = static_cast<int32_t>((vu.vi[is & 15] * 8u) & kProgramMask); return {};
            case 0x25: {
                const int32_t to = static_cast<int32_t>((vu.vi[is & 15] * 8u) & kProgramMask);
                write_integer(it, (pc + 16) / 8);
                *target = to;
                return {};
            }
            case 0x28: branch_if(branch_integer(it) == branch_integer(is)); return {};
            case 0x29: branch_if(branch_integer(it) != branch_integer(is)); return {};
            case 0x2C: branch_if(signed_register(is) < 0); return {};
            case 0x2D: branch_if(signed_register(is) > 0); return {};
            case 0x2E: branch_if(signed_register(is) <= 0); return {};
            case 0x2F: branch_if(signed_register(is) >= 0); return {};
            case 0x40: return lower_function(word);
            default: valid = false; return {};
        }
    }

    VectorWrite lower_function(uint32_t word) {
        const uint32_t dest = (word >> 21) & 15, it = (word >> 16) & 31, is = (word >> 11) & 31, id = (word >> 6) & 31;
        const uint32_t function = word & 0x3F;
        switch (function) {
            case 0x30: write_integer(id, vu.vi[is & 15] + vu.vi[it & 15]); return {};
            case 0x31: write_integer(id, vu.vi[is & 15] - vu.vi[it & 15]); return {};
            case 0x32: write_integer(it, vu.vi[is & 15] + SignExtend(id, 5)); return {};
            case 0x34: write_integer(id, vu.vi[is & 15] & vu.vi[it & 15]); return {};
            case 0x35: write_integer(id, vu.vi[is & 15] | vu.vi[it & 15]); return {};
            case 0x3C: case 0x3D: case 0x3E: case 0x3F: break;
            default: valid = false; return {};
        }
        const Vector &source = vu.vf[is];
        const float x = Clean(source.f[0]), y = Clean(source.f[1]), z = Clean(source.f[2]);
        const uint32_t from = (word >> 21) & 3, to = (word >> 23) & 3;
        const float single = Clean(source.f[from]), divisor = Clean(vu.vf[it].f[to]);
        const float square = Clean(Clean(Clean(x * x) + Clean(y * y)) + Clean(z * z));
        VectorWrite write;
        write.reg = static_cast<int>(it);
        write.mask = dest;
        switch (((word >> 4) & 0x7C) | (word & 3)) {
            case 0x30: write.value = source; return write;
            case 0x31:
                for (int component = 0; component < 4; ++component) write.value.u[component] = source.u[(component + 1) & 3];
                return write;
            case 0x34: write = load(it, dest, vu.vi[is & 15]); write_integer(is, vu.vi[is & 15] + 1); return write;
            case 0x35: store(vu.vi[it & 15], dest, source.u); write_integer(it, vu.vi[it & 15] + 1); return {};
            case 0x36: write_integer(is, vu.vi[is & 15] - 1); return load(it, dest, vu.vi[is & 15]);
            case 0x37: write_integer(it, vu.vi[it & 15] - 1); store(vu.vi[it & 15], dest, source.u); return {};
            case 0x38: case 0x3A: {
                const bool root = (word & 3) == 2;
                const float below = root ? std::sqrt(std::fabs(divisor)) : divisor;
                uint32_t flags = root && divisor < 0 ? 0x10 : 0;
                float value;
                if (below == 0) {  // the largest number, with the signs' product; 0/0 is invalid, anything else a division by zero
                    flags |= single == 0 ? 0x10 : 0x20;
                    value = Number(((Bits(single) ^ Bits(divisor)) & 0x80000000) | kMaximum);
                } else {
                    value = single / below;
                }
                start_divide(value, root ? 13 : 7, flags);
                return {};
            }
            case 0x39: start_divide(std::sqrt(std::fabs(divisor)), 7, divisor < 0 ? 0x10 : 0); return {};
            case 0x3B: return {};  // WAITQ: lower_waits did
            case 0x3C: write_integer(it, source.u[from] & 0xFFFF); return {};
            case 0x3D:
                for (int32_t &component : write.value.i) component = static_cast<int16_t>(vu.vi[is & 15]);
                return write;
            case 0x3E:
                write_integer(it, load_integer(vu.vi[is & 15], dest), true);
                integer_ready[it & 15] = cycle + kLatency;
                return {};
            case 0x3F: store_integer(vu.vi[is & 15], dest, vu.vi[it & 15]); return {};
            case 0x40: advance_random(); write.value = all(Number(vu.r)); return write;
            case 0x41: write.value = all(Number(vu.r)); return write;
            case 0x42: vu.r = 0x3F800000 | (source.u[from] & 0x7FFFFF); return {};
            case 0x43: vu.r = 0x3F800000 | ((vu.r ^ source.u[from]) & 0x7FFFFF); return {};
            case 0x64: write.value = all(vu.p); return write;
            case 0x68: write_integer(it, vu.top, true); return {};
            case 0x69: write_integer(it, vu.itop, true); return {};
            case 0x6C:
                if (vu.kick != nullptr) vu.kick(vu.kick_context, vu.vi[is & 15] & kDataMask);
                return {};
            case 0x70: start_function(square, 11); return {};
            case 0x71: start_function(square != 0 ? 1.0f / square : Number(kMaximum), 18); return {};
            case 0x72: start_function(std::sqrt(square), 18); return {};
            case 0x73: start_function(square != 0 ? 1.0f / std::sqrt(square) : Number(kMaximum), 24); return {};
            case 0x74: start_function(x != 0 ? std::atan2(y, x) : 0, 54); return {};
            case 0x75: start_function(x != 0 ? std::atan2(z, x) : 0, 54); return {};
            case 0x76: start_function(x + y + z + Clean(source.f[3]), 12); return {};
            case 0x78: start_function(std::sqrt(std::fabs(single)), 12); return {};
            case 0x79: start_function(single != 0 ? 1.0f / std::sqrt(std::fabs(single)) : Number(kMaximum), 18); return {};
            case 0x7A: start_function(single != 0 ? 1.0f / single : Number(kMaximum), 12); return {};
            case 0x7B: return {};  // WAITP
            case 0x7C: start_function(std::sin(single), 29); return {};
            case 0x7D: start_function(std::atan(single), 54); return {};
            case 0x7E: start_function(std::exp(-single), 44); return {};
            default: valid = false; return {};
        }
    }

    bool run(uint32_t start) {
        uint32_t pc = start & kProgramMask;
        int32_t branch = -1;  // taken after the instruction that follows it
        bool ending = false;
        while (cycle < kCycleLimit) {
            const uint32_t low = vu.program[pc / 4], high = vu.program[pc / 4 + 1];
            const bool immediate = (high & kImmediateBit) != 0;
            upper_waits(high);
            if (!immediate) lower_waits(low);
            settle();
            int32_t target = -1;
            const VectorWrite upper_write = upper(high);
            VectorWrite lower_write;
            if (!immediate) lower_write = lower(low, pc, &target);
            if (!valid) return false;
            commit(lower_write);
            commit(upper_write);  // both to one register: the upper half's stays
            if (immediate) vu.i = Number(low);
            ++cycle;
            const uint32_t following = branch >= 0 ? static_cast<uint32_t>(branch) : (pc + 8) & kProgramMask;
            branch = target;
            pc = following;
            if (ending) {
                vu.pc = pc;
                cycle += 64;  // the pipelines empty before anything else starts
                settle();
                return true;
            }
            ending = (high & kEndBit) != 0;
        }
        return false;
    }
};

}  // namespace

bool Vu1::run(uint32_t start) {
    vf[0].f[0] = vf[0].f[1] = vf[0].f[2] = 0;
    vf[0].f[3] = 1;
    vi[0] = 0;
    Machine machine(*this);
    return machine.run(start);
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
