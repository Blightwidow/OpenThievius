// SPDX-License-Identifier: AGPL-3.0-or-later
// Host version of LoadGlobFromBrx (0x16A000, 10464 bytes), the loader of one glob of a globset (the kind the stream's record selects; the
// skinned, indexed and streamed kinds have their own loaders). Retail builds the glob's display list for the VU1 microprogram: a chain of DMA
// packets in a block it detaches, with the vertex arrays unpacked into VIF packets. A host has no VU1, and the draft in nonmatching/ keeps retail's
// 32-bit views of the globset, the glob records and the submeshes (and writes addresses into 32-bit packet words), so the port carries a
// version of its own, written from what retail's bytes do (read from the executable of the disc, 2026-12-07).
//
// What it does here: reads the glob's record from the stream exactly as retail does (so the stream stays aligned for what follows), keeps what the
// renderer will need as host data (HostGlob: per submesh the vertex count, the shader index and the flags, per subglob the position, texture
// coordinate, normal and colour arrays, the weights and the index and bit arrays), sets the flags of the glob's records that other code reads, and
// reads the per-extra geometry records the function ends with (retail's func_001699E8 and func_00169AC8, which take their pointers as ints).
// It builds no packet chain, so the fields the chain fills (the detached block's quadword counts, the object list, the saved submesh list and the
// cache registration of func_001EC740) are left as they are.

#include <cstring>
#include <unordered_map>
#include <vector>

extern "C" {
int U8Read__18CBinaryInputStream(void *);
int S8Read__18CBinaryInputStream(void *);
int U16Read__18CBinaryInputStream(void *);
int S16Read__18CBinaryInputStream(void *);
int S32Read__18CBinaryInputStream(void *);
unsigned U32Read__18CBinaryInputStream(void *);
float F32Read__18CBinaryInputStream(void *);
void ReadVector__18CBinaryInputStreamP6VECTOR(void *, void *);
void CBinaryInputStream_ReadMatrix4(void *, void *);
int CBinaryInputStream_Read_thunk(void *, int, void *);
void func_00117F90(void *, void *);
void func_00117FB0(void *, void *);
int FIsBasicDerivedFrom(void *, int);
void FilterColorRgba8_1ed278(void *);
extern int B_003DA790;
}
struct RGBA5551;
void FilterColorRgba5551_1ed1a8(RGBA5551 *);   // matched C++ in the decompilation

#include "globset.h"
#include "sw.h"
#include "so.h"
#include "alloc.h"

extern "C" SW B_003DD490;

namespace {

// The records as LoadGlobsetFromBrx (the one staged caller) lays them out on a host.
struct GlobRecord {
    unsigned char type;   // byte 0: the glob's type (retail's `type : 8`); LoadGlobsetFromBrx's own `c0`
    unsigned char count;  // byte 1: how many weight slots the glob has
    unsigned char grf;    // byte 2
    unsigned char kind;   // byte 3: the kind the stream's record names (selects the loader)
    float sMax;           // 0x4
};
struct GlobInfo {
    int field0;               // 0x0
    void *pxf;                // 0x8 (the transform the glob follows)
    unsigned char unknown[4];  // 0x10
    unsigned grf;             // 0x14
};
struct ExtraInfo {  // the per-glob values the caller keeps beside the record (retail's INFO)
    float sFog;
    int unused;
    int mode;
};

struct HostSubmesh {
    int vertexCount;
    int shaderIndex;
    int flags;
};

struct HostSubglob {
    std::vector<HostSubmesh> submeshes;
    int positionCount = 0;
    std::vector<float> positions, textureCoordinates, normals;
    std::vector<unsigned char> colors, weights, positionIndices;
    std::vector<unsigned> vertexBits;
    int weightsPerVertex = 0;
    int weightOffsets[4] = {0, 0, 0, 0};
    int weightType = 0;
};

struct HostGlob {
    std::vector<std::pair<int, int>> weights;  // (word, short) per weight slot
    std::vector<HostSubglob> subglobs;
    bool fogged = false;
    float fogRecord[8] = {};
    bool hasMap = false;
};

// retail's B_003E12D0, the word at 0x3E40 of the world (SW::field_0x3E40, whose one reader is this function)
unsigned sceneWord() {
    unsigned word;
    std::memcpy(&word, &B_003DD490.field_0x3E40, sizeof word);
    return word;
}

std::unordered_map<const void *, HostGlob> &registry() {
    static std::unordered_map<const void *, HostGlob> globs;
    return globs;
}

// the vertex map (func_0016C8E0): sets of 16-bit pairs and a byte, then the index of each set; the colours of a pair go through the 5551 filter
bool ReadVertexMap(void *stream) {
    const int setCount = U16Read__18CBinaryInputStream(stream);
    if (setCount == 0) return false;
    for (int set = 0; set < setCount; ++set) {
        const int itemCount = U16Read__18CBinaryInputStream(stream);
        for (int item = 0; item < itemCount; ++item) {
            unsigned short first = static_cast<unsigned short>(U16Read__18CBinaryInputStream(stream));
            unsigned short second = static_cast<unsigned short>(U16Read__18CBinaryInputStream(stream));
            U8Read__18CBinaryInputStream(stream);
            FilterColorRgba5551_1ed1a8(reinterpret_cast<RGBA5551 *>(&first));
            FilterColorRgba5551_1ed1a8(reinterpret_cast<RGBA5551 *>(&second));
        }
    }
    const int valueCount = U16Read__18CBinaryInputStream(stream);
    for (int value = 0; value < valueCount; ++value) S16Read__18CBinaryInputStream(stream);
    return true;
}

// the geometry record of each extra (retail's func_001699E8 loops func_00169AC8): a byte, a word when the glob has bounds, the transform's
// reference, a matrix, a word, a byte, and a vertex map
void ReadExtras(void *stream, bool hasBounds, int extraCount) {
    for (int extraIndex = 0; extraIndex < extraCount; ++extraIndex) {
        S8Read__18CBinaryInputStream(stream);
        if (hasBounds) U32Read__18CBinaryInputStream(stream);
        S16Read__18CBinaryInputStream(stream);
        alignas(16) float matrix[16];
        CBinaryInputStream_ReadMatrix4(stream, matrix);
        S32Read__18CBinaryInputStream(stream);
        S8Read__18CBinaryInputStream(stream);
        ReadVertexMap(stream);
    }
}

void ReadBytes(void *stream, int count, std::vector<unsigned char> &into) {
    into.resize(count > 0 ? count : 0);
    if (count > 0) CBinaryInputStream_Read_thunk(stream, count, into.data());
}

template <typename Element>
void ReadArray(void *stream, int count, std::vector<Element> &into) {
    into.resize(count > 0 ? count : 0);
    if (count > 0) CBinaryInputStream_Read_thunk(stream, count * static_cast<int>(sizeof(Element)), into.data());
}

}  // namespace

extern "C" const void *sly2_host_glob_data(const void *globInfo) {
    auto found = registry().find(globInfo);
    return found == registry().end() ? nullptr : &found->second;
}

extern "C" void LoadGlobFromBrx(GLOBSET *globset, GlobRecord *glob, GlobInfo *info, ExtraInfo *parameters, void *extra, int extraCount, void *stream) {
    HostGlob &data = registry()[info];
    data = HostGlob();
    glob->grf = static_cast<unsigned char>(U8Read__18CBinaryInputStream(stream));
    S16Read__18CBinaryInputStream(stream);  // the material's index in the globset's table (the host keeps no material objects yet)
    if (glob->grf & 1) info->grf |= 0x100;
    if (glob->grf & 2) info->grf |= 0x200;
    info->grf = (info->grf & 0xFFC01FFF) | ((static_cast<unsigned>(B_003DA790) & 0x1FF) << 13);
    if (!(glob->grf & 1) && FIsBasicDerivedFrom(globset->palo, 0x31) && !(glob->grf & 4) && static_cast<unsigned char>(glob->type - 7) >= 2 &&
        glob->sMax == 3.402823466e+38f && sceneWord() == 0)
        info->grf |= 0x1000;

    glob->count = static_cast<unsigned char>(U8Read__18CBinaryInputStream(stream));
    for (int slot = 0; slot < glob->count; ++slot) {
        const int word = S32Read__18CBinaryInputStream(stream);
        const int half = S16Read__18CBinaryInputStream(stream);
        data.weights.emplace_back(word, half);
    }

    const int fogIndex = S8Read__18CBinaryInputStream(stream);
    data.fogged = fogIndex != -1;
    if (data.fogged) {
        alignas(16) float scratch[8] = {};
        alignas(16) float vector[4] = {};
        func_00117F90(stream, scratch);
        func_00117FB0(stream, scratch + 4);
        ReadVector__18CBinaryInputStreamP6VECTOR(stream, vector);
        std::memcpy(data.fogRecord, scratch, sizeof scratch);
    }

    data.hasMap = ReadVertexMap(stream);

    if (glob->grf & 4) {  // the glob has an object part (retail's OBJ): its fog, matrix and counts
        S32Read__18CBinaryInputStream(stream);
        if (S8Read__18CBinaryInputStream(stream) != -1) {
            for (int value = 0; value < 4; ++value) F32Read__18CBinaryInputStream(stream);
            alignas(16) float matrix[16];
            CBinaryInputStream_ReadMatrix4(stream, matrix);
        }
        for (int value = 0; value < 3; ++value) U8Read__18CBinaryInputStream(stream);
    }

    const int subglobCount = S16Read__18CBinaryInputStream(stream);
    data.subglobs.resize(subglobCount > 0 ? subglobCount : 0);
    for (HostSubglob &subglob : data.subglobs) {
        const int meshCount = U8Read__18CBinaryInputStream(stream);
        int vertexTotal = 0;
        for (int mesh = 0; mesh < meshCount; ++mesh) {
            int words[3];
            CBinaryInputStream_Read_thunk(stream, 0xC, words);
            subglob.submeshes.push_back({words[0], words[1], words[2]});
            vertexTotal += words[0];
        }
        const int positionCount = U8Read__18CBinaryInputStream(stream);
        subglob.positionCount = positionCount;
        ReadArray(stream, positionCount * 3, subglob.positions);
        ReadArray(stream, positionCount * 2, subglob.textureCoordinates);
        ReadArray(stream, positionCount * 3, subglob.normals);
        ReadBytes(stream, positionCount * 4, subglob.colors);
        for (int color = 0; color < positionCount; ++color) FilterColorRgba8_1ed278(&subglob.colors[color * 4]);
        subglob.weightType = S8Read__18CBinaryInputStream(stream);
        if (glob->count != 0) {
            for (int slot = 0; slot < 4; ++slot) subglob.weightOffsets[slot] = U8Read__18CBinaryInputStream(stream);
            subglob.weightsPerVertex = glob->count <= 3 ? glob->count : 4;
            ReadBytes(stream, subglob.weightsPerVertex * positionCount, subglob.weights);
        }
        ReadBytes(stream, vertexTotal, subglob.positionIndices);
        const int bitBytes = ((vertexTotal + 0x1F) / 32) * 4;
        ReadArray(stream, bitBytes / 4, subglob.vertexBits);
    }

    ReadExtras(stream, extra != nullptr, extraCount);

    if (data.hasMap) globset->field_0x4C = B_003DD490.frame;  // retail: B_003E11EC, the world's frame counter (SW::frame)
    (void)parameters;
}

// LoadGlobIndexedFromBrx (0x16CF78): a glob whose vertices are indexed into a position table, one display list per pass. The record: the weight slots
// (a word and a short each), the pass count, and per pass the shader's index, the vertex and position counts, the positions, the weight offsets and
// weights (when the glob has any), the position index of each vertex and the bit array. The packet chain is not built.
extern "C" void LoadGlobIndexedFromBrx(void *globset, GlobRecord *glob, GlobInfo *info, void *parameters, void *extra, int extraCount, void *stream) {
    HostGlob &data = registry()[info];
    data = HostGlob();
    glob->count = static_cast<unsigned char>(U8Read__18CBinaryInputStream(stream));
    for (int slot = 0; slot < glob->count; ++slot) {
        const int word = S32Read__18CBinaryInputStream(stream);
        const int half = S16Read__18CBinaryInputStream(stream);
        data.weights.emplace_back(word, half);
    }
    const int passCount = S16Read__18CBinaryInputStream(stream);
    data.subglobs.resize(passCount > 0 ? passCount : 0);
    for (HostSubglob &pass : data.subglobs) {
        const int shaderIndex = U16Read__18CBinaryInputStream(stream);
        const int vertexCount = U8Read__18CBinaryInputStream(stream);
        const int positionCount = U8Read__18CBinaryInputStream(stream);
        pass.submeshes.push_back({vertexCount, shaderIndex, 0});
        pass.positionCount = positionCount;
        pass.positions.resize(positionCount * 3);
        for (int position = 0; position < positionCount; ++position) {
            alignas(16) float vector[4] = {};
            ReadVector__18CBinaryInputStreamP6VECTOR(stream, vector);
            for (int lane = 0; lane < 3; ++lane) pass.positions[position * 3 + lane] = vector[lane];
        }
        if (glob->count != 0) {
            for (int slot = 0; slot < 4; ++slot) pass.weightOffsets[slot] = U8Read__18CBinaryInputStream(stream);
            pass.weightsPerVertex = glob->count < 4 ? glob->count : 4;
            ReadBytes(stream, pass.weightsPerVertex * positionCount, pass.weights);
        }
        ReadBytes(stream, vertexCount, pass.positionIndices);
        ReadArray(stream, ((vertexCount + 31) / 32 * 4) / 4, pass.vertexBits);
    }
    ReadExtras(stream, extra != nullptr, extraCount);
    (void)globset;
    (void)parameters;
}

// CloneGlobset (0x16EA80): a cloned solid object's globset. Retail copies the glob records and the weight slots' transform records and the draw objects with
// their DMA chains, and moves each transform pointer into the clone through the object's slot 52. The host has no chains; a glob's data (the registry)
// is keyed by its entry's address, so each copied entry takes a copy of its original's, and the transform pointers are moved. The weight slots keep
// references, not pointers (the clone resolves them itself). The draw objects that retail clones when their flag 4 is set (scroll and eye animations) stay
// shared for now.
extern "C" void *PvAllocSwCopyImpl__FiPv(ALLOCREQ *request, void *source);

extern "C" void CloneGlobset(GLOBSET *globset, SO *parent, SO *base) {
    constexpr int kGlobInfoSize = sizeof(GLOBENTRY);  // the array's stride
    static_assert(sizeof(GlobInfo) <= kGlobInfoSize, "the entry view outgrew the stride");
    globset->palo = reinterpret_cast<ALO *>(parent);
    char *original = reinterpret_cast<char *>(globset->aglobi);
    ALLOCREQ request;
    request.cb = globset->cglob * kGlobInfoSize;
    request.cbAlign = 0x10;
    char *copy = static_cast<char *>(PvAllocSwCopyImpl__FiPv(&request, original));
    globset->aglobi = reinterpret_cast<GLOBENTRY *>(copy);
    for (int index = 0; index < globset->cglob; ++index) {
        GlobInfo *entry = reinterpret_cast<GlobInfo *>(copy + index * kGlobInfoSize);
        parent->Slot52(base, &entry->pxf);
        auto found = registry().find(original + index * kGlobInfoSize);
        if (found != registry().end()) {
            HostGlob data = found->second;
            registry()[entry] = data;
        }
    }
}

// LoadGlobsetBndTreeFromBrx (0x167870): the bounding tree over a globset's globs. The staged draft reads the globset, its records and its entries
// through retail's offsets and strides (and its nodes are retail's 0x80 bytes), so it is replaced (the staging renames the draft's copy). The nodes
// here are the host's own types; a glob's entry keeps nothing of its bound yet (retail stores the bound's address in the entry's last word, which the
// host uses for the glob's geometry), and a skinned glob's shared data (retail's entry word at 0x10) is not carried over.
namespace {
struct HostBound {
    float position[3];
    float radius;
    float limit;
    signed char kind;
    unsigned char count;
    unsigned char index;
    unsigned char flag;
    unsigned short subglob;
    void *shared;
};
struct HostBoundNode {
    HostBound bound[4];
};
}  // namespace

extern "C" void *PvAllocSwClearImpl__Fi(ALLOCREQ *request);

extern "C" void LoadGlobsetBndTreeFromBrx(GLOBSET *globset, void *stream) {
    const int nodeCount = S16Read__18CBinaryInputStream(stream);
    if (nodeCount == 0) return;
    ALLOCREQ request;
    request.cb = nodeCount * static_cast<int>(sizeof(HostBoundNode));
    request.cbAlign = 0x10;
    HostBoundNode *nodes = static_cast<HostBoundNode *>(PvAllocSwClearImpl__Fi(&request));
    for (int nodeIndex = 0; nodeIndex < nodeCount; ++nodeIndex) {
        HostBoundNode *node = &nodes[nodeIndex];
        for (unsigned slot = 0; slot < 4; ++slot) {
            HostBound *bound = &node->bound[slot];
            bound->kind = static_cast<signed char>(S8Read__18CBinaryInputStream(stream));
            if (bound->kind == -1) {
                for (; slot < 4; ++slot) node->bound[slot].kind = -1;
                break;
            }
            ReadVector__18CBinaryInputStreamP6VECTOR(stream, bound->position);
            bound->radius = F32Read__18CBinaryInputStream(stream);
            bound->limit = F32Read__18CBinaryInputStream(stream);
            bound->count = static_cast<unsigned char>(U8Read__18CBinaryInputStream(stream));
            if (bound->limit > 1e10f) bound->limit = 1e10f;
            if (bound->kind == 0) {
                const int subglob = S16Read__18CBinaryInputStream(stream);
                constexpr int kGlobRecordSize = 0x14;  // GLOBREC: 20 bytes, no pointers; its first byte is the glob's `c0`
                const char *record = reinterpret_cast<const char *>(globset->aglob) + subglob * kGlobRecordSize;
                const GlobInfo *entry = reinterpret_cast<const GlobInfo *>(&globset->aglobi[subglob]);
                if (entry->grf & 0x1000) bound->kind = 3;
                bound->index = static_cast<unsigned char>(record[0]);
                bound->flag = (entry->grf >> 11) & 1;
                bound->subglob = static_cast<unsigned short>(subglob);
            } else if (bound->kind == 1) {
                bound->shared = &nodes[S16Read__18CBinaryInputStream(stream)];
            }
        }
    }
    globset->abndnode = nodes;
}
