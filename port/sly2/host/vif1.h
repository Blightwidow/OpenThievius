/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The console's VIF1 for a host: it reads the stream of VIF codes the DMA brings (channel 1), unpacks data into VU1's memory, uploads and
   starts its microprograms and passes GIF data on (DIRECT, PATH2; a program's XGKICK, PATH1). From the public hardware documentation. A
   program runs to its end when its code is read, so the codes that wait for one have nothing to wait for. C++ only. */
#ifndef SLY2_HOST_VIF1_H
#define SLY2_HOST_VIF1_H

#include <cstddef>
#include <cstdint>
#include <vector>

#include "vu1.h"

namespace sly2::host {

/* SLY2_TRACE_VIF set in the environment: the DMA tags, VIF codes, programs and packets go to stderr, to find where a stream goes wrong. */
bool trace_vif();

class Vif1 {
public:
    using GifSink = void (*)(void *context, const void *data, uint32_t quadwords);

    explicit Vif1(GifSink sink = nullptr, void *context = nullptr);
    Vif1(const Vif1 &) = delete;
    Vif1 &operator=(const Vif1 &) = delete;

    void reset(GifSink sink, void *context);          // the registers and the stream; the memories keep what they hold
    void set_interrupt(void (*interrupt)()) { interrupt_ = interrupt; }  // what a code with the interrupt bit calls, while the VIF waits
    void feed(const uint32_t *words, size_t count);  // a code's data may span several calls

    Vu1 &vu() { return vu_; }
    uint64_t programs() const { return programs_; }              // microprograms started
    uint64_t failed_programs() const { return failed_programs_; } // that ran too long or held an unknown instruction
    uint64_t kicks() const { return kicks_; }

private:
    void code(uint32_t code);
    void finish(const uint32_t *data, size_t words);
    void interrupt_when_done();
    void unpack(const uint32_t *data, size_t words);
    void unpack_plainly(const uint8_t *bytes, uint32_t command, uint32_t count, uint32_t address, uint32_t write_length);
    void start_program(uint32_t address);
    static void kick(void *context, uint32_t address);

    Vu1 vu_;
    GifSink sink_;
    void *context_;
    void (*interrupt_)() = nullptr;
    uint32_t code_ = 0;              // the code whose data is being read
    size_t wanted_ = 0;              // its words still to come
    bool direct_ = false;            // and they go to the GIF
    std::vector<uint32_t> data_;     // what came of it, when it spans several calls
    uint32_t cycle_length_ = 1, write_length_ = 1, mode_ = 0, mask_ = 0;
    uint32_t row_[4] = {}, column_[4] = {};
    uint32_t base_ = 0, offset_ = 0, tops_ = 0, itops_ = 0;
    bool second_buffer_ = false;
    uint64_t programs_ = 0, failed_programs_ = 0, kicks_ = 0;
};

}  // namespace sly2::host
#endif
