<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Native port backfills

This directory contains port-only host implementations for game functions.
The staging adapter keeps the matching decompilation checkout read-only.
Retire a backfill when the pinned decompilation supplies an equivalent
hostable implementation and its behavior has been verified.

The active checkout pin, integration status and test requirements are in the
[native implementation plan](../../../../docs/port/NATIVE_PC_PLAN.md).
Earlier implementation notes are preserved in the
[backfill history](../../../../docs/port/history/NATIVE_BACKFILLS.md).
