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
// loads the instances that follow the glob (LoadGlobDuplicatesFromBrx, below, which every kind's loader ends with).
// It builds no packet chain, so the fields the chain fills (the detached block's quadword counts, the object list, the saved submesh list and the
// cache registration of RelocateUnpackEntries) are left as they are.

#include <cstddef>
#include <cstring>
#include <memory>
#include <unordered_map>
#include <vector>

extern "C" {
int ReadBufferedU8(void *);
int ReadBufferedS8(void *);
int ReadBufferedU16(void *);
int ReadBufferedS16(void *);
int ReadBufferedS32(void *);
unsigned ReadBufferedU32(void *);
float ReadBufferedFloat(void *);
void ReadBufferedVector3(void *, void *);
void ReadBufferedMatrix4(void *, void *);
int ReadBufferedStreamBytes(void *, int, void *);
void ReadBufferedQuadratic(void *, void *);
void ReadBufferedRange(void *, void *);
int FIsBasicDerivedFrom(void *, int);
void FilterColorRgba8_1ed278(void *);
extern int g_cslent;
}
struct RGBA5551;
extern "C" void FilterColorRgba5551_1ed1a8(RGBA5551 *);   // matched C++ in the decompilation

#include "sly2.h"
#include "glob.h"
#include "globset.h"
#include "sw.h"
#include "so.h"
#include "alloc.h"

extern "C" SW g_sw;
extern "C" void *AllocateZeroedFrontMemory(ALLOCREQ *request);
extern "C" void *PvAllocSwImpl__Fi(ALLOCREQ *request);
extern "C" void *PvAllocSwCopyImpl__FiPv(ALLOCREQ *request, void *source);

namespace {

// The entries are GLOBENTRY, the type everything outside the loaders reads them by; the loaders' own view (GLOBINFO) must agree with it on a host.
static_assert(sizeof(GLOBINFO) == sizeof(GLOBENTRY) && offsetof(GLOBINFO, pxf) == offsetof(GLOBENTRY, pxf) &&
                  offsetof(GLOBINFO, dma) == offsetof(GLOBENTRY, pvDma) && offsetof(GLOBINFO, aweight) == offsetof(GLOBENTRY, aweight),
              "the loaders' view of a glob's entry differs from GLOBENTRY");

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
    std::vector<HostSubglob> subglobs;
    bool fogged = false;
    float fogRecord[8] = {};
    bool hasMap = false;
};

// retail's B_003E12D0, the word at 0x3E40 of the world (SW::field_0x3E40, whose one reader is this function)
unsigned sceneWord() {
    unsigned word;
    std::memcpy(&word, &g_sw.field_0x3E40, sizeof word);
    return word;
}

// by the address of a glob's entry; an instance and a clone share the data of the glob they repeat
std::unordered_map<const void *, std::shared_ptr<HostGlob>> &registry() {
    static std::unordered_map<const void *, std::shared_ptr<HostGlob>> globs;
    return globs;
}

HostGlob &newData(const GLOBENTRY *entry) {
    std::shared_ptr<HostGlob> data = std::make_shared<HostGlob>();
    registry()[entry] = data;
    return *data;
}

void shareData(const GLOBENTRY *from, const GLOBENTRY *to) {
    auto found = registry().find(from);
    if (found == registry().end()) return;
    std::shared_ptr<HostGlob> data = found->second;
    registry()[to] = data;
}

// the weight slots: a word (the oid of the object BindGlobset looks for) and a short (the reference of its transform) each
void ReadWeights(void *stream, GLOBREC *glob, GLOBENTRY *entry) {
    glob->cweight = static_cast<s8>(ReadBufferedU8(stream));
    ALLOCREQ request;
    request.cb = glob->cweight * static_cast<int>(sizeof(GLOBWEIGHT));
    request.cbAlign = 0x10;
    entry->aweight = static_cast<GLOBWEIGHT *>(AllocateZeroedFrontMemory(&request));
    for (int slot = 0; slot < glob->cweight; ++slot) {
        entry->aweight[slot].oid = ReadBufferedS32(stream);
        entry->aweight[slot].ref = ReadBufferedS16(stream);
    }
}

// the vertex map (func_0016C8E0): sets of 16-bit pairs and a byte, then the index of each set; the colours of a pair go through the 5551 filter
bool ReadVertexMap(void *stream) {
    const int setCount = ReadBufferedU16(stream);
    if (setCount == 0) return false;
    for (int set = 0; set < setCount; ++set) {
        const int itemCount = ReadBufferedU16(stream);
        for (int item = 0; item < itemCount; ++item) {
            unsigned short first = static_cast<unsigned short>(ReadBufferedU16(stream));
            unsigned short second = static_cast<unsigned short>(ReadBufferedU16(stream));
            ReadBufferedU8(stream);
            FilterColorRgba5551_1ed1a8(reinterpret_cast<RGBA5551 *>(&first));
            FilterColorRgba5551_1ed1a8(reinterpret_cast<RGBA5551 *>(&second));
        }
    }
    const int valueCount = ReadBufferedU16(stream);
    for (int value = 0; value < valueCount; ++value) ReadBufferedS16(stream);
    return true;
}

void ReadBytes(void *stream, int count, std::vector<unsigned char> &into) {
    into.resize(count > 0 ? count : 0);
    if (count > 0) ReadBufferedStreamBytes(stream, count, into.data());
}

template <typename Element>
void ReadArray(void *stream, int count, std::vector<Element> &into) {
    into.resize(count > 0 ? count : 0);
    if (count > 0) ReadBufferedStreamBytes(stream, count * static_cast<int>(sizeof(Element)), into.data());
}

}  // namespace

extern "C" const void *sly2_host_glob_data(const void *globInfo) {
    auto found = registry().find(globInfo);
    return found == registry().end() ? nullptr : found->second.get();
}

// LoadGlobDuplicatesFromBrx (0x1699E8) and the function it loops, LoadGlobDuplicateFromBrx: the instances of a glob, which follow it in the globset's arrays. Each repeats the
// glob's record, entry and bound with a transform, a matrix, an oid and a visibility of its own. Retail also gives an instance its own copy of the
// packet chain, with the matrix (when flag 0x1000 puts it there) and the colours of the instance's vertex map; the loaders whose chains these are
// (LoadGlobFromBrx) build none on a host, so the matrix is always the entry's own and the map is only read. The last three arguments before the
// stream describe those colours' places in the chain.
extern "C" void LoadGlobDuplicatesFromBrx(GLOBSET *globset, GLOBREC *glob, GLOBENTRY *entry, SUBGLOB *bound, int instanceCount, int, int *, void *, void *stream) {
    for (int instance = 1; instance <= instanceCount; ++instance) {
        GLOBENTRY *own = &entry[instance];
        ReadBufferedS8(stream);
        glob[instance] = *glob;
        *own = *entry;
        if (bound != nullptr) {
            bound[instance] = *bound;
            bound[instance].field_0x14 = ReadBufferedU32(stream);
        }
        own->pxf = static_cast<XF *>(reinterpret_cast<SO *>(globset->palo)->PxfFromRef(ReadBufferedS16(stream)));
        ALLOCREQ request;
        request.cb = sizeof(MATRIX4);
        request.cbAlign = 0x10;
        own->pmat = static_cast<MATRIX4 *>(PvAllocSwImpl__Fi(&request));
        ReadBufferedMatrix4(stream, own->pmat);
        own->oid = ReadBufferedS32(stream);
        own->grf = (own->grf & ~0x800) | ((ReadBufferedS8(stream) & 1) << 11);
        ReadVertexMap(stream);
        shareData(entry, own);
    }
}

extern "C" void LoadGlobFromBrx(GLOBSET *globset, GLOBREC *glob, GLOBENTRY *info, ExtraInfo *parameters, SUBGLOB *bound, int instanceCount, void *stream) {
    HostGlob &data = newData(info);
    glob->grf = static_cast<s8>(ReadBufferedU8(stream));
    ReadBufferedS16(stream);  // the material's index in the globset's table (the host keeps no material objects yet)
    if (glob->grf & 1) info->grf |= 0x100;
    if (glob->grf & 2) info->grf |= 0x200;
    info->grf = (info->grf & 0xFFC01FFF) | ((static_cast<unsigned>(g_cslent) & 0x1FF) << 13);
    if (!(glob->grf & 1) && FIsBasicDerivedFrom(globset->palo, 0x31) && !(glob->grf & 4) && static_cast<unsigned char>(glob->c0 - 7) >= 2 &&
        glob->f4 == 3.402823466e+38f && sceneWord() == 0)
        info->grf |= 0x1000;

    ReadWeights(stream, glob, info);

    const int fogIndex = ReadBufferedS8(stream);
    data.fogged = fogIndex != -1;
    if (data.fogged) {
        alignas(16) float scratch[8] = {};
        alignas(16) float vector[4] = {};
        ReadBufferedQuadratic(stream, scratch);
        ReadBufferedRange(stream, scratch + 4);
        ReadBufferedVector3(stream, vector);
        std::memcpy(data.fogRecord, scratch, sizeof scratch);
    }

    data.hasMap = ReadVertexMap(stream);

    if (glob->grf & 4) {  // the glob has an object part (retail's OBJ): its fog, matrix and counts
        ReadBufferedS32(stream);
        if (ReadBufferedS8(stream) != -1) {
            for (int value = 0; value < 4; ++value) ReadBufferedFloat(stream);
            alignas(16) float matrix[16];
            ReadBufferedMatrix4(stream, matrix);
        }
        for (int value = 0; value < 3; ++value) ReadBufferedU8(stream);
    }

    const int subglobCount = ReadBufferedS16(stream);
    data.subglobs.resize(subglobCount > 0 ? subglobCount : 0);
    for (HostSubglob &subglob : data.subglobs) {
        const int meshCount = ReadBufferedU8(stream);
        int vertexTotal = 0;
        for (int mesh = 0; mesh < meshCount; ++mesh) {
            int words[3];
            ReadBufferedStreamBytes(stream, 0xC, words);
            subglob.submeshes.push_back({words[0], words[1], words[2]});
            vertexTotal += words[0];
        }
        const int positionCount = ReadBufferedU8(stream);
        subglob.positionCount = positionCount;
        ReadArray(stream, positionCount * 3, subglob.positions);
        ReadArray(stream, positionCount * 2, subglob.textureCoordinates);
        ReadArray(stream, positionCount * 3, subglob.normals);
        ReadBytes(stream, positionCount * 4, subglob.colors);
        for (int color = 0; color < positionCount; ++color) FilterColorRgba8_1ed278(&subglob.colors[color * 4]);
        subglob.weightType = ReadBufferedS8(stream);
        if (glob->cweight != 0) {
            for (int slot = 0; slot < 4; ++slot) subglob.weightOffsets[slot] = ReadBufferedU8(stream);
            subglob.weightsPerVertex = glob->cweight <= 3 ? glob->cweight : 4;
            ReadBytes(stream, subglob.weightsPerVertex * positionCount, subglob.weights);
        }
        ReadBytes(stream, vertexTotal, subglob.positionIndices);
        const int bitBytes = ((vertexTotal + 0x1F) / 32) * 4;
        ReadArray(stream, bitBytes / 4, subglob.vertexBits);
    }

    LoadGlobDuplicatesFromBrx(globset, glob, info, bound, instanceCount, 0, nullptr, nullptr, stream);

    if (data.hasMap) globset->field_0x4C = g_sw.frame;  // retail: B_003E11EC, the world's frame counter (SW::frame)
    (void)parameters;
}

// LoadGlobIndexedFromBrx (0x16CF78): a glob whose vertices are indexed into a position table, one display list per pass. The record: the weight slots
// (a word and a short each), the pass count, and per pass the shader's index, the vertex and position counts, the positions, the weight offsets and
// weights (when the glob has any), the position index of each vertex and the bit array. The packet chain is not built.
extern "C" void LoadGlobIndexedFromBrx(GLOBSET *globset, GLOBREC *glob, GLOBENTRY *info, void *parameters, SUBGLOB *bound, int instanceCount, void *stream) {
    HostGlob &data = newData(info);
    ReadWeights(stream, glob, info);
    const int passCount = ReadBufferedS16(stream);
    data.subglobs.resize(passCount > 0 ? passCount : 0);
    for (HostSubglob &pass : data.subglobs) {
        const int shaderIndex = ReadBufferedU16(stream);
        const int vertexCount = ReadBufferedU8(stream);
        const int positionCount = ReadBufferedU8(stream);
        pass.submeshes.push_back({vertexCount, shaderIndex, 0});
        pass.positionCount = positionCount;
        pass.positions.resize(positionCount * 3);
        for (int position = 0; position < positionCount; ++position) {
            alignas(16) float vector[4] = {};
            ReadBufferedVector3(stream, vector);
            for (int lane = 0; lane < 3; ++lane) pass.positions[position * 3 + lane] = vector[lane];
        }
        if (glob->cweight != 0) {
            for (int slot = 0; slot < 4; ++slot) pass.weightOffsets[slot] = ReadBufferedU8(stream);
            pass.weightsPerVertex = glob->cweight < 4 ? glob->cweight : 4;
            ReadBytes(stream, pass.weightsPerVertex * positionCount, pass.weights);
        }
        ReadBytes(stream, vertexCount, pass.positionIndices);
        ReadArray(stream, ((vertexCount + 31) / 32 * 4) / 4, pass.vertexBits);
    }
    LoadGlobDuplicatesFromBrx(globset, glob, info, bound, instanceCount, 0, nullptr, nullptr, stream);
    (void)parameters;
}

// CloneGlobset (0x16EA80): a cloned solid object's globset. Retail copies the glob records and the weight slots' transform records and the draw objects with
// their DMA chains, and moves each transform pointer into the clone through the object's slot 52. The chains stay shared on a host; a glob's data (the
// registry) is keyed by its entry's address, so each copied entry shares its original's. The draw objects that retail clones when their flag 4 is set (scroll and eye animations) stay
// shared for now.
extern "C" void CloneGlobset(GLOBSET *globset, SO *parent, SO *base) {
    globset->palo = reinterpret_cast<ALO *>(parent);
    const GLOBENTRY *original = globset->aglobi;
    ALLOCREQ request;
    request.cb = globset->cglob * static_cast<int>(sizeof(GLOBENTRY));
    request.cbAlign = 0x10;
    globset->aglobi = static_cast<GLOBENTRY *>(PvAllocSwCopyImpl__FiPv(&request, globset->aglobi));
    for (int index = 0; index < globset->cglob; ++index) {
        GLOBENTRY *entry = &globset->aglobi[index];
        const int weightCount = globset->aglob[index].cweight;
        parent->Slot52(base, &entry->pxf);
        request.cb = weightCount * static_cast<int>(sizeof(GLOBWEIGHT));
        request.cbAlign = 0x10;
        entry->aweight = static_cast<GLOBWEIGHT *>(PvAllocSwCopyImpl__FiPv(&request, entry->aweight));
        for (int slot = 0; slot < weightCount; ++slot) parent->Slot52(base, &entry->aweight[slot].pxf);
        shareData(&original[index], entry);
    }
}

// LoadGlobsetBndTreeFromBrx (0x167870): the bounding tree over a globset's globs. The staged draft reads the globset, its records and its entries
// through retail's offsets and strides (and its nodes are retail's 0x80 bytes), so it is replaced (the staging renames the draft's copy). The nodes
// here are the host's own types; a glob's entry keeps nothing of its bound yet (retail stores the bound's address in the entry's last word, which the
// host uses for the glob's geometry), and a skinned glob's shared data (retail's entry word at 0x10) is not carried over.
namespace {
// one entry of a node as RenderGlobsetTree reads it (RTE in the unit InitRenderNodeStack_file): the word after the sphere is the draw distance and
// the entry's bits
struct HostBound {
    float position[3];
    float radius;
    union {
        float limit;
        struct {
            unsigned long long low : 32;
            signed long long kind : 4;
            signed long long passes : 8;
            signed long long recordKind : 6;
            unsigned long long hidden : 1;
            unsigned long long glob : 13;
        } bits;
    };
    void *child;
    void *next;
};
struct HostBoundNode {
    HostBound bound[4];
};
}  // namespace

extern "C" void LoadGlobsetBndTreeFromBrx(GLOBSET *globset, void *stream) {
    const int nodeCount = ReadBufferedS16(stream);
    if (nodeCount == 0) return;
    ALLOCREQ request;
    request.cb = nodeCount * static_cast<int>(sizeof(HostBoundNode));
    request.cbAlign = 0x10;
    HostBoundNode *nodes = static_cast<HostBoundNode *>(AllocateZeroedFrontMemory(&request));
    for (int nodeIndex = 0; nodeIndex < nodeCount; ++nodeIndex) {
        HostBoundNode *node = &nodes[nodeIndex];
        for (unsigned slot = 0; slot < 4; ++slot) {
            HostBound *bound = &node->bound[slot];
            bound->bits.kind = ReadBufferedS8(stream);
            if (bound->bits.kind == -1) {
                for (; slot < 4; ++slot) node->bound[slot].bits.kind = -1;
                break;
            }
            ReadBufferedVector3(stream, bound->position);
            bound->radius = ReadBufferedFloat(stream);
            bound->limit = ReadBufferedFloat(stream);
            bound->bits.passes = ReadBufferedU8(stream);
            if (bound->limit > 1e10f) bound->limit = 1e10f;
            if (bound->bits.kind == 0) {
                const int subglob = ReadBufferedS16(stream);
                const GLOBENTRY *entry = &globset->aglobi[subglob];
                if (entry->grf & 0x1000) bound->bits.kind = 3;
                bound->bits.recordKind = globset->aglob[subglob].c0;
                bound->bits.hidden = (entry->grf >> 11) & 1;
                bound->bits.glob = subglob;
            } else if (bound->bits.kind == 1) {
                bound->child = &nodes[ReadBufferedS16(stream)];
            }
        }
    }
    globset->abndnode = nodes;
}
