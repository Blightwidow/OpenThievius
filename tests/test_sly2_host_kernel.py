# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the host EE kernel services (port/sly2/host/kernel.cpp). Each scenario runs in its own process."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"

PROGRAM = r"""
#include <stdio.h>
#include <string.h>
#include <atomic>
#include <chrono>
#include <thread>
#include "kernel.h"
#include "sdk_services.h"
#include "backfills.h"

// the game's own functions backfills.cpp calls, which this program does not link
// the staged units define the stack frame constructor and destructor the backfills call
extern "C" void CStackFrame_Construct(void*) {}
extern "C" void CStackFrame_Destructor(void*, int) {}
extern "C" float RadNormalize__Ff(float angle) { return angle; }
struct MATRIX3Q { __int128 row[3]; };
extern "C" MATRIX3Q LoadRotateMatrixRadByValue(__int128, float) { return {}; }

unsigned char g_2dded0[0x60];
static int init_clock_calls;
extern "C" void InitClock(int *clock) {
    float f[0x60 / 4];
    memcpy(f, g_2dded0, sizeof f);
    printf("InitClock called with the clock %d: rate %.1f copy %.1f factors %.1f %.1f\n", (void *)clock == (void *)g_2dded0,
           f[2], f[3], f[6], f[14]);
    ++init_clock_calls;
}

static int semaphore;
static int other_semaphore;

static void Say(const char *text) { printf("%s\n", text); fflush(stdout); }

static int Make(void (*entry)(void *), int priority) {
    Sly2HostThreadParam parameters = {0, (void *)entry, 0, 0x1000, 0, priority};
    return CreateThread(&parameters);
}
static int MakeSemaphore(int initial, int maximum) {
    Sly2HostSemaParam parameters = {0, maximum, initial};
    return CreateSema(&parameters);
}

static int done;

static void DelayThenSay(void *argument) { func_00235518(5000); Say((const char *)argument); SignalSema(done); }

static void Report(void *argument) { Say((const char *)argument); }
static void ReportThenFinish(void *argument) { Say((const char *)argument); SignalSema(done); }
static void WaitThenSay(void *argument) { WaitSema(semaphore); Say((const char *)argument); }
static void SleepThenSay(void *argument) { SleepThread(); Say((const char *)argument); }
static void SayTwiceWithRotate(void *argument) {
    Say((const char *)argument);
    RotateThreadReadyQueue(20);
    Say((const char *)argument);
    SignalSema(done);
}
static void ExitingThread(void *argument) { Say((const char *)argument); ExitThread(); Say("not reached"); }
static int Handler(int cause) { printf("handler %d\n", cause); iSignalSema(semaphore); return 1; }
// One round: main makes the partner ready and waits; the partner, which runs first, lets the device raise its interrupt and
// blocks. The interrupt can then arrive between main getting the processor back and main blocking.
static std::atomic<int> raise_now{0};
static int SignalOther(int) { iSignalSema(other_semaphore); return 1; }
static void Partner(void *) {
    for (;;) { WaitSema(semaphore); raise_now.store(1); }
}
static void Device() {
    for (;;) {
        while (raise_now.exchange(0) == 0) { }
        sly2_host_raise_intc(5);
    }
}
static int DisableWhileAnotherIsRaised(int) {
    int was_enabled = func_00239450();
    std::thread([] { sly2_host_raise_intc(5); }).join();
    Say("raised with interrupts disabled");
    if (was_enabled) func_002394A0();
    return 1;
}
static void SignalAfter(void *argument) { Say((const char *)argument); SignalSema(semaphore); Say("signalled"); }

int main(int argc, char **argv) {
    const char *scenario = argc > 1 ? argv[1] : "";
    sly2_host_adopt_main_thread(20);
    if (!strcmp(scenario, "rotation")) {
        // a quarter turn about z takes x to y and y to -x
        const float sine[4] = {1.0f}, cosine[4] = {0.0f}, axis[4] = {0.0f, 0.0f, 1.0f, 0.0f};
        __int128 lanes[3];
        memcpy(&lanes[0], sine, 16);
        memcpy(&lanes[1], cosine, 16);
        memcpy(&lanes[2], axis, 16);
        const MATRIX3Q rotation = LoadRotateMatrixSinCos(lanes[0], lanes[1], lanes[2]);
        float rows[3][4];
        memcpy(rows, &rotation, sizeof rows);
        for (const auto &row : rows) printf("%g %g %g %g\n", row[0] + 0.0f, row[1] + 0.0f, row[2] + 0.0f, row[3]);
    } else if (!strcmp(scenario, "start_preempts")) {
        int thread = Make(Report, 10);
        Say("before");
        StartThread(thread, (void *)"higher priority ran");
        Say("after");
    } else if (!strcmp(scenario, "lower_priority_waits")) {
        done = MakeSemaphore(0, 4);
        int thread = Make(ReportThenFinish, 30);
        StartThread(thread, (void *)"lower priority ran");
        Say("main continues");
        WaitSema(done);
    } else if (!strcmp(scenario, "semaphore_handoff")) {
        semaphore = MakeSemaphore(0, 4);
        int thread = Make(WaitThenSay, 10);
        StartThread(thread, (void *)"woken");
        Say("signalling");
        SignalSema(semaphore);
        Say("signalled");
    } else if (!strcmp(scenario, "fifo_waiters")) {
        semaphore = MakeSemaphore(0, 4);
        StartThread(Make(WaitThenSay, 10), (void *)"first");
        StartThread(Make(WaitThenSay, 10), (void *)"second");
        StartThread(Make(WaitThenSay, 10), (void *)"third");
        SignalSema(semaphore);
        SignalSema(semaphore);
        SignalSema(semaphore);
    } else if (!strcmp(scenario, "poll")) {
        semaphore = MakeSemaphore(1, 4);
        int first = PollSema(semaphore);
        int second = PollSema(semaphore);
        printf("poll %d %d\n", first == semaphore, second < 0);
    } else if (!strcmp(scenario, "overflow")) {
        semaphore = MakeSemaphore(1, 1);
        printf("overflow %d\n", SignalSema(semaphore) < 0);
    } else if (!strcmp(scenario, "wakeup_before_sleep")) {
        WakeupThread(GetThreadId());
        SleepThread();
        Say("did not block");
    } else if (!strcmp(scenario, "sleep_wakeup")) {
        int thread = Make(SleepThenSay, 10);
        StartThread(thread, (void *)"awake");
        Say("waking");
        WakeupThread(thread);
        Say("woke");
    } else if (!strcmp(scenario, "rotate_yields")) {
        done = MakeSemaphore(0, 4);
        int thread = Make(SayTwiceWithRotate, 20);
        StartThread(thread, (void *)"peer");
        Say("main 1");
        RotateThreadReadyQueue(20);
        Say("main 2");
        WaitSema(done);
    } else if (!strcmp(scenario, "change_priority_preempts")) {
        int thread = Make(Report, 30);
        StartThread(thread, (void *)"raised thread ran");
        Say("before");
        printf("old %d\n", ChangeThreadPriority(thread, 5));
        Say("after");
    } else if (!strcmp(scenario, "thread_exit")) {
        int thread = Make(ExitingThread, 10);
        StartThread(thread, (void *)"exiting");
        Say("back in main");
        printf("delete %d\n", DeleteThread(thread));
    } else if (!strcmp(scenario, "entry_returns")) {
        int thread = Make(Report, 10);
        StartThread(thread, (void *)"ran and returned");
        printf("restart %d\n", StartThread(thread, (void *)"ran again") == 0);
    } else if (!strcmp(scenario, "terminate_waiter")) {
        semaphore = MakeSemaphore(0, 4);
        int thread = Make(WaitThenSay, 10);
        StartThread(thread, (void *)"must not run");
        printf("terminate %d\n", TerminateThread(thread));
        SignalSema(semaphore);
        PollSema(semaphore);
        Say("signal was not taken by the terminated thread");
    } else if (!strcmp(scenario, "interrupt")) {
        semaphore = MakeSemaphore(0, 4);
        int thread = Make(WaitThenSay, 10);
        StartThread(thread, (void *)"woken by the interrupt");
        printf("handler id %d\n", AddIntcHandler(5, Handler, 0) > 0);
        sly2_host_raise_intc(5);
        Say("not enabled, so nothing ran");
        EnableIntc(5);
        sly2_host_raise_intc(5);
        Say("after the interrupt");
    } else if (!strcmp(scenario, "remove_handler")) {
        semaphore = MakeSemaphore(0, 4);
        int id = AddIntcHandler(7, Handler, 0);
        EnableIntc(7);
        printf("remove %d\n", RemoveIntcHandler(7, id));
        sly2_host_raise_intc(7);
        Say("nothing ran");
    } else if (!strcmp(scenario, "dmac")) {
        semaphore = MakeSemaphore(0, 4);
        AddDmacHandler(2, Handler, 0);
        EnableDmac(2);
        sly2_host_raise_dmac(2);
        printf("poll %d\n", PollSema(semaphore) == semaphore);
    } else if (!strcmp(scenario, "signal_then_run")) {
        semaphore = MakeSemaphore(0, 4);
        int thread = Make(SignalAfter, 30);
        StartThread(thread, (void *)"low thread starts");
        Say("main waits");
        WaitSema(semaphore);
        Say("main got it");
    } else if (!strcmp(scenario, "delete_sema_releases_waiter")) {
        semaphore = MakeSemaphore(0, 4);
        StartThread(Make(WaitThenSay, 10), (void *)"waiter released");
        printf("delete %d\n", DeleteSema(semaphore));
    } else if (!strcmp(scenario, "critical_section")) {
        semaphore = MakeSemaphore(0, 4);
        AddIntcHandler(5, Handler, 0);
        EnableIntc(5);
        int outer = func_00239450();
        int inner = func_00239450();
        printf("outer %d inner %d\n", outer, inner);
        sly2_host_raise_intc(5);
        Say("raised while disabled");
        if (inner) func_002394A0();
        Say("inner restore skipped");
        int before = func_002394A0();
        printf("enable returned %d\n", before);
    } else if (!strcmp(scenario, "interrupt_as_the_last_thread_blocks")) {
        semaphore = MakeSemaphore(0, 1);
        other_semaphore = MakeSemaphore(0, 1);
        AddIntcHandler(5, SignalOther, 0);
        EnableIntc(5);
        StartThread(Make(Partner, 10), nullptr);
        std::thread(Device).detach();
        for (int round = 0; round < 50000; ++round) {
            iSignalSema(semaphore);     // no switch yet: the partner runs from inside the wait below
            WaitSema(other_semaphore);
        }
        Say("every interrupt arrived");
        _Exit(0);  // the partner and the device never end
    } else if (!strcmp(scenario, "interrupt_during_an_idle_handler")) {
        other_semaphore = MakeSemaphore(0, 1);
        AddIntcHandler(5, SignalOther, 0);
        AddIntcHandler(6, DisableWhileAnotherIsRaised, 0);
        EnableIntc(5);
        EnableIntc(6);
        std::thread([] {
            std::this_thread::sleep_for(std::chrono::milliseconds(100));  // main waits by then
            sly2_host_raise_intc(6);
        }).detach();
        WaitSema(other_semaphore);
        Say("main woke");
    } else if (!strcmp(scenario, "enable_when_enabled")) {
        printf("enable returned %d\n", func_002394A0());
    } else if (!strcmp(scenario, "critical_section_preempts_on_enable")) {
        semaphore = MakeSemaphore(0, 4);
        AddIntcHandler(5, Handler, 0);
        EnableIntc(5);
        StartThread(Make(WaitThenSay, 10), (void *)"woken once interrupts were enabled");
        func_00239450();
        sly2_host_raise_intc(5);
        Say("disabled, handler pending");
        func_002394A0();
        Say("after enable");
    } else if (!strcmp(scenario, "delay")) {
        done = MakeSemaphore(0, 4);
        StartThread(Make(ReportThenFinish, 30), (void *)"worker ran during the delay");
        uint64_t before = sly2_host_count_register();
        int result = func_00235518(20000);
        uint64_t elapsed = sly2_host_count_register() - before;
        printf("delay returned %d, waited at least 20 ms %d\n", result, elapsed >= 20ull * 294912ull);
    } else if (!strcmp(scenario, "delay_wakes_a_higher_priority_thread_when_all_wait")) {
        done = MakeSemaphore(0, 4);
        StartThread(Make(DelayThenSay, 10), (void *)"short delay over");
        Say("main waits");
        WaitSema(done);
        Say("main resumed");
    } else if (!strcmp(scenario, "delay_with_interrupts_off")) {
        func_00239450();
        printf("result %08x\n", (unsigned)func_00235518(1000));
    } else if (!strcmp(scenario, "wrappers_disable_what_they_name")) {
        semaphore = MakeSemaphore(0, 4);
        AddIntcHandler(5, Handler, 0);
        EnableIntc(5);
        sly2_host_raise_intc(5);
        printf("disable returned %d\n", func_00235110(5));
        sly2_host_raise_intc(5);
        Say("nothing after DisableIntc");
        AddDmacHandler(3, Handler, 0);
        EnableDmac(3);
        func_002351E0(3);
        sly2_host_raise_dmac(3);
        Say("nothing after DisableDmac");
        printf("interrupts were on again %d\n", func_002394A0());
    } else if (!strcmp(scenario, "kernel_and_cache_routines_do_nothing")) {
        char buffer[256];
        func_00234F48(buffer, buffer + 64);
        func_00235078(buffer, buffer + 64);
        func_00234EA0(buffer, buffer + 64);
        func_0023B170(buffer, sizeof buffer);
        func_00239728(0x80074000u, buffer, 0x40);
        func_00239910(0x80076000u, buffer, 0x40);
        func_0023B228(0x80075000u, buffer, 0x40);
        func_0023B3A8();
        func_00239A40(0xB0001000u, 1);
        Say("returned");
    } else if (!strcmp(scenario, "sif_without_an_iop")) {
        char transfer[16] = {0};
        printf("set_dma %u\n", sceSifSetDma(transfer, 1));
        printf("dma_stat %d\n", sceSifDmaStat(5));
        printf("register 4 starts at %d\n", sceSifGetReg(4));
        sceSifSetReg(4, 0x40000);
        sceSifSetReg((int)0x80000000, 9);
        printf("register 4 now %x, software register %d\n", sceSifGetReg(4), sceSifGetReg((int)0x80000000));
        sceSifStopDma();
    } else if (!strcmp(scenario, "osd_makes_patch_check_say_no_patch")) {
        unsigned original, patched;
        GetOsdConfigParam(&original);
        patched = (original & 0xFFFF1FFFu) | 0x2000u;
        SetOsdConfigParam(&patched);
        GetOsdConfigParam(&patched);
        SetOsdConfigParam(&original);
        printf("patch needed %d\n", ((patched >> 13) & 7) == 0);
        sly2_host_set_osd_language(7);
        unsigned config;
        GetOsdConfigParam(&config);
        printf("language %u revision %u set %d\n", (config >> 16) & 0x1F, (config >> 13) & 7, sly2_host_osd_language());
    } else if (!strcmp(scenario, "gs_registers")) {
        printf("imr %x\n", GsGetIMR());
        printf("previous %x\n", (unsigned)GsPutIMR(0x100));
        printf("imr now %x\n", GsGetIMR());
        Sly2HostGsCrt before = sly2_host_gs_crt();
        SetGsCrt(1, 2, 3);
        Sly2HostGsCrt after = sly2_host_gs_crt();
        printf("crt %d -> %d %d %d %d\n", before.valid, after.valid, after.interlace, after.mode, after.frame);
    } else if (!strcmp(scenario, "refer_sema_status")) {
        semaphore = MakeSemaphore(0, 4);
        StartThread(Make(WaitThenSay, 10), (void *)"waiter");
        int status[6] = {-1, -1, -1, -1, -1, -1};
        printf("refer %d\n", ReferSemaStatus(semaphore, status) == semaphore);
        printf("count %d max %d initial %d waiting %d\n", status[0], status[1], status[2], status[3]);
        other_semaphore = MakeSemaphore(2, 5);
        PollSema(other_semaphore);
        ReferSemaStatus(other_semaphore, status);
        printf("count %d max %d initial %d waiting %d\n", status[0], status[1], status[2], status[3]);
    } else if (!strcmp(scenario, "kernel_patching_calls_do_nothing")) {
        RFU116_SetSyscall(1, 2);
        RFU116_SetSyscall_2(1, 2);
        RFU116_SetSyscall_3(1, 2);
        RFU116_SetSyscall_4(1, 2);
        _InitTLB();
        printf("handlers %d %d %d, deci2 %d\n", RFU091(3), RFU091_2(3), RFU091_3(3), Deci2Call(0x10, 0));
    } else if (!strcmp(scenario, "static_init_clock")) {
        memset(g_2dded0, 0xAA, sizeof g_2dded0);
        StaticInitClock();
        uint64_t ticks, start;
        memcpy(&ticks, g_2dded0 + 0x48, 8);
        memcpy(&start, g_2dded0 + 0x50, 8);
        printf("calls %d, ticks written %d, start at or before ticks %d\n", init_clock_calls, ticks != 0, start <= ticks);
        printf("untouched byte %02x, byte after the ticks %02x\n", g_2dded0[0x44], g_2dded0[0x58]);
    } else if (!strcmp(scenario, "hardware_handlers_do_nothing")) {
        printf("vif1 %d\n", Vif1InterruptHandler(5));
        CbWrite__15CQueueOutputIpuiPv(0, 4096, 0);
        func_00242E48(0);
        Say("returned");
    } else if (!strcmp(scenario, "exit")) {
        Say("leaving");
        _Exit(7);
        Say("not reached");
    } else if (!strcmp(scenario, "clock")) {
        uint64_t first = sly2_host_count_register();
        uint64_t second = sly2_host_count_register();
        printf("monotonic %d\n", second >= first);
        printf("memory %d\n", GetMemorySize());
        FlushCache(0);
    }
    return 0;
}
"""

EXIT_CODES = {"exit": 7}

SCENARIOS = {
    "rotation": ["0 1 0 0", "-1 0 0 0", "0 0 1 0"],
    "start_preempts": ["before", "higher priority ran", "after"],
    "lower_priority_waits": ["main continues", "lower priority ran"],
    "semaphore_handoff": ["signalling", "woken", "signalled"],
    "fifo_waiters": ["first", "second", "third"],
    "poll": ["poll 1 1"],
    "overflow": ["overflow 1"],
    "wakeup_before_sleep": ["did not block"],
    "sleep_wakeup": ["waking", "awake", "woke"],
    "rotate_yields": ["main 1", "peer", "main 2", "peer"],
    "change_priority_preempts": ["before", "raised thread ran", "old 30", "after"],
    "thread_exit": ["exiting", "back in main", "delete 0"],
    "entry_returns": ["ran and returned", "ran again", "restart 1"],
    "terminate_waiter": ["terminate 0", "signal was not taken by the terminated thread"],
    "interrupt": ["handler id 1", "not enabled, so nothing ran", "handler 5", "woken by the interrupt", "after the interrupt"],
    "remove_handler": ["remove 0", "nothing ran"],
    "dmac": ["handler 2", "poll 1"],
    # the signal makes main (higher priority) ready, so it runs first and the process ends before "signalled"
    "signal_then_run": ["main waits", "low thread starts", "main got it"],
    "delete_sema_releases_waiter": ["waiter released", "delete 0"],
    "critical_section": ["outer 1 inner 0", "raised while disabled", "inner restore skipped", "handler 5",
                         "enable returned 0"],
    "interrupt_as_the_last_thread_blocks": ["every interrupt arrived"],
    "interrupt_during_an_idle_handler": ["raised with interrupts disabled", "main woke"],
    "enable_when_enabled": ["enable returned 1"],
    "critical_section_preempts_on_enable": ["disabled, handler pending", "handler 5",
                                            "woken once interrupts were enabled", "after enable"],
    "delay": ["worker ran during the delay", "delay returned 0, waited at least 20 ms 1"],
    "delay_wakes_a_higher_priority_thread_when_all_wait": ["main waits", "short delay over", "main resumed"],
    "delay_with_interrupts_off": ["result 80008008"],
    "wrappers_disable_what_they_name": ["handler 5", "disable returned 1", "nothing after DisableIntc",
                                        "nothing after DisableDmac", "interrupts were on again 1"],
    "kernel_and_cache_routines_do_nothing": ["returned"],
    "sif_without_an_iop": ["set_dma 0", "dma_stat -1", "register 4 starts at 0",
                           "register 4 now 40000, software register 9"],
    "osd_makes_patch_check_say_no_patch": ["patch needed 0", "language 7 revision 1 set 7"],
    "gs_registers": ["imr ff00", "previous ff00", "imr now 100", "crt 0 -> 1 1 2 3"],
    "refer_sema_status": ["refer 1", "count 0 max 4 initial 0 waiting 1", "count 1 max 5 initial 2 waiting 0"],
    "kernel_patching_calls_do_nothing": ["handlers 0 0 0, deci2 -1"],
    "static_init_clock": ["InitClock called with the clock 1: rate 1.0 copy 1.0 factors 1.0 1.0",
                          "calls 1, ticks written 1, start at or before ticks 1",
                          "untouched byte aa, byte after the ticks aa"],
    "hardware_handlers_do_nothing": ["vif1 -1", "returned"],
    "exit": ["leaving"],
    "clock": ["monotonic 1", "memory 33554432"],
}


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class HostKernelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        build = Path(cls.directory.name)
        (build / "program.cpp").write_text(PROGRAM)
        command = ["clang++", "-std=c++20", "-Wno-everything", "-I", str(HOST), str(build / "program.cpp"),
                   str(HOST / "kernel.cpp"), str(HOST / "sdk_services.cpp"), str(HOST / "backfills.cpp"), "-o", str(build / "program")]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stderr)
        cls.program = build / "program"

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_scenario(self, name):
        result = subprocess.run([str(self.program), name], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, EXIT_CODES.get(name, 0), result.stderr)
        return result.stdout.splitlines()

    def test_scenarios(self):
        for name, expected in SCENARIOS.items():
            with self.subTest(scenario=name):
                self.assertEqual(self.run_scenario(name), expected)

    def test_scenarios_are_deterministic_over_repeated_runs(self):
        for name in ("fifo_waiters", "interrupt", "rotate_yields", "signal_then_run"):
            with self.subTest(scenario=name):
                for _ in range(8):
                    self.assertEqual(self.run_scenario(name), SCENARIOS[name])


if __name__ == "__main__":
    unittest.main()
