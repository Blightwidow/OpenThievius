// SPDX-License-Identifier: AGPL-3.0-or-later

#include "openrac/disc_image.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <cctype>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <limits>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

#include "openrac/disc_reader.h"
#include "openrac/guest.h"
#include "openrac/host_env.h"

namespace {

constexpr uint32_t kLogicalSectorSize = 2048;

// Extracted Sly 1 resources that stand in for ranges of the disc (a Sly 1 build aid; the reader itself knows nothing of them).
class Catalog {
    struct CachedResource {
        std::filesystem::path path;
        uint64_t byte_count = 0;
    };

public:
    bool read(uint32_t first, uint32_t count, uint8_t* output) {
        const uint64_t byte_count = uint64_t{count} * kLogicalSectorSize;
        if (byte_count > static_cast<uint64_t>(std::numeric_limits<std::streamsize>::max())) return false;
        const auto cached = std::find_if(catalog_sectors_.begin(), catalog_sectors_.end(),
            [first, count](const auto& entry) {
                const uint64_t cached_first = entry.first;
                const uint64_t cached_sector_count = entry.second.byte_count / kLogicalSectorSize;
                return first >= cached_first && uint64_t{first} + count <= cached_first + cached_sector_count;
            });
        if (cached == catalog_sectors_.end()) return false;
        std::ifstream resource(cached->second.path, std::ios::binary);
        if (!resource) return false;
        const uint64_t resource_offset = (uint64_t{first} - cached->first) * kLogicalSectorSize;
        resource.seekg(static_cast<std::streamoff>(resource_offset), std::ios::beg);
        resource.read(reinterpret_cast<char*>(output), static_cast<std::streamsize>(byte_count));
        if (resource.gcount() != static_cast<std::streamsize>(byte_count)) return false;
        if (openrac_env_string("OPENRAC_TRACE_CD") != nullptr)
            std::fprintf(stderr, "[info] native Sly extracted resource read sector=%u count=%u file=%s\n",
                         first, count, cached->second.path.c_str());
        return true;
    }

public:
    void load_catalog_cache() {
        const char* configured = std::getenv("OPENRAC_SLY1_CATALOG_DIR");
        std::filesystem::path directory;
        if (configured != nullptr && *configured != '\0') {
            directory = configured;
        } else {
            directory = std::filesystem::current_path() / "build/port/extracted/catalog";
        }
        std::ifstream manifest(directory / "catalog.tsv");
        if (!manifest) return;
        std::string line;
        if (!std::getline(manifest, line)) return;
        while (std::getline(manifest, line)) {
            if (!line.empty() && line.back() == '\r') line.pop_back();
            std::array<std::string, 8> columns{};
            size_t start = 0;
            bool valid = true;
            for (size_t i = 0; i < columns.size(); ++i) {
                const size_t end = line.find('\t', start);
                if (i + 1 < columns.size() && end == std::string::npos) { valid = false; break; }
                columns[i] = line.substr(start, end == std::string::npos ? end : end - start);
                start = end == std::string::npos ? line.size() : end + 1;
            }
            if (!valid) continue;
            try {
                const uint32_t sector = static_cast<uint32_t>(std::stoul(columns[2]));
                const uint32_t sector_count = static_cast<uint32_t>(std::stoul(columns[4]));
                const uint64_t expected_size = uint64_t{sector_count} * kLogicalSectorSize;
                if (sector_count == 0 || expected_size > std::numeric_limits<size_t>::max()) continue;
                const std::filesystem::path filename(columns[7]);
                if (filename.has_parent_path() || filename.filename() != filename) continue;
                const std::filesystem::path resource_path = directory / filename;
                std::error_code error;
                if (std::filesystem::file_size(resource_path, error) == expected_size && !error)
                    catalog_sectors_.emplace(sector, CachedResource{resource_path, expected_size});
            } catch (...) {
                continue;
            }
        }
        if (openrac_env_string("OPENRAC_TRACE_CD") != nullptr)
            std::fprintf(stderr, "[info] loaded %zu extracted Sly resource ranges from %s\n",
                         catalog_sectors_.size(), directory.c_str());
    }

private:
    std::unordered_map<uint32_t, CachedResource> catalog_sectors_;
};

openrac::DiscReader g_disc;
Catalog g_catalog;

std::atomic<bool> g_file_request_ready{false};

}  // namespace

extern "C" int openrac_guest_disc_open(const char* path) {
    std::string reason;
    if (!g_disc.open(path, &reason)) return 0;
    g_catalog.load_catalog_cache();
    g_disc.set_read_override([](uint32_t first, uint32_t count, uint8_t* output) { return g_catalog.read(first, count, output); });
    return 1;
}

extern "C" int openrac_guest_disc_read(uint32_t first_sector, uint32_t count,
                                        uint32_t guest_address) {
    const uint32_t address = openrac_guest_ram_address(guest_address);
    if (address > openrac_guest_ram_size ||
        uint64_t{count} * kLogicalSectorSize > openrac_guest_ram_size - address) {
        openrac_guest_missing("disc read destination is outside guest RAM");
        return 0;
    }

    std::vector<uint8_t> bytes(uint64_t{count} * kLogicalSectorSize);
    if (!g_disc.read(first_sector, count, bytes.data())) {
        openrac_guest_missing("disc read is outside the image or failed");
        return 0;
    }
    std::copy(bytes.begin(), bytes.end(), openrac_guest_base + address);
    return 1;
}

extern "C" uint32_t openrac_guest_disc_sector_count(void) {
    return g_disc.sectors();
}

extern "C" int openrac_lib_sly1_iop_boot(void) {
    if (g_disc.sectors() == 0) return 0;
    // The native services replace IOP boot and its SIFCMD startup handshake.
    // Publish BOOTEND and CMDINIT, and a nonzero opaque IOP receive address.
    openrac_guest_sif_set_register(4, 0x00060000u);
    openrac_guest_sif_set_register(2u, 1u);
    constexpr uint32_t kCdState = 0x002613F0u;
    const uint32_t address = openrac_guest_ram_address(kCdState);
    if (openrac_guest_base == nullptr || address > openrac_guest_ram_size ||
        openrac_guest_ram_size - address < sizeof(uint32_t)) return 0;
    const uint32_t ready = 0x14u;
    std::memcpy(openrac_guest_base + address, &ready, sizeof(ready));
    g_file_request_ready.store(false, std::memory_order_relaxed);
    return 1;
}

extern "C" int openrac_lib_sly1_iop_initialize(int mode) {
    (void)mode;
    // The native port replaces the IOP file service; there is no IOP to boot.
    return g_disc.sectors() != 0 ? 1 : 0;
}

extern "C" int openrac_lib_sly1_iop_services_start(int mode) {
    (void)mode;
    // The guest implementation waits for IOP-side SIF RPC bind replies. Native
    // file and DMA services replace those endpoints, so mark this service group
    // initialized without starting a guest RPC poller.
    constexpr uint32_t kIopServicesReady = 0x0027AE80u;
    const uint32_t address = openrac_guest_ram_address(kIopServicesReady);
    if (openrac_guest_base == nullptr || address > openrac_guest_ram_size ||
        openrac_guest_ram_size - address < sizeof(uint32_t)) {
        openrac_guest_missing("native IOP service state is outside guest RAM");
        return 0;
    }
    const uint32_t ready = 1;
    std::memcpy(openrac_guest_base + address, &ready, sizeof(ready));
    return 1;
}

extern "C" int openrac_lib_sly1_cd_status(void) {
    // Sly's func_00140968 accepts status 0x14 as the ready state.
    return g_disc.sectors() != 0 ? 0x14 : 0;
}

extern "C" int openrac_lib_sly1_cd_disk_ready(int mode) {
    (void)mode;
    // The startup caller waits for 2; 6 is the retail poll's unavailable result.
    return g_disc.sectors() != 0 ? 2 : 6;
}

namespace {
std::atomic<int> g_cd_read_error{0};
}

extern "C" int openrac_lib_sly1_cd_read_sectors(uint32_t sector, uint32_t count,
                                                uint32_t destination, uint32_t mode) {
    const uint32_t mode_address = openrac_guest_ram_address(mode);
    if (mode_address > openrac_guest_ram_size || openrac_guest_ram_size - mode_address < 3 ||
        openrac_guest_base[mode_address + 2] != 0) {
        g_cd_read_error.store(-1, std::memory_order_relaxed);
        openrac_guest_missing("native disc read mode is unsupported");
        return 0;
    }
    const int success = openrac_guest_disc_read(sector, count, destination);
    g_cd_read_error.store(success ? 0 : -1, std::memory_order_relaxed);
    if (openrac_env_string("OPENRAC_TRACE_CD") != nullptr) {
        const uint32_t thread_id = openrac_guest_current_thread_id();
        const gaddr caller = openrac_guest_last_called_address_for_thread(thread_id);
        std::fprintf(stderr,
                     "[info] native disc read thread=%u caller=%#010x sector=%u count=%u "
                     "destination=%#010x result=%d\n",
                     thread_id, caller, sector, count, destination, success);
    }
    return success;
}

extern "C" int openrac_lib_sly1_cd_read_wait(int mode) {
    (void)mode;
    return 0;
}

extern "C" int openrac_lib_sly1_cd_read_error(void) {
    return g_cd_read_error.load(std::memory_order_relaxed);
}

extern "C" int openrac_lib_sly1_cd_file_open(uint32_t guest_path) {
    const uint32_t address = openrac_guest_ram_address(guest_path);
    if (openrac_guest_base == nullptr || address >= openrac_guest_ram_size) {
        g_file_request_ready.store(false, std::memory_order_relaxed);
        return 0;
    }
    const char* start = reinterpret_cast<const char*>(openrac_guest_base + address);
    const size_t available = openrac_guest_ram_size - address;
    const auto* end = static_cast<const char*>(std::memchr(start, '\0', available));
    if (end == nullptr) {
        g_file_request_ready.store(false, std::memory_order_relaxed);
        return 0;
    }
    const std::string path(start, static_cast<size_t>(end - start));
    uint32_t first_sector = 0;
    uint32_t byte_size = 0;
    const bool found = g_disc.find_file(path.c_str(), &first_sector, &byte_size);
    g_file_request_ready.store(found, std::memory_order_relaxed);
    return found ? 1 : 0;
}

extern "C" int openrac_lib_sly1_cd_file_ready(void) {
    return g_file_request_ready.load(std::memory_order_relaxed) ? 1 : 0;
}

extern "C" int openrac_lib_sly1_cd_file_close(void) {
    g_file_request_ready.store(false, std::memory_order_relaxed);
    return 0;
}

extern "C" int openrac_guest_disc_file_info(const char* path, uint32_t* first_sector,
                                              uint32_t* byte_size) {
    return g_disc.find_file(path, first_sector, byte_size) ? 1 : 0;
}

extern "C" int openrac_guest_disc_read_file(const char* path, uint32_t file_offset,
                                              uint32_t byte_count, uint32_t guest_address) {
    uint32_t first_sector = 0;
    uint32_t file_size = 0;
    if (!g_disc.find_file(path, &first_sector, &file_size) || file_offset > file_size ||
        byte_count > file_size - file_offset) return 0;
    const uint32_t address = openrac_guest_ram_address(guest_address);
    if (address > openrac_guest_ram_size || byte_count > openrac_guest_ram_size - address) {
        openrac_guest_missing("disc file read destination is outside guest RAM");
        return 0;
    }
    if (byte_count == 0) return 1;

    const uint32_t skipped = file_offset % kLogicalSectorSize;
    const uint32_t sectors = (skipped + byte_count + kLogicalSectorSize - 1) /
                             kLogicalSectorSize;
    std::vector<uint8_t> data(uint64_t{sectors} * kLogicalSectorSize);
    if (!g_disc.read(first_sector + file_offset / kLogicalSectorSize, sectors, data.data()))
        return 0;
    std::copy_n(data.data() + skipped, byte_count, openrac_guest_base + address);
    return 1;
}
