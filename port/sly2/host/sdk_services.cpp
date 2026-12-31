// SPDX-License-Identifier: AGPL-3.0-or-later
// Host versions of Sly 2's small SDK calls that reach the IOP, the OSD configuration and the graphics synchroniser
// (sdk_services.h says what is modelled and why).

#include "sdk_services.h"

#include <cstdlib>
#include <cstring>
#include <map>
#include <mutex>

// glibc declares _Exit so, and a definition has to agree
#if defined(__GLIBC__)
#define SLY2_HOST_THROWS_NOTHING noexcept
#else
#define SLY2_HOST_THROWS_NOTHING
#endif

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

namespace {
constexpr char kRomVersion[14] = {'0', '1', '0', '0', 'J', 'C', '1', '9', '9', '4', '0', '1', '0', '1'};  // ROM version, region, type, date
constexpr int kRomVersionHandle = 3;  // 0 to 2 are the standard streams
bool g_rom_version_open = false;
int g_rom_version_position = 0;
}  // namespace

int func_00237EA8(const char* path, int) {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (path == nullptr || std::strcmp(path, "rom0:ROMVER") != 0 || g_rom_version_open) return -1;
    g_rom_version_open = true;
    g_rom_version_position = 0;
    return kRomVersionHandle;
}

int sceRead(int fd, void* buffer, int size) {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (fd != kRomVersionHandle || !g_rom_version_open || buffer == nullptr || size < 0) return -1;
    auto* bytes = static_cast<unsigned char*>(buffer);
    for (int index = 0; index < size; index++) {
        const int position = g_rom_version_position + index;
        bytes[index] = position < static_cast<int>(sizeof kRomVersion) ? static_cast<unsigned char>(kRomVersion[position]) : 0;
    }
    g_rom_version_position += size;
    return size;
}

int sceClose(int fd) {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (fd != kRomVersionHandle || !g_rom_version_open) return -1;
    g_rom_version_open = false;
    return 0;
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

void _Exit(int status) SLY2_HOST_THROWS_NOTHING { std::exit(status); }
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
