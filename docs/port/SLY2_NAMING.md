# Sly 2 names to correct

Names in sly2-decomp (pin `d4b7eecb`) that say something other than what the code does, found while working on the port. They are kept here for a
later pull request to sly2-decomp. A name goes in the table only with evidence from the code itself.

The pinned source is not renamed in place: the manifest, the edit files of `port/sly2/edits/` and the pin's figures all go by the present names.
Names in this repository's own code are corrected directly.

| Present name | Proposed name | Where | Evidence |
| --- | --- | --- | --- |
| `g_vtableBrk` | `g_vtableWater` | `src/data/new_100008_2dc070.cpp`, `src/new_100008/fun_00112160.c` | its slots hold `HandleWaterMessage`, `RemoveWater`, `UpdateWater`, `AddWaterExternalAccelerations` and `AddSoWaterAcceleration` |
| `InitBrk`, `PostBrkLoad` | `InitWater`, `PostWaterLoad` | `src/break-mat/InitBrk_file.cpp` | the initialiser and the after-load function in that same table; the rest of the file is the water's |
| `FRAGILE`, `InitFragile`, `UpdateFragile`, `RenderFragile`, `FillFragileFrames`, `PostFragileLoad`... | `TRAIL`, `InitTrail`... | `src/break/InitFragile_file.cpp` | keeps a ring of the object's last world matrices with a time and an alpha each and draws a ribbon through them; nothing breaks. Two of its functions already call the object `trail` and `ptrail` |
| `NOTICE`, `AIMSTATE` | one name, such as `GUARDAIM` | `include/goalpost.h`, `include/guard.h` | `ResolveGuardAimObjects` stores the aim objects in `STEPGUARD::afound`, `PsenseFindNotice` reads the same array as `NOTICE` and hands its pick to `SetGuardAimState` as an `AIMSTATE`; the class is GuardAim |
| `STEPGUARD::paim`, `GOALREACT::pxf` typed `XF *` | `GUARDAIM *` | `include/stepguard.h`, `include/goals.h` | they hold that same object: 0x90 is its `vecRest`, 0xA0 its `pxfA`, 0xC0 its `panimref` |
| `GOALCID_AnimB6`, `GOALCMDK_AnimB6` | `GOALCID_Patrol`, `GOALCMDK_Patrol` | `include/goals.h` | the goal's table (`D_002CCE90`) holds `GoalPatrol_*`; `GoalBrain_SetCommand` should push it as a `GOALPATROL` |
| `ATTACKTARGET` | `TGTXFM` | `src/button-cd/GoalPatrol_UpdateLookAt.cpp` | a private copy of the class 0x12 that `include/targetlist.h` declares |
| `STGSWITCH` | `BREAKABLE` | `include/stgswitch.h` | the pots and glass cases: a stage for each hit, then the explosion, the rumble and the coins |
| `RIPHUDSPOT`, `SMACK`, `CALLBACKRIP` | one name | `include/dprize.h` and the files that declare the others | three declarations of the camera-space effect a coin flies with |
| `AddBrkTouchObject`, `AddBrkTouchClass`, `RefAddBrkTouchObject`, `RefCallAddBrkTouchClass` | `Spawn_AddLink`, `Spawn_AddOid` and their options | `src/new_2271f8/PloFindSpawn_file.cpp`, `src/new_100008` | `PloFindSpawn` and `ActivateSpawn` read, on a `SPAWN`, exactly what they write; `func_002289B0` adds `OID_SPAWN_DEFAULT` |
| `BRK` | no such class | `include/brk.h` | its lists are `SPAWN`'s, its three fields at 0x180 are `WATER`'s (`InitBrk` is the water's) |
