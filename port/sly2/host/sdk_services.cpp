// SPDX-License-Identifier: AGPL-3.0-or-later
// Host versions of Sly 2's small SDK calls that reach the IOP, the OSD configuration and the graphics synchroniser
// (sdk_services.h says what is modelled and why).

#include "sdk_services.h"

#include <cstdlib>
#include <map>
#include <mutex>

namespace {

constexpr unsigned kOsdRevisionShift = 13;
constexpr unsigned kOsdLanguageShift = 16;
constexpr unsigned kOsdLanguageMask = 0x1F;
constexpr unsigned kDefaultOsdLanguage = 1;
constexpr unsigned kGsResetMask = 0xFF00;

std::mutex g_mutex;
std::map<int, int> g_sif_registers;
unsigned g_osd_config = (1u << kOsdRevisionShift) | (kDefaultOsdLanguage << kOsdLanguageShift);
unsigned g_gs_imr = kGsResetMask;
Sly2HostGsCrt g_gs_crt{};

}  // namespace

extern "C" {

unsigned sceSifSetDma(void*, int) { return 0; }
int sceSifDmaStat(unsigned) { return -1; }
void sceSifStopDma(void) {}

int sceSifGetReg(int reg) {
    std::lock_guard<std::mutex> lock(g_mutex);
    const auto found = g_sif_registers.find(reg);
    return found == g_sif_registers.end() ? 0 : found->second;
}

void sceSifSetReg(int reg, int value) {
    std::lock_guard<std::mutex> lock(g_mutex);
    g_sif_registers[reg] = value;
}

void GetOsdConfigParam(unsigned* config) {
    std::lock_guard<std::mutex> lock(g_mutex);
    *config = g_osd_config;
}

void SetOsdConfigParam(unsigned* config) {
    std::lock_guard<std::mutex> lock(g_mutex);
    g_osd_config = *config;
}

void sly2_host_set_osd_language(int language) {
    std::lock_guard<std::mutex> lock(g_mutex);
    g_osd_config = (g_osd_config & ~(kOsdLanguageMask << kOsdLanguageShift)) |
                   ((static_cast<unsigned>(language) & kOsdLanguageMask) << kOsdLanguageShift);
}

int sly2_host_osd_language(void) {
    std::lock_guard<std::mutex> lock(g_mutex);
    return static_cast<int>((g_osd_config >> kOsdLanguageShift) & kOsdLanguageMask);
}

unsigned GsGetIMR(void) {
    std::lock_guard<std::mutex> lock(g_mutex);
    return g_gs_imr;
}

int GsPutIMR(int mask) {
    std::lock_guard<std::mutex> lock(g_mutex);
    const unsigned previous = g_gs_imr;
    g_gs_imr = static_cast<unsigned>(mask);
    return static_cast<int>(previous);
}

void SetGsCrt(int interlace, int mode, int frame) {
    std::lock_guard<std::mutex> lock(g_mutex);
    g_gs_crt = {1, interlace, mode, frame};
}

Sly2HostGsCrt sly2_host_gs_crt(void) {
    std::lock_guard<std::mutex> lock(g_mutex);
    return g_gs_crt;
}

void _Exit(int status) { std::exit(status); }
void _InitTLB(void) {}
void RFU116_SetSyscall(int, int) {}
void RFU116_SetSyscall_2(int, int) {}
void RFU116_SetSyscall_3(int, int) {}
void RFU116_SetSyscall_4(int, int) {}
int RFU091(int) { return 0; }
int RFU091_2(int) { return 0; }
int RFU091_3(int) { return 0; }
int Deci2Call(int, int*) { return -1; }

}  // extern "C"
