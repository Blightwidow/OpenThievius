/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The console's second vector unit (VU1) for a host: its 16 KiB of data memory, 16 KiB of program memory and an interpreter of its
   microprograms, from the public hardware documentation. The game draws everything but plain GIF packets with microprograms it uploads
   (the menus' characters, particles, the world), so the picture needs them.

   What is modelled beyond the instructions' results, because microprograms rely on it: the two halves of an instruction read their registers
   before either writes; a result a later instruction needs makes that one wait (four cycles for the vector units and loads), the MAC, status and
   clip flags show four cycles after the operation that sets them, Q and P appear when their divider is done, a branch right after an
   integer operation still sees the old register, and branches and the E bit run one more instruction. Numbers have no infinities, NaNs or
   denormals. One thread runs it (the DMA's). C++ only. */
#ifndef SLY2_HOST_VU1_H
#define SLY2_HOST_VU1_H

#include <stdint.h>

#include <memory>

namespace sly2::host {

constexpr uint32_t kVu1Quadwords = 1024;      // of data memory
constexpr uint32_t kVu1ProgramBytes = 0x4000;

struct Vu1;
enum class Vu1End { kFailed, kEnded, kNoSuchStart };

/* A microprogram translated to the host's own instructions when the port is built (port/tools/vu1_translate.cpp). It does what the interpreter does,
   cycle for cycle, and leaves to it what it does not know: another start, or a jump to an address the translator did not foresee. */
struct Vu1Native {
    uint32_t bytes;  // of the program memory, from its start
    uint64_t hash;   // of them
    Vu1End (*run)(Vu1 &vu, uint32_t start);
};
void vu1_use_native(const Vu1Native *programs, size_t count);  // before anything runs; they stay where they are
uint64_t vu1_program_hash(const uint32_t *program, uint32_t bytes);

struct Vu1Instructions;  // the program's instructions, taken apart as they are first run

struct Vu1 {
    Vu1();
    ~Vu1();

    union Vector {
        float f[4];
        uint32_t u[4];
        int32_t i[4];
    };

    alignas(16) uint32_t data[kVu1Quadwords][4] = {};
    alignas(16) uint32_t program[kVu1ProgramBytes / 4] = {};
    Vector vf[32] = {};
    Vector acc = {};
    uint16_t vi[16] = {};
    float q = 0, p = 0, i = 0;
    uint32_t r = 0x3F800000;
    uint32_t mac = 0, status = 0, clip = 0;   // as an instruction reads them now
    uint32_t top = 0, itop = 0;               // what XTOP and XITOP read: the VIF sets them when it starts a program
    uint32_t pc = 0;                          // where MSCNT goes on, in bytes

    // called for each XGKICK with the quadword address of the packet
    void (*kick)(void *context, uint32_t address) = nullptr;
    void *kick_context = nullptr;

    std::unique_ptr<Vu1Instructions> instructions;
    const Vu1Native *native = nullptr;  // the translated program that is in the program memory
    bool changed = true;                // the program memory, since `native` was looked for: set it after writing there

    /* Runs from the byte address `start` until the program ends (E bit). False when it does not end within a frame's worth of cycles
       or holds an instruction the unit does not have. */
    bool run(uint32_t start);
};

/* The quadwords of the GIF packet at a data memory address, up to the end of the tag with the EOP bit (it may wrap); 0 when none ends it. */
uint32_t vu1_packet_quadwords(const Vu1 &vu, uint32_t address);

}  // namespace sly2::host
#endif
