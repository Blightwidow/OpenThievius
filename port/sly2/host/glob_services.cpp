// SPDX-License-Identifier: AGPL-3.0-or-later
// The bounding tree over a globset's globs. The globs themselves are loaded by the decompiled loaders, which build each one's packet chain.

#include "sly2.h"
#include "glob.h"
#include "globset.h"
#include "alloc.h"
#include "dma_address.h"

extern "C" {
int ReadBufferedU8(void *);
int ReadBufferedS8(void *);
int ReadBufferedS16(void *);
float ReadBufferedFloat(void *);
void ReadBufferedVector3(void *, void *);
void *AllocateZeroedFrontMemory(ALLOCREQ *request);
}

// LoadGlobsetBndTreeFromBrx (0x167870): the bounding tree over a globset's globs. The staged draft reads the globset, its records and its entries
// through retail's offsets and strides (and its nodes are retail's 0x80 bytes), so it is replaced (the staging renames the draft's copy). The nodes
// here are the host's own types, the layout RenderGlobsetTree reads (RTE in the unit InitRenderNodeStack_file).
namespace {
// one entry of a node as RenderGlobsetTree reads it (RTE in the unit InitRenderNodeStack_file): the word after the sphere is the draw distance and
// the entry's bits
struct HostBoundNode;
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
    union {
        HostBoundNode *child;
        uint32_t packet;  // the DMA address of the glob's own packet chain
    };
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
                GLOBENTRY *entry = &globset->aglobi[subglob];
                if (entry->grf & 0x1000) {  // its matrix is in the chain, which is drawn as it is
                    bound->bits.kind = 3;
                    bound->packet = sly2_host_dma_address(entry->pvDma);
                }
                bound->bits.recordKind = globset->aglob[subglob].c0;
                bound->bits.hidden = (entry->grf >> 11) & 1;
                bound->bits.glob = subglob;
                entry->pgeom = reinterpret_cast<GEOM *>(bound);  // read as a sphere in world space, and to hide the glob
            } else if (bound->bits.kind == 1) {
                bound->child = &nodes[ReadBufferedS16(stream)];
            }
        }
    }
    globset->abndnode = nodes;
}
