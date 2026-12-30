// SPDX-License-Identifier: AGPL-3.0-or-later
// VIF1: see vif1.h.

#include "vif1.h"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace sly2::host {
namespace {

constexpr uint32_t kDataMask = kVu1Quadwords - 1;

enum Command : uint32_t {
    kStcycl = 0x01, kOffset = 0x02, kBase = 0x03, kItop = 0x04, kStmod = 0x05, kMscal = 0x14, kMscalf = 0x15, kMscnt = 0x17,
    kStmask = 0x20, kStrow = 0x30, kStcol = 0x31, kMpg = 0x4A, kDirect = 0x50, kDirectHl = 0x51, kUnpack = 0x60,
};

constexpr uint32_t kInterruptBit = 0x80000000;
uint32_t CommandOf(uint32_t code) { return (code >> 24) & 0x7F; }

uint32_t CountOf(uint32_t code) {  // NUM, where 0 is 256
    const uint32_t count = (code >> 16) & 0xFF;
    return count == 0 ? 256 : count;
}

uint32_t ComponentsOf(uint32_t command) { return ((command >> 2) & 3) + 1; }

uint32_t BitsOf(uint32_t command) {  // of one component; V4-5 packs four in 16 bits
    static const uint32_t kBits[4] = {32, 16, 8, 4};
    return kBits[command & 3];
}

}  // namespace

// SLY2_TRACE_VIF: 1 traces from the start; a larger number N starts N seconds into the run, since a traced program runs many times slower.
bool trace_vif() {
    static const int seconds = std::getenv("SLY2_TRACE_VIF") != nullptr ? std::atoi(std::getenv("SLY2_TRACE_VIF")) : 0;
    if (seconds <= 1) return seconds == 1;
    static const auto start = std::chrono::steady_clock::now();
    static bool started = false;  // only the device's thread asks
    if (!started) started = std::chrono::steady_clock::now() - start >= std::chrono::seconds(seconds);
    return started;
}

Vif1::Vif1(GifSink sink, void *context) : sink_(sink), context_(context) {
    vu_.kick = kick;
    vu_.kick_context = this;
}

void Vif1::reset(GifSink sink, void *context) {
    sink_ = sink;
    context_ = context;
    code_ = 0;
    wanted_ = 0;
    direct_ = false;
    data_.clear();
    cycle_length_ = write_length_ = 1;
    mode_ = mask_ = 0;
    base_ = offset_ = tops_ = itops_ = 0;
    second_buffer_ = false;
}

void Vif1::feed(const uint32_t *words, size_t count) {
    while (count != 0) {
        if (wanted_ == 0) {
            code(*words++);
            --count;
            interrupt_when_done();
            continue;
        }
        if (direct_ && data_.empty()) {  // whole quadwords go straight on
            const size_t quadwords = std::min(wanted_, count) / 4;
            if (quadwords != 0) {
                if (sink_ != nullptr) sink_(context_, words, static_cast<uint32_t>(quadwords));
                words += quadwords * 4;
                count -= quadwords * 4;
                wanted_ -= quadwords * 4;
                interrupt_when_done();
                continue;
            }
        }
        if (!direct_ && data_.empty() && count >= wanted_) {  // all of it is here
            const size_t size = wanted_;
            wanted_ = 0;
            finish(words, size);
            words += size;
            count -= size;
            interrupt_when_done();
            continue;
        }
        const size_t take = std::min(direct_ ? 4 - data_.size() : wanted_, count);
        data_.insert(data_.end(), words, words + take);
        words += take;
        count -= take;
        wanted_ -= take;
        if (direct_) {
            if (data_.size() == 4) {
                if (sink_ != nullptr) sink_(context_, data_.data(), 1);
                data_.clear();
            }
        } else if (wanted_ == 0) {
            finish(data_.data(), data_.size());
            data_.clear();
        }
        interrupt_when_done();
    }
}

// A code with its top bit set stops the VIF and raises its interrupt once the code is done; the handler ends the stall, so the stream goes on after it.
void Vif1::interrupt_when_done() {
    if (wanted_ != 0 || (code_ & kInterruptBit) == 0) return;
    code_ &= ~kInterruptBit;
    if (interrupt_ != nullptr) interrupt_();
}

void Vif1::code(uint32_t code) {
    const uint32_t command = CommandOf(code), immediate = code & 0xFFFF;
    code_ = code;
    if (trace_vif() && code != 0) std::fprintf(stderr, "vif code %08x\n", code);
    direct_ = false;
    switch (command) {
        case kStcycl:
            cycle_length_ = immediate & 0xFF;
            write_length_ = immediate >> 8;
            return;
        case kOffset:
            offset_ = immediate & 0x3FF;
            second_buffer_ = false;
            tops_ = base_;
            return;
        case kBase: base_ = immediate & 0x3FF; return;
        case kItop: itops_ = immediate & 0x3FF; return;
        case kStmod: mode_ = immediate & 3; return;
        case kMscal: case kMscalf: start_program(immediate * 8); return;
        case kMscnt: start_program(vu_.pc); return;
        case kStmask: wanted_ = 1; return;
        case kStrow: case kStcol: wanted_ = 4; return;
        case kMpg: wanted_ = CountOf(code) * 2; return;
        case kDirect: case kDirectHl:
            wanted_ = size_t{immediate == 0 ? 65536 : immediate} * 4;
            direct_ = true;
            return;
        default: break;
    }
    if (command < kUnpack) return;  // NOP, the flushes, MARK, MSKPATH3: nothing runs beside the VIF here
    const uint32_t count = CountOf(code), write_length = write_length_ == 0 ? 256 : write_length_;
    uint32_t vectors = count;
    if (cycle_length_ < write_length)  // a filling write: fewer vectors come in than go out
        vectors = cycle_length_ * (count / write_length) + std::min(cycle_length_, count % write_length);
    wanted_ = (vectors * ComponentsOf(command) * BitsOf(command) + 31) / 32;
    if (wanted_ == 0) finish(nullptr, 0);
}

void Vif1::finish(const uint32_t *data, size_t words) {
    const uint32_t command = CommandOf(code_);
    if (command == kStmask) {
        mask_ = data[0];
    } else if (command == kStrow) {
        std::copy_n(data, 4, row_);
    } else if (command == kStcol) {
        std::copy_n(data, 4, column_);
    } else if (command == kMpg) {
        uint32_t address = (code_ & 0xFFFF) * 2;
        for (size_t index = 0; index < words; ++index) vu_.program[address++ % (kVu1ProgramBytes / 4)] = data[index];
        vu_.changed = true;
    } else {
        unpack(data, words);
    }
}

namespace {

// Numbers of one size, one after the other, to whole quadwords; one component fills all four and two repeat.
template <typename Number, uint32_t components>
void Widen(const uint8_t *bytes, uint32_t (*data)[4], uint32_t count, uint32_t address, uint32_t write_length, uint32_t skip) {
    uint32_t cycle = 0;
    for (uint32_t index = 0; index < count; ++index, bytes += components * sizeof(Number)) {
        Number input[components];
        std::memcpy(input, bytes, sizeof input);
        uint32_t *target = data[address & kDataMask];
        for (uint32_t field = 0; field < 4; ++field) target[field] = static_cast<uint32_t>(static_cast<int32_t>(input[field % components]));
        ++address;
        if (++cycle == write_length) {
            cycle = 0;
            address += skip;
        }
    }
}

template <typename Number>
void Widen(uint32_t components, const uint8_t *bytes, uint32_t (*data)[4], uint32_t count, uint32_t address, uint32_t write_length, uint32_t skip) {
    if (components == 1) Widen<Number, 1>(bytes, data, count, address, write_length, skip);
    else if (components == 2) Widen<Number, 2>(bytes, data, count, address, write_length, skip);
    else Widen<Number, 4>(bytes, data, count, address, write_length, skip);
}

}  // namespace

// The usual unpacking: no mask, nothing added, no quadword without data.
void Vif1::unpack_plainly(const uint8_t *bytes, uint32_t command, uint32_t count, uint32_t address, uint32_t write_length) {
    const uint32_t components = ComponentsOf(command), bits = BitsOf(command), skip = cycle_length_ - write_length;
    const bool zero_extend = (code_ & 0x4000) != 0;
    if (bits == 32) Widen<uint32_t>(components, bytes, vu_.data, count, address, write_length, skip);
    else if (bits == 16 && zero_extend) Widen<uint16_t>(components, bytes, vu_.data, count, address, write_length, skip);
    else if (bits == 16) Widen<int16_t>(components, bytes, vu_.data, count, address, write_length, skip);
    else if (zero_extend) Widen<uint8_t>(components, bytes, vu_.data, count, address, write_length, skip);
    else Widen<int8_t>(components, bytes, vu_.data, count, address, write_length, skip);
}

void Vif1::unpack(const uint32_t *data, size_t words) {
    const uint32_t command = CommandOf(code_), components = ComponentsOf(command), bits = BitsOf(command), count = CountOf(code_);
    const bool packed_color = (command & 15) == 15, zero_extend = (code_ & 0x4000) != 0, masked = (command & 0x10) != 0;
    const uint32_t write_length = write_length_ == 0 ? 256 : write_length_;
    uint32_t address = (code_ & 0x3FF) + ((code_ & 0x8000) != 0 ? tops_ : 0);
    const uint8_t *bytes = reinterpret_cast<const uint8_t *>(data);
    const size_t size = words * 4;
    // three components are left out: the fourth is then what follows them
    if (!masked && mode_ == 0 && !packed_color && components != 3 && bits >= 8 && cycle_length_ >= write_length) {
        unpack_plainly(bytes, command, count, address, write_length);
        return;
    }
    size_t position = 0;
    const auto component = [&](size_t at) -> uint32_t {
        uint32_t value = 0;
        if (at + bits / 8 > size) return 0;
        std::memcpy(&value, bytes + at, bits / 8);
        if (!zero_extend && bits < 32) value = static_cast<uint32_t>(static_cast<int32_t>(value << (32 - bits)) >> (32 - bits));
        return value;
    };
    uint32_t cycle = 0;
    for (uint32_t index = 0; index < count; ++index) {
        uint32_t input[4] = {};
        const bool has_data = cycle < cycle_length_ || cycle_length_ >= write_length;
        if (has_data && packed_color) {
            uint16_t color = 0;
            if (position + 2 <= size) std::memcpy(&color, bytes + position, 2);
            position += 2;
            input[0] = (color & 31) << 3;
            input[1] = (color >> 5 & 31) << 3;
            input[2] = (color >> 10 & 31) << 3;
            input[3] = (color >> 15) << 7;
        } else if (has_data) {
            const uint32_t step = bits / 8;
            for (uint32_t field = 0; field < 4; ++field) {
                // one component fills all four and two repeat; the fourth of three is what follows them, which no program may count on
                const uint32_t from = components == 1 ? 0 : components == 2 ? field & 1 : field;
                input[field] = component(position + from * step);
            }
            position += components * step;
        }
        uint32_t *target = vu_.data[address & kDataMask];
        const uint32_t mask_row = std::min(cycle, 3u);
        for (uint32_t field = 0; field < 4; ++field) {
            const uint32_t choice = masked ? (mask_ >> (mask_row * 8 + field * 2)) & 3 : has_data ? 0 : 1;
            if (choice == 3) continue;
            if (choice == 1 || (choice == 0 && !has_data)) {
                target[field] = row_[field];
            } else if (choice == 2) {
                target[field] = column_[mask_row];
            } else if (mode_ == 0 || packed_color) {
                target[field] = input[field];
            } else {
                const uint32_t sum = row_[field] + input[field];
                if (mode_ == 2) row_[field] = sum;
                target[field] = mode_ == 3 ? input[field] : sum;
            }
        }
        ++address;
        if (++cycle >= write_length) {
            cycle = 0;
            if (cycle_length_ > write_length) address += cycle_length_ - write_length;  // a skipping write
        }
    }
}

void Vif1::start_program(uint32_t address) {
    vu_.top = tops_;
    vu_.itop = itops_;
    second_buffer_ = !second_buffer_;
    tops_ = (base_ + (second_buffer_ ? offset_ : 0)) & 0x3FF;
    ++programs_;
    if (trace_vif()) std::fprintf(stderr, "vu1 program %#x top %#x itop %#x\n", address, vu_.top, vu_.itop);
    if (!vu_.run(address)) {
        ++failed_programs_;
        if (failed_programs_ <= 8) std::fprintf(stderr, "[warn] the VU1 program at %#x did not end\n", address);
    }
}

void Vif1::kick(void *context, uint32_t address) {
    Vif1 &self = *static_cast<Vif1 *>(context);
    ++self.kicks_;
    const uint32_t quadwords = vu1_packet_quadwords(self.vu_, address);
    if (trace_vif()) {
        std::fprintf(stderr, "vu1 packet at %#x: %u quadwords\n", address, quadwords);
        for (uint32_t index = 0; index < std::clamp(quadwords, 8u, 400u); ++index) {
            const uint32_t *word = self.vu_.data[(address + index) & kDataMask];
            std::fprintf(stderr, "    %08x %08x %08x %08x\n", word[0], word[1], word[2], word[3]);
        }
    }
    if (quadwords == 0) {
        static int reported = 0;
        if (reported++ < 8) std::fprintf(stderr, "[warn] the GIF packet VU1 sends from quadword %#x has no end\n", address);
        return;
    }
    if (self.sink_ == nullptr) return;
    const uint32_t first = std::min(quadwords, kVu1Quadwords - address);  // it wraps at the end of the memory
    self.sink_(self.context_, self.vu_.data[address], first);
    if (quadwords > first) self.sink_(self.context_, self.vu_.data[0], quadwords - first);
}

}  // namespace sly2::host
