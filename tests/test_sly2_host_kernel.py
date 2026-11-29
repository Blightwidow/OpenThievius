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
#include "kernel.h"

static int semaphore;
static int other_semaphore;

static void Say(const char *text) { printf("%s\n", text); fflush(stdout); }

static int Make(void (*entry)(void *), int priority) {
    Sly2HostThreadParam parameters = {0, (void *)entry, 0, 0x1000, 0, priority};
    return CreateThread(&parameters);
}
static int MakeSemaphore(int initial, int maximum) {
    Sly2HostSemaParam parameters = {0, initial, maximum};
    return CreateSema(&parameters);
}

static int done;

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
static void SignalAfter(void *argument) { Say((const char *)argument); SignalSema(semaphore); Say("signalled"); }

int main(int argc, char **argv) {
    const char *scenario = argc > 1 ? argv[1] : "";
    sly2_host_adopt_main_thread(20);
    if (!strcmp(scenario, "start_preempts")) {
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
    } else if (!strcmp(scenario, "clock")) {
        uint64_t first = TickReadCount();
        uint64_t second = TickReadCount();
        printf("monotonic %d\n", second >= first);
        printf("memory %d\n", GetMemorySize());
        FlushCache(0);
    }
    return 0;
}
"""

SCENARIOS = {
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
    "enable_when_enabled": ["enable returned 1"],
    "critical_section_preempts_on_enable": ["disabled, handler pending", "handler 5",
                                            "woken once interrupts were enabled", "after enable"],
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
                   str(HOST / "kernel.cpp"), "-o", str(build / "program")]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stderr)
        cls.program = build / "program"

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_scenario(self, name):
        result = subprocess.run([str(self.program), name], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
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
