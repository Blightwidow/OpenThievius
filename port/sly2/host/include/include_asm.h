/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host version of include/include_asm.h of sly2-decomp. There, INCLUDE_ASM(address) at file scope stands for a function that
   is not matched yet: it leaves a marker the decompilation's own build replaces with that function's assembly. A host build
   has no such assembly, so it stands for nothing, and the function it stands for is a symbol the link does not find
   (port/tools/link_report.py lists it and can make a trap for it). C and C++. */
#ifndef INCLUDE_ASM_H
#define INCLUDE_ASM_H
#define INCLUDE_ASM(ADDRESS)
#endif
