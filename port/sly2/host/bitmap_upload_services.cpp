// SPDX-License-Identifier: AGPL-3.0-or-later
// PqwVifsBitmapUpload (called by LoadShadersFromBrx): retail turns the level's palettes and bitmaps into GS packets (GIFS/VIFS/DMAS records) and returns
// the DMA chain that uploads them to the console's GS memory, which the shader load keeps (up to 16 of them) and the frame replays. A host has no GS
// memory to upload to: it draws from the bitmaps and palettes themselves, so there is no chain, and the shader load's null result is its "nothing to keep".

extern "C" void *PqwVifsBitmapUpload__Fi(void *control, int group) {
    (void)control;
    (void)group;
    return nullptr;
}
