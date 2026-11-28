/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Native handling for the VIF1 DMA subset used by Sly's display lists. */
#include "openrac/guest.h"
#include "openrac/native_gs.h"
#include "openrac/native_vu1.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <utility>
#include <vector>

#include "common/env.h"
#include "common/log.h"

// Defined in vu1_native.cpp; same read-only accepted-append summary as the VU1 XGKICK path.
extern "C" void openrac_trace_accepted_kick_xyz(const void* data, size_t size,
                                                 const char* origin);

namespace {
constexpr uint32_t kVif1Chcr = 0x10009000u;
constexpr uint32_t kDmacCtrl = 0x1000E000u;
constexpr uint32_t kDmacStat = 0x1000E010u;
constexpr uint32_t kVif1Cycle = 0x10003C40u;
constexpr uint32_t kVif1Mask = 0x10003C70u;
constexpr uint32_t kVif1Itops = 0x10003C90u;
constexpr uint32_t kVif1Itop = 0x10003CD0u;
constexpr uint32_t kVif1Base = 0x10003CA0u;
constexpr uint32_t kVif1Offset = 0x10003CB0u;
constexpr uint32_t kVif1Tops = 0x10003CC0u;
constexpr uint32_t kVif1Top = 0x10003CE0u;
constexpr uint32_t kVif1Status = 0x10003C00u;
constexpr uint32_t kVif1Row = 0x10003D00u;
constexpr uint32_t kVif1Col = 0x10003D40u;
constexpr uint32_t kVu1Data = 0x1100C000u;
constexpr uint32_t kVu1Micro = 0x11008000u;
constexpr size_t kVu1MemoryBytes = 16u * 1024u;
constexpr size_t kMaxTransferBytes = 64u * 1024u * 1024u;
constexpr uint32_t kMaxTags = 1u << 16;

uint8_t* guest_address(uint32_t address) {
#if defined(OPENRAC_SLY1_DIRECT_RETAIL_MEMORY)
    return reinterpret_cast<uint8_t*>(static_cast<uintptr_t>(address));
#else
    return openrac_guest_base == nullptr ? nullptr : openrac_guest_base + address;
#endif
}

bool guest_memory_available() {
#if defined(OPENRAC_SLY1_DIRECT_RETAIL_MEMORY)
    return true;
#else
    return openrac_guest_base != nullptr;
#endif
}

struct DmaAddress {
    uint32_t address;
    bool scratchpad;
};

struct DmaSegment {
    uint32_t tag_address;
    uint32_t id;
    uint32_t qwc;
    uint32_t data_address;
    size_t stream_offset;
    size_t stream_size;
};

struct VifInputTrace {
    uint32_t destination_qword;
    size_t stream_offset;
};

uint32_t encode_address(DmaAddress value) {
    if (!value.scratchpad && value.address >= GUEST_PORT &&
        value.address - GUEST_PORT < GUEST_PORT_SIZE)
        return value.address;
    return (value.address & 0x7FFFFFFFu) | (value.scratchpad ? 0x80000000u : 0u);
}

DmaAddress decode_address(uint32_t address) {
    if (address >= GUEST_PORT && address - GUEST_PORT < GUEST_PORT_SIZE)
        return DmaAddress{address, false};
    return DmaAddress{address & 0x7FFFFFFFu, (address >> 31) != 0};
}

uint32_t load_mmio(uint32_t address) {
    uint32_t value = 0;
    std::memcpy(&value, guest_address(address), sizeof(value));
    return value;
}

void store_mmio(uint32_t address, uint32_t value) {
    std::memcpy(guest_address(address), &value, sizeof(value));
}

bool guest_span(DmaAddress address, size_t size, const uint8_t** source) {
    if (!guest_memory_available()) return false;
    if (address.scratchpad) {
        if (address.address > GUEST_SCRATCHPAD_SIZE ||
            size > GUEST_SCRATCHPAD_SIZE - address.address) return false;
        *source = guest_address(GUEST_SCRATCHPAD + address.address);
        return true;
    }
    /* Native backfills place packet data in the port heap. It has guest
     * addresses in the reserved E0000000 range, outside PS2 RAM aliases. */
    if (address.address >= GUEST_PORT &&
        address.address - GUEST_PORT <= GUEST_PORT_SIZE &&
        size <= GUEST_PORT_SIZE - (address.address - GUEST_PORT)) {
        *source = guest_address(address.address);
        return true;
    }
    const uint32_t normalized = openrac_guest_ram_address(address.address);
    if (normalized > openrac_guest_ram_size || size > openrac_guest_ram_size - normalized)
        return false;
    *source = guest_address(normalized);
    return true;
}

bool append_span(DmaAddress address, uint32_t qwc, std::vector<uint8_t>* stream) {
    const size_t bytes = static_cast<size_t>(qwc) * 16u;
    if (bytes > kMaxTransferBytes - stream->size()) return false;
    const uint8_t* source = nullptr;
    if (!guest_span(address, bytes, &source)) return false;
    stream->insert(stream->end(), source, source + bytes);
    return true;
}

bool append_tag_data(const uint8_t* tag, std::vector<uint8_t>* stream) {
    constexpr size_t tag_data_bytes = 8;
    if (tag_data_bytes > kMaxTransferBytes - stream->size()) return false;
    stream->insert(stream->end(), tag + 8, tag + 16);
    return true;
}

bool execute_chain(uint32_t chcr, std::vector<uint8_t>* stream,
                   std::vector<DmaSegment>* segments) {
    if ((chcr & 1u) == 0 || ((chcr >> 2) & 3u) != 1u)
        return false;

    const uint32_t tag_address = load_mmio(kVif1Chcr + 0x30u);
    DmaAddress tadr = decode_address(tag_address);
    std::array<DmaAddress, 2> return_addresses{};
    size_t depth = 0;

    for (uint32_t index = 0; index < kMaxTags; ++index) {
        const uint8_t* tag = nullptr;
        if (!guest_span(tadr, 16, &tag)) return false;
        uint64_t low = 0;
        std::memcpy(&low, tag, sizeof(low));
        const uint32_t qwc = static_cast<uint32_t>(low & 0xFFFFu);
        const uint32_t id = static_cast<uint32_t>((low >> 28) & 7u);
        const DmaAddress data_address = decode_address(static_cast<uint32_t>(low >> 32));
        DmaAddress payload{tadr.address + 16u, tadr.scratchpad};
        DmaAddress next = payload;
        bool stop = false;

        switch (id) {
        case 0: // REFE
            payload = data_address;
            stop = true;
            break;
        case 1: // CNT
            next.address += qwc * 16u;
            break;
        case 2: // NEXT
            next = data_address;
            break;
        case 3: // REF
        case 4: // REFS
            payload = data_address;
            break;
        case 5: // CALL
            if (depth >= return_addresses.size()) return false;
            return_addresses[depth++] = DmaAddress{tadr.address + 16u + qwc * 16u,
                                                   tadr.scratchpad};
            next = data_address;
            break;
        case 6: // RET
            if (depth == 0) stop = true;
            else next = return_addresses[--depth];
            break;
        case 7: // END
            stop = true;
            break;
        }

        const size_t stream_offset = stream->size();
        if ((chcr & (1u << 6)) != 0 && !append_tag_data(tag, stream)) return false;
        if (!append_span(payload, qwc, stream)) return false;
        segments->push_back(DmaSegment{encode_address(tadr), id, qwc,
                                      encode_address(data_address), stream_offset,
                                      stream->size() - stream_offset});
        store_mmio(kVif1Chcr + 0x10u,
                   encode_address(DmaAddress{payload.address + qwc * 16u,
                                             payload.scratchpad}));
        store_mmio(kVif1Chcr + 0x20u, 0);
        store_mmio(kVif1Chcr + 0x30u, encode_address(next));
        if (stop) return true;
        tadr = next;
    }
    return false;
}

bool execute_dma(uint32_t chcr, std::vector<uint8_t>* stream,
                 std::vector<DmaSegment>* segments) {
    if ((load_mmio(kDmacCtrl) & 1u) == 0 || (chcr & 1u) == 0) return false;
    const uint32_t mode = (chcr >> 2) & 3u;
    if (mode == 1u) return execute_chain(chcr, stream, segments);
    if (mode != 0u) return false;

    const uint32_t madr = load_mmio(kVif1Chcr + 0x10u);
    const uint32_t qwc = load_mmio(kVif1Chcr + 0x20u) & 0xFFFFu;
    const DmaAddress source{madr & 0x7FFFFFFFu, (madr >> 31) != 0};
    if (!append_span(source, qwc, stream)) return false;
    segments->push_back(DmaSegment{0, 0, qwc, madr, 0, stream->size()});
    store_mmio(kVif1Chcr + 0x10u,
               encode_address(DmaAddress{source.address + qwc * 16u, source.scratchpad}));
    store_mmio(kVif1Chcr + 0x20u, 0);
    return true;
}

bool trace_target_dma_chain(uint32_t submission_id, uint32_t chcr,
                            uint32_t madr, uint32_t qwc, uint32_t tadr,
                            const std::vector<DmaSegment>& segments,
                            uint32_t* trace_stream_begin,
                            uint32_t* trace_stream_end) {
    const char* setting = std::getenv("OPENRAC_TRACE_VU1_SETUP");
    const bool setup_trace = setting != nullptr && setting[0] != '\0' && setting[0] != '0';
    uint32_t target_address = 0x018d1270u;
    bool custom_target = false;
    if (const char* address_setting =
            std::getenv("OPENRAC_TRACE_VIF_DMA_ADDRESS")) {
        char* end = nullptr;
        const unsigned long parsed = std::strtoul(address_setting, &end, 0);
        if (end != address_setting && *end == '\0' && parsed <= 0xFFFFFFFFul) {
            target_address = static_cast<uint32_t>(parsed);
            custom_target = true;
        }
    }
    if (!setup_trace && !custom_target) return false;
    const auto target = std::find_if(segments.begin(), segments.end(),
        [target_address, custom_target](const DmaSegment& segment) {
            return segment.data_address == target_address &&
                   (custom_target || segment.tag_address == 0x003c3d60u);
        });
    if (target == segments.end()) return false;
    const size_t target_index = static_cast<size_t>(target - segments.begin());
    const size_t first = target_index == 0 ? 0 : target_index - 1u;
    size_t follow_segments = 1u;
    if (const char* follow_setting =
            std::getenv("OPENRAC_TRACE_VIF_DMA_FOLLOW_SEGMENTS")) {
        char* end = nullptr;
        const unsigned long parsed = std::strtoul(follow_setting, &end, 10);
        if (end != follow_setting && *end == '\0' && parsed <= 1024ul)
            follow_segments = static_cast<size_t>(parsed);
    }
    const size_t last = std::min(segments.size(), target_index + follow_segments + 1u);
    if (trace_stream_begin != nullptr && trace_stream_end != nullptr) {
        *trace_stream_begin = static_cast<uint32_t>(segments[first].stream_offset);
        const DmaSegment& final_segment = segments[last - 1u];
        *trace_stream_end = static_cast<uint32_t>(final_segment.stream_offset +
                                                   final_segment.stream_size);
    }
    static std::atomic_flag emitted = ATOMIC_FLAG_INIT;
    if (emitted.test_and_set(std::memory_order_relaxed)) return true;
    openrac::log::info(
        "native VIF1 target DMA root submission={} target={:#010x} segment_index={} follow_segments={} trace_stream=[{}, {}) CHCR={:#010x} MADR={:#010x} QWC={} TADR={:#010x} segments={}",
        submission_id, target_address, target_index, follow_segments,
        trace_stream_begin == nullptr ? 0u : *trace_stream_begin,
        trace_stream_end == nullptr ? 0u : *trace_stream_end,
        chcr, madr, qwc, tadr, segments.size());
    for (size_t index = first; index < last; ++index) {
        const DmaSegment& segment = segments[index];
        openrac::log::info(
            "native VIF1 target DMA neighbor index={} id={} qwc={} tag={:#010x} data={:#010x} stream_offset={} bytes={}",
            index, segment.id, segment.qwc, segment.tag_address,
            segment.data_address, segment.stream_offset, segment.stream_size);
    }
    return true;
}

bool trace_vu1_mscal_entry(uint32_t entry) {
    const char* setting = std::getenv("OPENRAC_TRACE_VU1_MSCAL_ENTRIES");
    if (setting == nullptr) return false;
    const char* cursor = setting;
    while (*cursor != '\0') {
        while (*cursor == ',' || *cursor == ' ' || *cursor == '\t') ++cursor;
        if (*cursor == '\0') break;
        char* end = nullptr;
        const unsigned long parsed = std::strtoul(cursor, &end, 0);
        if (end == cursor) {
            while (*cursor != '\0' && *cursor != ',') ++cursor;
            continue;
        }
        if (parsed == entry) return true;
        cursor = end;
        while (*cursor != '\0' && *cursor != ',') ++cursor;
    }
    return false;
}

bool skip_bytes(size_t* cursor, size_t amount, size_t size) {
    if (amount > size - *cursor) return false;
    *cursor += amount;
    return true;
}

uint32_t read_bits(const uint8_t* source, size_t bit_offset, uint32_t bit_count) {
    uint32_t value = 0;
    for (uint32_t bit = 0; bit < bit_count; ++bit) {
        const size_t source_bit = bit_offset + bit;
        value |= uint32_t((source[source_bit / 8u] >> (source_bit & 7u)) & 1u) << bit;
    }
    return value;
}

bool unpack_vu1(uint32_t command, uint32_t count, uint32_t immediate,
                const uint8_t* source, size_t source_size, size_t stream_offset,
                uint32_t submission_id, std::vector<VifInputTrace>* input_trace) {
    const bool masking = (command & 0x10u) != 0;
    const uint32_t vectors = count == 0 ? 256u : count;
    const uint32_t format = command & 0xFu;
    const uint32_t components = ((format >> 2u) & 3u) + 1u;
    constexpr uint32_t bits_per_component[] = {32u, 16u, 8u, 5u};
    const uint32_t component_bits = bits_per_component[format & 3u];
    const uint32_t vector_bits = components * component_bits;
    const size_t input_bytes_per_vector = ((vector_bits + 31u) / 32u) * 4u;
    if (vectors > source_size / input_bytes_per_vector) return false;

    const uint32_t cycle = load_mmio(kVif1Cycle);
    const uint32_t cycle_length = (cycle & 0xFFu) == 0 ? 256u : cycle & 0xFFu;
    const uint32_t write_length = ((cycle >> 8u) & 0xFFu) == 0
                                      ? 256u
                                      : (cycle >> 8u) & 0xFFu;
    if (write_length > cycle_length ||
        (write_length != cycle_length && write_length != 1u)) return false;
    const uint32_t destination_stride = write_length == cycle_length ? 1u : cycle_length;
    const uint32_t mask = masking ? load_mmio(kVif1Mask) : 0;
    const char* vu_setup_trace = std::getenv("OPENRAC_TRACE_VU1_SETUP");
    const bool vu_setup_trace_enabled = vu_setup_trace != nullptr &&
        vu_setup_trace[0] != '\0' && vu_setup_trace[0] != '0';
    static const std::array<uint32_t, 2> trace_xgkick_range = [] {
        const char* setting = std::getenv("OPENRAC_TRACE_VU1_XGKICK_DATA_QWORD");
        if (setting == nullptr) return std::array<uint32_t, 2>{0xFFFFFFFFu, 0xFFFFFFFFu};
        char* end = nullptr;
        const unsigned long first = std::strtoul(setting, &end, 0);
        if (end == setting || first >= 1024u)
            return std::array<uint32_t, 2>{0xFFFFFFFFu, 0xFFFFFFFFu};
        unsigned long last = first;
        if (*end == '-') {
            char* range_end = nullptr;
            last = std::strtoul(end + 1, &range_end, 0);
            if (range_end == end + 1 || *range_end != '\0' ||
                last >= 1024u || last < first)
                return std::array<uint32_t, 2>{0xFFFFFFFFu, 0xFFFFFFFFu};
        } else if (*end != '\0') {
            return std::array<uint32_t, 2>{0xFFFFFFFFu, 0xFFFFFFFFu};
        }
        return std::array<uint32_t, 2>{static_cast<uint32_t>(first),
                                       static_cast<uint32_t>(last)};
    }();
    const char* xgkick_trace = std::getenv("OPENRAC_TRACE_VU1_XGKICK_DATA");
    const bool xgkick_trace_enabled = xgkick_trace != nullptr &&
        xgkick_trace[0] != '\0' && xgkick_trace[0] != '0';
    bool xgkick_submission_matches = true;
    if (const char* setting = std::getenv("OPENRAC_TRACE_VU1_XGKICK_DATA_SUBMISSION")) {
        char* end = nullptr;
        const unsigned long parsed = std::strtoul(setting, &end, 0);
        if (end != setting && *end == '\0' && parsed <= 0xFFFFFFFFul)
            xgkick_submission_matches = parsed == submission_id;
    }

    uint32_t destination = immediate & 0x3FFu;
    if ((immediate & 0x8000u) != 0)
        destination = (destination + (load_mmio(kVif1Tops) & 0x3FFu)) & 0x3FFu;
    const bool zero_extend = (immediate & 0x4000u) != 0;
    const uint8_t* input = source;

    for (uint32_t vector_index = 0; vector_index < vectors; ++vector_index) {
        const uint32_t destination_index =
            (destination + vector_index * destination_stride) & 0x3FFu;
        uint8_t* output = guest_address(kVu1Data + destination_index * 16u);
        uint32_t lanes[4];
        std::memcpy(lanes, output, sizeof(lanes));
        const bool trace_transform_target = vu_setup_trace_enabled &&
            destination_index >= 136u && destination_index <= 142u;
        const bool trace_source_target = vu_setup_trace_enabled &&
            destination_index >= 348u && destination_index <= 363u;
        const bool trace_xgkick_target = xgkick_trace_enabled &&
            xgkick_submission_matches &&
            destination_index >= trace_xgkick_range[0] &&
            destination_index <= trace_xgkick_range[1];
        if (input_trace != nullptr &&
            (destination_index == 348u || destination_index == 468u))
            input_trace->push_back({destination_index, stream_offset});
        const bool trace_target =
            (destination_index >= 27u && destination_index <= 30u) ||
            (destination_index >= 32u && destination_index <= 38u) ||
            (destination_index >= 464u && destination_index <= 476u) ||
            trace_source_target || trace_transform_target || trace_xgkick_target;
        uint32_t old_lanes[4]{};
        if (trace_target) std::memcpy(old_lanes, lanes, sizeof(old_lanes));
        uint32_t input_lanes[4]{};
        if (trace_target) {
            const size_t input_copy = std::min(sizeof(input_lanes), input_bytes_per_vector);
            std::memcpy(input_lanes, input, input_copy);
        }

        uint32_t unpacked[4] = {};
        for (uint32_t component = 0; component < components; ++component) {
            uint32_t value = read_bits(input, component * component_bits, component_bits);
            if (!zero_extend && component_bits < 32u &&
                (value & (1u << (component_bits - 1u))) != 0) {
                value |= ~((1u << component_bits) - 1u);
            }
            unpacked[component] = value;
        }
        if (components == 1u) {
            unpacked[1] = unpacked[0];
            unpacked[2] = unpacked[0];
            unpacked[3] = unpacked[0];
        }
        if (masking) {
            const uint32_t mask_row = (vector_index % write_length) & 3u;
            for (uint32_t lane = 0; lane < 4; ++lane) {
                const uint32_t selector = (mask >> (2u * (mask_row * 4u + lane))) & 3u;
                if (selector == 0) {
                    if (components == 1u || lane < components)
                        lanes[lane] = unpacked[lane];
                } else if (selector == 1) {
                    lanes[lane] = load_mmio(kVif1Row + lane * 0x10u);
                } else {
                    // Column fill and write protection have not appeared in
                    // Sly's observed first-world stream. Keep rejecting them
                    // until a captured command requires those modes.
                    return false;
                }
            }
        } else {
            for (uint32_t lane = 0; lane < components; ++lane)
                lanes[lane] = unpacked[lane];
            if (components == 1u) {
                lanes[1] = lanes[0];
                lanes[2] = lanes[0];
                lanes[3] = lanes[0];
            }
        }
        std::memcpy(output, lanes, sizeof(lanes));
        static std::atomic<uint32_t> packet_write_notice{0};
        static std::atomic<uint32_t> pointer_write_notice{0};
        static std::atomic<uint32_t> setup_write_notice{0};
        static std::atomic<uint32_t> source_write_notice{0};
        static std::atomic<uint32_t> transform_write_notice{0};
        const bool trace_packet_target =
            destination_index >= 464u && destination_index <= 476u;
        const bool trace_pointer_target = vu_setup_trace_enabled &&
            destination_index >= 32u && destination_index <= 38u;
        const bool trace_setup_target = vu_setup_trace_enabled &&
            destination_index <= 38u;
        const bool trace_write =
            trace_xgkick_target ||
            (trace_packet_target &&
             packet_write_notice.fetch_add(1, std::memory_order_relaxed) < 16u) ||
            (trace_pointer_target &&
             pointer_write_notice.fetch_add(1, std::memory_order_relaxed) < 16u) ||
            (trace_setup_target &&
             setup_write_notice.fetch_add(1, std::memory_order_relaxed) < 128u) ||
            (trace_source_target &&
             source_write_notice.fetch_add(1, std::memory_order_relaxed) < 64u) ||
            (trace_transform_target &&
             transform_write_notice.fetch_add(1, std::memory_order_relaxed) < 64u);
        if (trace_write) {
            openrac::log::info(
                "native VIF1 UNPACK wrote VU submission={} qword={} command={:#04x} immediate={:#06x} vector={}/{} stream_command_offset={} stream_data_offset={} TOP={} TOPS={} BASE={} OFFSET={} DBF={} input={:#010x},{:#010x},{:#010x},{:#010x} mask={:#010x} old={:#010x},{:#010x},{:#010x},{:#010x} new={:#010x},{:#010x},{:#010x},{:#010x}",
                submission_id, destination_index, command, immediate, vector_index, vectors,
                stream_offset - sizeof(uint32_t),
                stream_offset + vector_index * input_bytes_per_vector,
                load_mmio(kVif1Top) & 0x3FFu, load_mmio(kVif1Tops) & 0x3FFu,
                load_mmio(kVif1Base) & 0x3FFu, load_mmio(kVif1Offset) & 0x3FFu,
                (load_mmio(kVif1Status) >> 7u) & 1u,
                input_lanes[0], input_lanes[1], input_lanes[2], input_lanes[3], mask,
                old_lanes[0], old_lanes[1], old_lanes[2], old_lanes[3],
                lanes[0], lanes[1], lanes[2], lanes[3]);
        }
        static std::array<std::atomic<uint32_t>, 1024> xgkick_write_notice{};
        if (trace_xgkick_target &&
            xgkick_write_notice[destination_index].fetch_add(
                1, std::memory_order_relaxed) < 8u) {
            openrac::log::info(
                "native VIF1 XGKICK UNPACK submission={} qword={} command={:#04x} immediate={:#06x} vector={}/{} stream_command_offset={} stream_data_offset={} input={:#010x},{:#010x},{:#010x},{:#010x} mask={:#010x} old={:#010x},{:#010x},{:#010x},{:#010x} new={:#010x},{:#010x},{:#010x},{:#010x}",
                submission_id, destination_index, command, immediate, vector_index, vectors,
                stream_offset - sizeof(uint32_t),
                stream_offset + vector_index * input_bytes_per_vector,
                input_lanes[0], input_lanes[1], input_lanes[2], input_lanes[3], mask,
                old_lanes[0], old_lanes[1], old_lanes[2], old_lanes[3],
                lanes[0], lanes[1], lanes[2], lanes[3]);
        }
        input += input_bytes_per_vector;
    }
    return true;
}

struct VifTrace {
    uint32_t submission_id = 0xFFFFFFFFu;
    std::array<uint32_t, 0x80> command_counts{};
    std::array<std::pair<uint32_t, uint32_t>, 32> mpg{};
    std::array<std::pair<uint32_t, uint32_t>, 32> mscal{};
    std::array<uint32_t, 4> direct_prefix{};
    struct Operand { uint32_t command; uint32_t count; uint32_t immediate; };
    std::array<Operand, 48> operands{};
    struct Program {
        uint32_t address = 0;
        uint32_t instruction_count = 0;
        std::array<uint32_t, 64> upper_opcodes{};
    };
    std::array<Program, 32> programs{};
    uint32_t mpg_total = 0;
    uint32_t mscal_total = 0;
    size_t failure_offset = 0;
    uint32_t failure_code = 0;
    size_t mpg_count = 0;
    size_t mscal_count = 0;
    size_t operand_count = 0;
    size_t program_count = 0;
    bool has_direct_prefix = false;
    bool failed_in_vu = false;
    uint32_t failed_vu_pipeline = 0;
    uint32_t failed_vu_entry = 0xFFFFFFFFu;
    uint32_t failed_vu_pc = 0;
    uint32_t failed_vu_word = 0;
    uint32_t failed_vu_paired = 0;
};

std::atomic_flag g_vu_unsupported_notice = ATOMIC_FLAG_INIT;

void trace_vu1_program(uint32_t address, VifTrace* trace) {
    address &= 0x7FFu;
    if (const char* setting = std::getenv("OPENRAC_TRACE_VU1_PROGRAM_WORDS")) {
        char* end = nullptr;
        const unsigned long selected = std::strtoul(setting, &end, 0);
        static std::array<std::atomic<bool>, kVu1MemoryBytes / 8u> dumped{};
        if (end != setting && *end == '\0' && selected == address &&
            !dumped[address].exchange(true, std::memory_order_relaxed)) {
            for (uint32_t index = address; index < kVu1MemoryBytes / 8u; ++index) {
                uint32_t lower = 0;
                uint32_t upper = 0;
                const uint8_t* instruction = guest_address(kVu1Micro + index * 8u);
                std::memcpy(&lower, instruction, sizeof(lower));
                std::memcpy(&upper, instruction + 4u, sizeof(upper));
                openrac::log::info(
                    "native VU1 program word address={} pc={} lower={:#010x} upper={:#010x}",
                    address, index, lower, upper);
                if ((upper & (1u << 30u)) != 0) break;
            }
        }
    }
    for (size_t i = 0; i < trace->program_count; ++i) {
        if (trace->programs[i].address == address) return;
    }
    if (trace->program_count == trace->programs.size()) return;

    VifTrace::Program program;
    program.address = address;
    for (uint32_t index = address; index < kVu1MemoryBytes / 8u; ++index) {
        uint32_t upper = 0;
        const uint8_t* instruction = guest_address(kVu1Micro + index * 8u);
        std::memcpy(&upper, instruction + 4u, sizeof(upper));
        ++program.instruction_count;
        ++program.upper_opcodes[upper & 0x3Fu];
        if ((upper & (1u << 30u)) != 0) break; // E-bit ends the microprogram.
    }
    trace->programs[trace->program_count++] = program;
}

bool execute_vif_stream(const std::vector<uint8_t>& stream, size_t* direct_bytes,
                        uint32_t* unsupported_command, VifTrace* trace,
                        std::vector<VifInputTrace>* input_trace) {
    size_t cursor = 0;
    while (cursor + sizeof(uint32_t) <= stream.size()) {
        uint32_t code = 0;
        std::memcpy(&code, stream.data() + cursor, sizeof(code));
        trace->failure_offset = cursor;
        trace->failure_code = code;
        cursor += sizeof(code);
        const uint32_t command = (code >> 24) & 0x7Fu;
        const uint32_t count = (code >> 16) & 0xFFu;
        const uint32_t immediate = code & 0xFFFFu;
        ++trace->command_counts[command];
        if (((command >= 1u && command <= 3u) || command == 0x50u ||
             command == 0x51u ||
             (command >= 0x60u && command <= 0x7Fu)) &&
            trace->operand_count < trace->operands.size()) {
            trace->operands[trace->operand_count++] = {command, count, immediate};
        }

        if (command == 0x50u || command == 0x51u) { // DIRECT / DIRECTHL
            const uint32_t qwc = immediate == 0 ? 0x10000u : immediate;
            const size_t bytes = static_cast<size_t>(qwc) * 16u;
            if (bytes > stream.size() - cursor) return false;
            const char* target_command_setting =
                std::getenv("OPENRAC_TRACE_VIF_TARGET_COMMANDS");
            const uint32_t command_offset = static_cast<uint32_t>(cursor - sizeof(code));
            if (const char* offset_setting =
                    std::getenv("OPENRAC_TRACE_VIF_DIRECT_OFFSET")) {
                char* end = nullptr;
                const unsigned long parsed = std::strtoul(offset_setting, &end, 0);
                static std::atomic_flag direct_dumped = ATOMIC_FLAG_INIT;
                if (end != offset_setting && *end == '\0' &&
                    parsed == command_offset &&
                    !direct_dumped.test_and_set(std::memory_order_relaxed)) {
                    openrac::log::info(
                        "native VIF1 direct packet dump submission={} stream_offset={} command={:#04x} qwc={}",
                        trace->submission_id, command_offset, command, qwc);
                    const size_t dump_qwords = std::min<size_t>(qwc, 64u);
                    for (size_t qword = 0; qword < dump_qwords; ++qword) {
                        uint64_t low = 0;
                        uint64_t high = 0;
                        std::memcpy(&low, stream.data() + cursor + qword * 16u, 8u);
                        std::memcpy(&high, stream.data() + cursor + qword * 16u + 8u, 8u);
                        openrac::log::info(
                            "native VIF1 direct packet qword={} low={:#018x} high={:#018x}",
                            qword, low, high);
                    }
                    if (dump_qwords < qwc)
                        openrac::log::info(
                            "native VIF1 direct packet dump truncated qwords_shown={} qwords_total={}",
                            dump_qwords, qwc);
                }
            }
            openrac_guest_vu1_set_trace_context(trace->submission_id, command_offset);
            const bool trace_target_command = target_command_setting != nullptr &&
                target_command_setting[0] != '\0' && target_command_setting[0] != '0' &&
                openrac_guest_vu1_trace_target_context_matches() != 0;
            if (trace_target_command) {
                uint32_t first[4]{};
                if (bytes >= sizeof(first))
                    std::memcpy(first, stream.data() + cursor, sizeof(first));
                openrac::log::info(
                    "native VIF1 target DIRECT submission={} command_offset={} command={:#04x} qwc={} bytes={} first={:#010x},{:#010x},{:#010x},{:#010x}",
                    trace->submission_id, command_offset, command, qwc, bytes,
                    first[0], first[1], first[2], first[3]);
            }
            openrac_guest_vu1_set_trace_context(0xFFFFFFFFu, 0xFFFFFFFFu);
            if (!trace->has_direct_prefix && bytes >= sizeof(trace->direct_prefix)) {
                std::memcpy(trace->direct_prefix.data(), stream.data() + cursor,
                            sizeof(trace->direct_prefix));
                trace->has_direct_prefix = true;
            }
            char trace_origin[96] = "vif1-direct";
            const char* xyz_trace_setting = std::getenv("OPENRAC_TRACE_GS_XYZ");
            if (trace_target_command && xyz_trace_setting != nullptr &&
                xyz_trace_setting[0] != '\0' && xyz_trace_setting[0] != '0') {
                std::snprintf(trace_origin, sizeof(trace_origin),
                              "vif1-direct target submission=%u offset=%u",
                              trace->submission_id, command_offset);
            } else if (std::getenv("OPENRAC_TRACE_GS_XYZ_SUMMARY") != nullptr) {
                std::snprintf(trace_origin, sizeof(trace_origin),
                              "vif1-direct submission=%u offset=%u",
                              trace->submission_id, command_offset);
            }
            openrac_trace_accepted_kick_xyz(stream.data() + cursor, bytes, trace_origin);
            openrac_guest_gif_stream_write_from(stream.data() + cursor, bytes,
                                                trace_origin);
            cursor += bytes;
            *direct_bytes += bytes;
            continue;
        }

        if (command >= 0x60u && command <= 0x7Fu) { // UNPACK
            const uint32_t loops = count == 0 ? 256u : count;
            const uint32_t format = command & 0xFu;
            const uint32_t components = ((format >> 2) & 3u) + 1u;
            constexpr uint32_t bits_per_component[] = {32u, 16u, 8u, 5u};
            const uint64_t bits = uint64_t{components} * bits_per_component[format & 3u];
            const uint64_t bytes_per_vector = ((bits + 31u) / 32u) * 4u;
            const uint64_t bytes = bytes_per_vector * loops;
            if (bytes > stream.size() - cursor) return false;
            const char* target_command_setting =
                std::getenv("OPENRAC_TRACE_VIF_TARGET_COMMANDS");
            const uint32_t command_offset = static_cast<uint32_t>(cursor - sizeof(code));
            openrac_guest_vu1_set_trace_context(trace->submission_id, command_offset);
            const bool trace_target_command = target_command_setting != nullptr &&
                target_command_setting[0] != '\0' && target_command_setting[0] != '0' &&
                openrac_guest_vu1_trace_target_context_matches() != 0;
            if (trace_target_command) {
                uint32_t destination = immediate & 0x3FFu;
                const uint32_t tops = load_mmio(kVif1Tops) & 0x3FFu;
                if ((immediate & 0x8000u) != 0)
                    destination = (destination + tops) & 0x3FFu;
                const uint32_t cycle = load_mmio(kVif1Cycle);
                const uint32_t cycle_length = (cycle & 0xFFu) == 0
                    ? 256u : cycle & 0xFFu;
                const uint32_t write_length = ((cycle >> 8u) & 0xFFu) == 0
                    ? 256u : (cycle >> 8u) & 0xFFu;
                const uint32_t stride = write_length == cycle_length
                    ? 1u : cycle_length;
                openrac::log::info(
                    "native VIF1 target UNPACK submission={} command_offset={} data_offset={} command={:#04x} format={:#x} vectors={} immediate={:#06x} destination={} stride={} TOP={} TOPS={} bytes={}",
                    trace->submission_id, command_offset, cursor, command,
                    command & 0xFu, loops, immediate, destination, stride,
                    load_mmio(kVif1Top) & 0x3FFu, tops, bytes);
            }
            const bool unpack_ok = unpack_vu1(
                command, count, immediate, stream.data() + cursor,
                static_cast<size_t>(bytes), cursor, trace->submission_id, input_trace);
            openrac_guest_vu1_set_trace_context(0xFFFFFFFFu, 0xFFFFFFFFu);
            if (!unpack_ok) {
                *unsupported_command = command;
                return false;
            }
            cursor += static_cast<size_t>(bytes);
            continue;
        }

        size_t immediate_bytes = 0;
        switch (command) {
        case 0x01: // STCYCL
            store_mmio(kVif1Cycle, immediate);
            break;
        case 0x02: { // OFFSET (VIF1)
            store_mmio(kVif1Offset, immediate & 0x3FFu);
            store_mmio(kVif1Status, load_mmio(kVif1Status) & ~(1u << 7));
            // OFFSET clears DBF and rebases BASE to the current TOPS buffer.
            const uint32_t current_top = load_mmio(kVif1Tops) & 0x3FFu;
            store_mmio(kVif1Base, current_top);
            store_mmio(kVif1Tops, current_top);
            break;
        }
        case 0x03: { // BASE (VIF1)
            store_mmio(kVif1Base, immediate & 0x3FFu);
            break;
        }
        case 0x04: // ITOP
            store_mmio(kVif1Itops, immediate & 0x3FFu);
            break;
        case 0x20: { // STMASK
            immediate_bytes = 4;
            if (immediate_bytes > stream.size() - cursor) return false;
            uint32_t mask = 0;
            std::memcpy(&mask, stream.data() + cursor, sizeof(mask));
            store_mmio(kVif1Mask, mask);
            break;
        }
        case 0x30: // STROW
        case 0x31: { // STCOL
            immediate_bytes = 16;
            if (immediate_bytes > stream.size() - cursor) return false;
            const uint32_t base = command == 0x30 ? kVif1Row : kVif1Col;
            for (uint32_t index = 0; index < 4; ++index) {
                uint32_t value = 0;
                std::memcpy(&value, stream.data() + cursor + index * 4u,
                            sizeof(value));
                store_mmio(base + index * 0x10u, value);
            }
            break;
        }
        case 0x4A: // MPG
            ++trace->mpg_total;
            if (trace->mpg_count < trace->mpg.size())
                trace->mpg[trace->mpg_count++] = {immediate,
                                                   count == 0 ? 256u : count};
            immediate_bytes = static_cast<size_t>(count == 0 ? 256u : count) * 8u;
            if (immediate_bytes > stream.size() - cursor) return false;
            if (immediate > kVu1MemoryBytes / 8u ||
                immediate_bytes > kVu1MemoryBytes - static_cast<size_t>(immediate) * 8u) {
                *unsupported_command = command;
                return false;
            }
            std::memcpy(guest_address(kVu1Micro + static_cast<uint32_t>(immediate * 8u)),
                        stream.data() + cursor, immediate_bytes);
            break;
        case 0x14: case 0x15: case 0x17: // MSCAL / MSCALF / MSCNT
            {
                const uint32_t mscal_offset =
                    static_cast<uint32_t>(cursor - sizeof(uint32_t));
                openrac_guest_vu1_set_trace_context(trace->submission_id, mscal_offset);
                const char* trace_mscal_setting = std::getenv("OPENRAC_TRACE_VU1_LOOP");
                const char* target_mscal_setting =
                    std::getenv("OPENRAC_TRACE_VIF_MSCAL_TARGET");
                static std::atomic<uint32_t> mscal_trace_count{0};
                const bool trace_mscal_enabled = trace_mscal_setting != nullptr &&
                    trace_mscal_setting[0] != '\0' && trace_mscal_setting[0] != '0';
                const bool trace_selected_mscal =
                    trace_vu1_mscal_entry(immediate & 0xFFFFu);
                const bool trace_target_mscal = target_mscal_setting != nullptr &&
                    target_mscal_setting[0] != '\0' && target_mscal_setting[0] != '0' &&
                    openrac_guest_vu1_trace_target_context_matches() != 0;
                const uint32_t mscal_trace_ordinal = trace_mscal_enabled
                    ? mscal_trace_count.fetch_add(1, std::memory_order_relaxed)
                    : 0xFFFFFFFFu;
                if (trace_selected_mscal || trace_target_mscal ||
                    (trace_mscal_enabled &&
                     ((immediate & 0xFFFFu) == 0x411u ||
                      mscal_trace_ordinal < 256u))) {
                    openrac::log::info(
                        "native VIF1 MSCAL submission={} stream_offset={} command={:#04x} entry={} ordinal={}",
                        trace->submission_id, mscal_offset, command,
                        immediate & 0xFFFFu, trace->mscal_total);
                }
                const uint32_t status = load_mmio(kVif1Status);
                const uint32_t base = load_mmio(kVif1Base) & 0x3FFu;
                const uint32_t offset = load_mmio(kVif1Offset) & 0x3FFu;
                const uint32_t tops = load_mmio(kVif1Tops) & 0x3FFu;
                const bool double_buffer = (status & (1u << 7u)) != 0;
                const uint32_t itop = load_mmio(kVif1Itops) & 0x3FFu;
                store_mmio(kVif1Top, tops);
                store_mmio(kVif1Itop, itop);
                store_mmio(kVif1Tops, double_buffer ? base : (base + offset) & 0x3FFu);
                store_mmio(kVif1Status, status ^ (1u << 7u));
                static std::atomic<uint32_t> state_notice_count{0};
                if (std::getenv("OPENRAC_TRACE_VIF_STATE") != nullptr &&
                    state_notice_count.fetch_add(1, std::memory_order_relaxed) < 32u) {
                    openrac::log::info(
                        "native VIF1 buffer switch command={:#04x} entry={} BASE={} OFFSET={} old_TOPS={} TOP={} new_TOPS={} DBF={}->{}",
                        command, immediate & 0xFFFFu, base, offset, tops, tops,
                        load_mmio(kVif1Tops) & 0x3FFu, (status >> 7u) & 1u,
                        ((status ^ (1u << 7u)) >> 7u) & 1u);
                }
                openrac_guest_vu1_set_itop(itop);
            }
            ++trace->mscal_total;
            if (trace->mscal_count < trace->mscal.size())
                trace->mscal[trace->mscal_count++] = {command, immediate & 0xFFFFu};
#if defined(OPENRAC_NATIVE_SLY_WORLD_RENDERER)
            {
            // These VU1 programs emit PS2-only particle and outline packets.
            // The native OpenGL path draws Sly meshes directly, so skip those
            // render-only passes and continue consuming the VIF stream.
            const uint32_t native_render_only_index =
                (immediate & 0xFFFFu) == 0x26Du ? 0u :
                (immediate & 0xFFFFu) == 0x110u ? 1u : 2u;
            if (command != 0x17u && native_render_only_index < 2u) {
                static std::array<std::atomic<uint32_t>, 2> native_render_bypass_notice{};
                if (native_render_bypass_notice[native_render_only_index].fetch_add(
                        1, std::memory_order_relaxed) < 16u) {
                    openrac::log::info(
                        "native VIF1 bypassed VU1 {} pass submission={} offset={} entry={:#x}",
                        native_render_only_index == 0u ? "outline" : "particle",
                        trace->submission_id, cursor - sizeof(uint32_t),
                        immediate & 0xFFFFu);
                }
                openrac_guest_vu1_set_trace_context(0xFFFFFFFFu, 0xFFFFFFFFu);
                break;
            }
            }
#endif
            if (command != 0x17u) trace_vu1_program(immediate, trace);
            {
                uint32_t vu_unsupported = 0;
                uint32_t vu_pc = 0;
                uint32_t vu_pipeline = 0;
                uint32_t vu_paired = 0;
                const uint32_t entry = command == 0x17u ? 0xFFFFFFFFu : immediate;
                if (!openrac_guest_vu1_execute(entry, &vu_unsupported, &vu_pc,
                                               &vu_pipeline, &vu_paired)) {
                    trace->failed_in_vu = true;
                    trace->failed_vu_pipeline = vu_pipeline;
                    trace->failed_vu_entry = entry;
                    trace->failed_vu_pc = vu_pc;
                    trace->failed_vu_word = vu_unsupported;
                    trace->failed_vu_paired = vu_paired;
                    if (!g_vu_unsupported_notice.test_and_set(std::memory_order_relaxed)) {
                        if (vu_pipeline == 3u) {
                            openrac::log::warn(
                                "native VU1 instruction budget exhausted at PC {:#x} from entry {}",
                                vu_pc, entry == 0xFFFFFFFFu ? "MSCNT" : "MSCAL");
                        } else {
                            openrac::log::warn(
                                "native VU1 {} stopped at {} {:#010x} (paired {:#010x}) at PC {:#x} from entry {}",
                                vu_pipeline == 2u ? "execution" : "translation",
                                vu_pipeline == 0u ? "upper instruction" :
                                vu_pipeline == 1u ? "lower instruction" : "device command",
                                vu_unsupported, vu_paired, vu_pc,
                                entry == 0xFFFFFFFFu ? "MSCNT" : "MSCAL");
                        }
                    }
                    const char* sequence_trace =
                        std::getenv("OPENRAC_TRACE_VIF_AFTER_MSCAL");
                    static std::atomic<uint32_t> sequence_trace_count{0};
                    if (entry == 0x26Du && sequence_trace != nullptr &&
                        sequence_trace[0] != '\0' && sequence_trace[0] != '0' &&
                        sequence_trace_count.fetch_add(1, std::memory_order_relaxed) < 4u) {
                        for (size_t lookahead = 0; lookahead < 64u &&
                             lookahead + sizeof(uint32_t) <= stream.size() - cursor;
                             lookahead += sizeof(uint32_t)) {
                            uint32_t next_code = 0;
                            std::memcpy(&next_code, stream.data() + cursor + lookahead,
                                        sizeof(next_code));
                            openrac::log::info(
                                "native VIF1 after MSCAL entry={} offset={:#x} code={:#010x} command={:#04x}",
                                entry, cursor + lookahead, next_code,
                                (next_code >> 24u) & 0x7Fu);
                        }
                    }
                    *unsupported_command = command;
                    openrac_guest_vu1_set_trace_context(0xFFFFFFFFu, 0xFFFFFFFFu);
                    return false;
                }
                openrac_guest_vu1_set_trace_context(0xFFFFFFFFu, 0xFFFFFFFFu);
            }
            break;
        case 0x00: case 0x05: case 0x06: case 0x07:
        case 0x10: case 0x11: case 0x13:
            break;
        default:
            if (openrac::env::flag(openrac::env::Var::TraceVifUnsupportedAll)) {
                static std::atomic<uint32_t> unsupported_notice{0};
                if (unsupported_notice.fetch_add(1, std::memory_order_relaxed) < 256u) {
                    openrac::log::warn(
                        "native VIF1 unsupported command submission={} offset={} command={:#04x} count={} immediate={:#06x} code={:#010x}",
                        trace->submission_id, cursor - sizeof(code), command, count,
                        immediate, code);
                }
            }
            *unsupported_command = command;
            return false;
        }
        if (!skip_bytes(&cursor, immediate_bytes, stream.size())) return false;
    }
    return cursor == stream.size();
}

std::atomic<uint32_t> g_transfer_count{0};
std::atomic<uint32_t> g_traced_transfer_count{0};
std::atomic_flag g_unsupported_notice = ATOMIC_FLAG_INIT;
}

extern "C" unsigned int sly1_native_host32_preceding_retail_mapping_for_pc(unsigned int pc)
    __attribute__((weak));

extern "C" void sly1_native_trace_vif_mscal(uint32_t entry, uint32_t command,
                                             uint32_t callsite) {
    if (entry != 0x411u) return;
    const char* setting = std::getenv("OPENRAC_TRACE_VIF_WRITES");
    if (setting == nullptr || setting[0] == '\0' || setting[0] == '0') return;
    const uint32_t retail_mapping = sly1_native_host32_preceding_retail_mapping_for_pc != nullptr
        ? sly1_native_host32_preceding_retail_mapping_for_pc(callsite) : 0u;
    openrac::log::info(
        "native VIF target MSCAL entry={:#x} command={:#04x} caller={:#x} preceding_retail_mapping={:#010x}",
        entry, command, callsite, retail_mapping);
}

extern "C" void sly1_native_trace_vif_unpack_writer(uint32_t writer,
                                                      uint32_t format,
                                                      uint32_t count,
                                                      uint32_t source,
                                                      uint32_t vu_address,
                                                      uint32_t callsite) {
    if (format != 0xCu || count != 7u || vu_address != 0x1D4u) return;
    const char* setting = std::getenv("OPENRAC_TRACE_VIF_WRITES");
    if (setting == nullptr || setting[0] == '\0' || setting[0] == '0') return;
    const uint32_t retail_mapping = sly1_native_host32_preceding_retail_mapping_for_pc != nullptr
        ? sly1_native_host32_preceding_retail_mapping_for_pc(callsite) : 0u;
    openrac::log::info(
        "native VIF target WriteVifUnpack writer={:#x} format={:#x} count={} source={:#x} vu={:#x} caller={:#x} preceding_retail_mapping={:#010x}",
        writer, format, count, source, vu_address, callsite, retail_mapping);
}

extern "C" void sly1_native_trace_vif_reserve(uint32_t writer,
                                                uint32_t format,
                                                uint32_t count,
                                                uint32_t vu_address,
                                                uint32_t byte_count,
                                                uint32_t cursor,
                                                uint32_t callsite) {
    const char* setting = std::getenv("OPENRAC_TRACE_VIF_WRITES");
    if (setting == nullptr || setting[0] == '\0' || setting[0] == '0') return;
    if (format == 0xCu && count == 7u) {
        static std::atomic<uint32_t> seven_vector_notice{0};
        if (seven_vector_notice.fetch_add(1, std::memory_order_relaxed) < 64u) {
            const uint32_t retail_mapping = sly1_native_host32_preceding_retail_mapping_for_pc != nullptr
                ? sly1_native_host32_preceding_retail_mapping_for_pc(callsite) : 0u;
            openrac::log::info(
                "native VIF seven-vector reserve writer={:#x} vu={:#x} bytes={} cursor={:#x} caller={:#x} preceding_retail_mapping={:#010x}",
                writer, vu_address, byte_count, cursor, callsite, retail_mapping);
        }
    }
    struct PendingRange {
        uint32_t writer = 0;
        uint32_t format = 0;
        uint32_t count = 0;
        uint32_t vu_address = 0;
        uint32_t byte_count = 0;
        uint32_t cursor = 0;
        uint32_t callsite = 0;
    };
    static thread_local PendingRange previous{};
    if (previous.cursor != 0 && previous.format == 0xCu &&
        previous.byte_count >= sizeof(uint32_t)) {
        const uint32_t inspect_bytes = std::min(previous.byte_count, 0x10000u);
        const uint8_t* data = nullptr;
        uint8_t stack_anchor = 0;
        const uintptr_t stack_address = reinterpret_cast<uintptr_t>(&stack_anchor);
        const uintptr_t previous_address = previous.cursor;
        const uintptr_t stack_distance = stack_address > previous_address
            ? stack_address - previous_address : previous_address - stack_address;
        if (stack_distance < 8u * 1024u * 1024u) {
            data = reinterpret_cast<const uint8_t*>(previous_address);
        } else {
            guest_span(DmaAddress{previous.cursor, false}, inspect_bytes, &data);
        }
        if (data != nullptr) {
            for (uint32_t index = 0; index < inspect_bytes / sizeof(uint32_t); ++index) {
                uint32_t bits = 0;
                std::memcpy(&bits, data + index * sizeof(bits), sizeof(bits));
                if ((bits & 0x7F800000u) == 0x7F800000u &&
                    (bits & 0x007FFFFFu) != 0) {
                    openrac::log::info(
                        "native VIF reserved payload contains non-finite data writer={:#x} format={} count={} vu={:#x} cursor={:#x} bytes={} word={} value={:#010x} callsite={:#x}",
                        previous.writer, previous.format, previous.count,
                        previous.vu_address, previous.cursor, previous.byte_count,
                        index, bits, previous.callsite);
                    break;
                }
            }
        }
    }
    static std::atomic<uint32_t> notice_count{0};
    if (notice_count.fetch_add(1, std::memory_order_relaxed) < 256u) {
        openrac::log::info(
            "native VIF reserve writer={:#x} format={:#x} count={} vu={:#x} bytes={} cursor={:#x} caller={:#x}",
            writer, format, count, vu_address, byte_count, cursor, callsite);
    }
    if ((format == 0xCu && count == 8u && vu_address == 0x1CBu) ||
        (format == 0xCu && count == 7u && vu_address == 0x1D4u)) {
        static std::atomic<uint32_t> target_notice_count{0};
        if (target_notice_count.fetch_add(1, std::memory_order_relaxed) < 64u) {
            const uint32_t retail_mapping = sly1_native_host32_preceding_retail_mapping_for_pc != nullptr
                ? sly1_native_host32_preceding_retail_mapping_for_pc(callsite) : 0u;
            openrac::log::info(
                "native VIF target reserve writer={:#x} format={:#x} count={} vu={:#x} bytes={} cursor={:#x} caller={:#x} preceding_retail_mapping={:#010x}",
                writer, format, count, vu_address, byte_count, cursor, callsite,
                retail_mapping);
        }
    }
    previous = {writer, format, count, vu_address, byte_count, cursor, callsite};
}

extern "C" int openrac_guest_vif1_mmio_store32(uint32_t address, uint32_t value) {
    if (address == 0x10003C10u) {
        store_mmio(address, value);
        if ((value & 1u) != 0) {
            for (uint32_t reg : {kVif1Status, kVif1Cycle, kVif1Mask, kVif1Itops,
                                 kVif1Itop, kVif1Base, kVif1Offset, kVif1Tops,
                                 kVif1Top})
                store_mmio(reg, 0);
            for (uint32_t index = 0; index < 4; ++index) {
                store_mmio(kVif1Row + index * 0x10u, 0);
                store_mmio(kVif1Col + index * 0x10u, 0);
            }
        }
        return 1;
    }
    if (address == 0x10003C20u) {
        store_mmio(address, value);
        return 1;
    }
    if (address != kVif1Chcr || (value & 0x100u) == 0) return 0;
    if (!guest_memory_available()) return 1;

    store_mmio(kVif1Chcr, value);
    const uint32_t initial_madr = load_mmio(kVif1Chcr + 0x10u);
    const uint32_t initial_qwc = load_mmio(kVif1Chcr + 0x20u);
    const uint32_t initial_tadr = load_mmio(kVif1Chcr + 0x30u);
    const bool trace_timing = std::getenv("OPENRAC_TRACE_VIF_DMA_TIMING") != nullptr;
    const auto timing_start = trace_timing ? std::chrono::steady_clock::now()
                                           : std::chrono::steady_clock::time_point{};
    std::vector<uint8_t> stream;
    std::vector<DmaSegment> segments;
    std::vector<VifInputTrace> input_trace;
    size_t direct_bytes = 0;
    uint32_t unsupported = 0xFFFFFFFFu;
    VifTrace trace;
    static std::atomic<uint32_t> submission_sequence{0};
    trace.submission_id = submission_sequence.fetch_add(1, std::memory_order_relaxed);
    const bool dma_ok = execute_dma(value, &stream, &segments);
    if (dma_ok) {
        if (const char* offset_setting =
                std::getenv("OPENRAC_TRACE_VIF_DIRECT_OFFSET")) {
            char* end = nullptr;
            const unsigned long parsed = std::strtoul(offset_setting, &end, 0);
            static std::atomic_flag source_notice = ATOMIC_FLAG_INIT;
            if (end != offset_setting && *end == '\0' && parsed < stream.size() &&
                !source_notice.test_and_set(std::memory_order_relaxed)) {
                for (const DmaSegment& segment : segments) {
                    if (parsed >= segment.stream_offset &&
                        parsed < segment.stream_offset + segment.stream_size) {
                        openrac::log::info(
                            "native VIF1 traced DIRECT source submission={} stream_offset={} segment={} tag={:#010x} data={:#010x} qwc={} segment_offset={} segment_bytes={}",
                            trace.submission_id, parsed, segment.id,
                            segment.tag_address, segment.data_address, segment.qwc,
                            parsed - segment.stream_offset, segment.stream_size);
                        break;
                    }
                }
            }
        }
        uint32_t trace_stream_begin = 0xFFFFFFFFu;
        uint32_t trace_stream_end = 0xFFFFFFFFu;
        trace_target_dma_chain(trace.submission_id, value, initial_madr,
                               initial_qwc, initial_tadr, segments,
                               &trace_stream_begin, &trace_stream_end);
        // The VU trace context is thread-local and DMA stream offsets restart
        // at zero for each submission. Clear the previous target on every
        // unmatched chain so an identical offset in a later submission cannot
        // inherit stale target provenance.
        openrac_guest_vu1_set_trace_target_submission(
            trace_stream_begin == 0xFFFFFFFFu ? 0xFFFFFFFFu : trace.submission_id,
            trace_stream_begin, trace_stream_end);
    }
    const bool vif_ok = dma_ok && execute_vif_stream(
        stream, &direct_bytes, &unsupported, &trace, &input_trace);
    if (trace_timing) {
        static std::atomic<uint32_t> timing_notice_count{0};
        if (timing_notice_count.fetch_add(1, std::memory_order_relaxed) < 512u) {
            const auto elapsed_us = std::chrono::duration_cast<std::chrono::microseconds>(
                std::chrono::steady_clock::now() - timing_start).count();
            openrac::log::info(
                "native VIF1 DMA timing submission={} dma_ok={} vif_ok={} bytes={} segments={} MSCAL={} DIRECT_bytes={} elapsed_us={}",
                trace.submission_id, dma_ok ? 1u : 0u, vif_ok ? 1u : 0u,
                stream.size(), segments.size(), trace.mscal_total, direct_bytes,
                elapsed_us);
        }
    }
    static std::array<std::atomic<uint32_t>, 2> input_source_notice{};
    const char* input_source_setting = std::getenv("OPENRAC_TRACE_VU1_SETUP");
    if (input_source_setting != nullptr && input_source_setting[0] != '\0' &&
        input_source_setting[0] != '0') {
        for (const VifInputTrace& input : input_trace) {
            const size_t notice_index = input.destination_qword == 348u ? 0u : 1u;
            if (input_source_notice[notice_index].fetch_add(
                    1, std::memory_order_relaxed) >= 64u)
                continue;
            for (const DmaSegment& segment : segments) {
                if (input.stream_offset < segment.stream_offset ||
                    input.stream_offset >= segment.stream_offset + segment.stream_size)
                    continue;
                const bool inline_payload = segment.id == 1u || segment.id == 2u ||
                    segment.id == 5u || segment.id == 6u || segment.id == 7u;
                const size_t transfer_tag_bytes = (value & (1u << 6u)) != 0 ? 8u : 0u;
                const size_t segment_offset = input.stream_offset - segment.stream_offset;
                const size_t payload_offset = segment_offset >= transfer_tag_bytes
                    ? segment_offset - transfer_tag_bytes : 0u;
                const uint32_t source_base = inline_payload
                    ? ((segment.tag_address & 0x7FFFFFFFu) + 16u)
                    : segment.data_address;
                const uint32_t source_address = source_base +
                    static_cast<uint32_t>(payload_offset);
                openrac::log::info(
                    "native VIF1 input source qword={} stream_offset={} segment_tag={:#010x} segment_id={} segment_data={:#010x} source_address={:#010x} scratchpad={}",
                    input.destination_qword, input.stream_offset, segment.tag_address,
                    segment.id, segment.data_address, source_address,
                    (segment.tag_address & 0x80000000u) != 0 ? 1u : 0u);
                break;
            }
        }
    }
    const uint32_t status = load_mmio(kDmacStat);
    if (dma_ok) {
        store_mmio(kDmacStat, status | (1u << 1));
        store_mmio(kVif1Chcr, value & ~0x100u);
        openrac_guest_raise_dmac(1);
        const uint32_t transfer = g_transfer_count.fetch_add(1, std::memory_order_relaxed);
        uint32_t trace_index = 8;
        const char* trace_setting = std::getenv("OPENRAC_VIF_TRACE");
        if (trace_setting != nullptr && trace_setting[0] != '\0' && trace_setting[0] != '0') {
            const bool has_commands = std::any_of(trace.command_counts.begin(),
                                                   trace.command_counts.end(),
                                                   [](uint32_t count) { return count != 0; });
            if (has_commands || direct_bytes != 0)
                trace_index = g_traced_transfer_count.fetch_add(1,
                                                               std::memory_order_relaxed);
        }
        uint32_t trace_limit = 2;
        if (const char* setting = std::getenv("OPENRAC_VIF_TRACE_LIMIT")) {
            char* end = nullptr;
            const unsigned long parsed = std::strtoul(setting, &end, 10);
            if (end != setting && *end == '\0' && parsed <= 1024u)
                trace_limit = static_cast<uint32_t>(parsed);
        }
        if (trace_index < trace_limit) {
            openrac::log::info("native VIF1 DMA transfer={} bytes={} DIRECT_bytes={} MPG={} MSCAL={}",
                               transfer + 1, stream.size(), direct_bytes, trace.mpg_total,
                               trace.mscal_total);
            if (trace.has_direct_prefix)
                openrac::log::info("native VIF1 DIRECT prefix={:#010x},{:#010x},{:#010x},{:#010x}",
                                   trace.direct_prefix[0], trace.direct_prefix[1],
                                   trace.direct_prefix[2], trace.direct_prefix[3]);
            for (size_t i = 0; i < segments.size() && i < 256u; ++i) {
                const DmaSegment& segment = segments[i];
                openrac::log::info(
                    "native VIF1 DMA segment transfer={} index={} id={} qwc={} tag={:#010x} data={:#010x} stream_offset={} stream_size={}",
                    transfer + 1, i, segment.id, segment.qwc, segment.tag_address,
                    segment.data_address, segment.stream_offset, segment.stream_size);
            }
            for (size_t command = 0; command < trace.command_counts.size(); ++command) {
                if (trace.command_counts[command] != 0)
                    openrac::log::info("native VIF1 command transfer={} opcode={:#x} count={}",
                                       transfer + 1, command,
                                       trace.command_counts[command]);
            }
            for (size_t i = 0; i < trace.mpg_count; ++i)
                openrac::log::info("native VIF1 MPG transfer={} address={} doublewords={}",
                                   transfer + 1, trace.mpg[i].first, trace.mpg[i].second);
            for (size_t i = 0; i < trace.mscal_count; ++i)
                openrac::log::info("native VIF1 microcall transfer={} command={:#x} address={}",
                                   transfer + 1, trace.mscal[i].first, trace.mscal[i].second);
            for (size_t i = 0; i < trace.operand_count; ++i)
                openrac::log::info("native VIF1 operand transfer={} opcode={:#x} num={} immediate={:#x}",
                                   transfer + 1, trace.operands[i].command,
                                   trace.operands[i].count, trace.operands[i].immediate);
            for (size_t i = 0; i < trace.program_count; ++i) {
                const VifTrace::Program& program = trace.programs[i];
                openrac::log::info("native VIF1 microprogram transfer={} address={} instructions={}",
                                   transfer + 1, program.address, program.instruction_count);
                for (size_t opcode = 0; opcode < program.upper_opcodes.size(); ++opcode) {
                    if (program.upper_opcodes[opcode] != 0)
                        openrac::log::info("native VIF1 upper-op transfer={} address={} opcode={:#x} count={}",
                                           transfer + 1, program.address, opcode,
                                           program.upper_opcodes[opcode]);
                }
            }
        }
    } else {
        store_mmio(kDmacStat, (status & ~(1u << 1)) | (1u << 15));
        store_mmio(kVif1Chcr, value & ~0x100u);
        const uint32_t tadr = load_mmio(kVif1Chcr + 0x30u);
        const DmaAddress address{tadr & 0x7FFFFFFFu, (tadr >> 31) != 0};
        const uint8_t* tag = nullptr;
        uint64_t low = 0;
        uint64_t high = 0;
        if (guest_span(address, 16, &tag)) {
            std::memcpy(&low, tag, sizeof(low));
            std::memcpy(&high, tag + 8, sizeof(high));
        }
        openrac::log::warn("native VIF1 DMA rejected transfer: CHCR={:#010x} CTRL={:#010x} TADR={:#010x} tag={:#018x}:{:#018x}",
                           value, load_mmio(kDmacCtrl), tadr, high, low);
    }

    if (!vif_ok && !g_unsupported_notice.test_and_set(std::memory_order_relaxed)) {
        if (trace.failed_in_vu) {
            if (trace.failed_vu_pipeline == 3u) {
                openrac::log::warn(
                    "native VIF1 stream stopped at VU1 instruction budget: VIF command={:#04x} entry={:#x} pc={:#x} offset={:#x} bytes={}",
                    unsupported, trace.failed_vu_entry, trace.failed_vu_pc,
                    trace.failure_offset, stream.size());
            } else {
                openrac::log::warn(
                    "native VIF1 stream stopped in VU1: VIF command={:#04x} entry={:#x} pc={:#x} word={:#010x} paired={:#010x} offset={:#x} bytes={}",
                    unsupported, trace.failed_vu_entry, trace.failed_vu_pc,
                    trace.failed_vu_word, trace.failed_vu_paired,
                    trace.failure_offset, stream.size());
            }
        } else {
            openrac::log::warn("native VIF1 command stream is unsupported or malformed: command={:#04x} code={:#010x} offset={:#x} bytes={} cycle={:#010x} mask={:#010x} row={:#010x},{:#010x},{:#010x},{:#010x} col={:#010x},{:#010x},{:#010x},{:#010x}",
                               unsupported, trace.failure_code, trace.failure_offset,
                               stream.size(), load_mmio(kVif1Cycle), load_mmio(kVif1Mask),
                               load_mmio(kVif1Row), load_mmio(kVif1Row + 0x10u),
                               load_mmio(kVif1Row + 0x20u), load_mmio(kVif1Row + 0x30u),
                               load_mmio(kVif1Col), load_mmio(kVif1Col + 0x10u),
                               load_mmio(kVif1Col + 0x20u), load_mmio(kVif1Col + 0x30u));
        }
        const char* trace_setting = std::getenv("OPENRAC_VIF_TRACE");
        if (trace_setting != nullptr && trace_setting[0] != '\0' && trace_setting[0] != '0') {
            for (size_t offset = 0; offset + sizeof(uint32_t) <= stream.size() &&
                 offset < 0x80; offset += sizeof(uint32_t)) {
                uint32_t word = 0;
                std::memcpy(&word, stream.data() + offset, sizeof(word));
                openrac::log::warn("native VIF1 failure context offset={:#x} word={:#010x}",
                                   offset, word);
            }
            for (const DmaSegment& segment : segments) {
                const size_t end = segment.stream_offset + segment.stream_size;
                if ((trace.failure_offset >= segment.stream_offset &&
                     trace.failure_offset < end) ||
                    (segment.stream_offset <= trace.failure_offset + 32u &&
                     end + 32u >= trace.failure_offset)) {
                    openrac::log::warn(
                        "native VIF1 failure segment tag={:#010x} id={} qwc={} data={:#010x} stream_offset={:#x} bytes={}",
                        segment.tag_address, segment.id, segment.qwc,
                        segment.data_address, segment.stream_offset, segment.stream_size);
                }
            }
        }
    }
    return 1;
}

extern "C" int openrac_guest_vif1_submit_chain(uint32_t source_address,
                                                uint32_t channel_chcr) {
    if (!guest_memory_available()) return 0;
    store_mmio(kDmacCtrl, load_mmio(kDmacCtrl) | 1u);
    store_mmio(kVif1Chcr + 0x30u, source_address);
    const uint32_t chcr = (channel_chcr & 0x40u) | 0x105u;
    return openrac_guest_vif1_mmio_store32(kVif1Chcr, chcr);
}

extern "C" int openrac_guest_vif1_fifo_write(uint32_t word0, uint32_t word1,
                                              uint32_t word2, uint32_t word3) {
    if (!guest_memory_available()) return 0;
    std::vector<uint8_t> stream(16);
    const uint32_t words[4] = {word0, word1, word2, word3};
    std::memcpy(stream.data(), words, stream.size());
    size_t direct_bytes = 0;
    uint32_t unsupported = 0xFFFFFFFFu;
    VifTrace trace;
    static std::atomic<uint32_t> fifo_sequence{0x80000000u};
    trace.submission_id = fifo_sequence.fetch_add(1, std::memory_order_relaxed);
    return execute_vif_stream(stream, &direct_bytes, &unsupported, &trace, nullptr) ? 1 : 0;
}
