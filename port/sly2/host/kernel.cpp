// SPDX-License-Identifier: AGPL-3.0-or-later
// Host versions of the EE kernel calls Sly 2's matched C makes (kernel.h says what is modelled).

#include "kernel.h"

#include <dlfcn.h>
#include <pthread.h>

#include <algorithm>
#include <array>
#include <cstdio>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <deque>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

namespace {

constexpr int kErrorInvalid = -1;
constexpr int kErrorUnknownId = -2;
constexpr int kErrorWrongState = -3;
constexpr int kErrorSemaphoreZero = -4;
constexpr int kErrorSemaphoreOverflow = -5;
constexpr int kPriorityCount = SLY2_HOST_LOWEST_PRIORITY + 1;
constexpr uint64_t kTicksPerSecond = 294912000;
constexpr int kMemorySize = 32 * 1024 * 1024;

enum class State { Dormant, Ready, Running, Waiting, Sleeping, Suspended, WaitingSuspended };

struct Thread {
    int id = 0;
    State state = State::Dormant;
    int priority = SLY2_HOST_DEFAULT_MAIN_PRIORITY;
    int initial_priority = SLY2_HOST_DEFAULT_MAIN_PRIORITY;
    void (*entry)(void*) = nullptr;
    void* argument = nullptr;
    int wakeup_count = 0;
    int waiting_semaphore = 0;
    const void* waiting_from = nullptr;  // the caller of the WaitSema the thread is blocked in (diagnostics)
    bool delaying = false;  // waiting for a timer, not a semaphore
    bool wait_failed = false;
    unsigned generation = 0;  // changes when the thread starts, ends or is terminated: an older host thread must leave
    std::condition_variable wake;
};

struct Semaphore {
    int id = 0;
    int count = 0;
    int max_count = 0;
    int initial_count = 0;
    const void* created_from = nullptr;  // the caller of CreateSema (diagnostics)
    const void* last_signal_from = nullptr;  // the caller of the last SignalSema (diagnostics)
    long signals = 0;  // calls of SignalSema and iSignalSema, and of WaitSema (diagnostics)
    long waits = 0;
    std::deque<Thread*> waiters;
};

struct TimedWake {
    int thread_id = 0;
    unsigned generation = 0;
};

struct Handler {
    int id = 0;
    int (*function)(int) = nullptr;
};

enum class Domain { Intc = 0, Dmac = 1 };

std::mutex g_mutex;
// Never destroyed, nor are the timers below: threads still wait in them when the program ends, and glibc's destructor of a condition
// variable waits for its waiters, so the program would never leave.
std::unordered_map<int, std::unique_ptr<Thread>>& g_threads = *new std::unordered_map<int, std::unique_ptr<Thread>>;
std::unordered_map<int, Semaphore> g_semaphores;
std::array<std::deque<Thread*>, kPriorityCount> g_ready;
Thread* g_running = nullptr;
int g_next_thread_id = 1;
int g_next_semaphore_id = 1;
int g_next_handler_id = 1;
int g_main_priority = SLY2_HOST_DEFAULT_MAIN_PRIORITY;
bool g_main_adopted = false;
bool g_interrupts_enabled = true;  // the EE's global interrupt-enable bit
std::array<std::array<std::vector<Handler>, SLY2_HOST_CAUSES>, 2> g_handlers;
std::array<uint32_t, 2> g_enabled{};
std::deque<std::pair<Domain, int>> g_pending_interrupts;
bool g_idle_interrupt = false;  // a host thread is running handlers while no guest thread runs
std::multimap<std::chrono::steady_clock::time_point, TimedWake>& g_timers = *new std::multimap<std::chrono::steady_clock::time_point, TimedWake>;
std::condition_variable& g_timer_changed = *new std::condition_variable;
bool g_timer_thread_started = false;

thread_local Thread* t_self = nullptr;
thread_local bool t_in_interrupt = false;
thread_local const void* t_signal_from = nullptr;

using Lock = std::unique_lock<std::mutex>;

Thread* find_thread(int id) {
    const auto found = g_threads.find(id);
    return found == g_threads.end() ? nullptr : found->second.get();
}

Thread* peek_ready() {
    for (auto& queue : g_ready) {
        if (!queue.empty()) {
            return queue.front();
        }
    }
    return nullptr;
}

Thread* pick_ready() {
    for (auto& queue : g_ready) {
        if (!queue.empty()) {
            Thread* thread = queue.front();
            queue.pop_front();
            return thread;
        }
    }
    return nullptr;
}

void enqueue_ready(Thread* thread, bool at_front) {
    thread->state = State::Ready;
    auto& queue = g_ready[thread->priority];
    if (at_front) {
        queue.push_front(thread);
    } else {
        queue.push_back(thread);
    }
}

void remove_from_ready(Thread* thread) {
    auto& queue = g_ready[thread->priority];
    for (auto it = queue.begin(); it != queue.end(); ++it) {
        if (*it == thread) {
            queue.erase(it);
            return;
        }
    }
}

void give_token(Thread* next) {
    g_running = next;
    if (next != nullptr) {
        next->state = State::Running;
        next->wake.notify_one();
    }
}

// Passes the token to the best ready thread, or to nobody.
void release_token() {
    give_token(pick_ready());
}

// Waits for the token. A host thread whose generation moved on (the thread was terminated or ended) leaves.
void wait_for_token(Lock& lock, Thread* thread, unsigned generation) {
    thread->wake.wait(lock, [&] { return g_running == thread || thread->generation != generation; });
    if (thread->generation != generation) {
        lock.unlock();
        pthread_exit(nullptr);
    }
}

void wait_for_token(Lock& lock, Thread* thread) { wait_for_token(lock, thread, thread->generation); }

// A DMA tag may name memory on the calling thread's stack (the game builds short chains in locals, as ClearFrameBuffers does), so
// each thread's stack is reported to the registrar that makes memory reachable by the DMA (sly2_host_set_stack_registrar).
std::atomic<Sly2HostStackRegistrar> g_stack_registrar{nullptr};

void register_current_stack() {
    const Sly2HostStackRegistrar registrar = g_stack_registrar.load();
    if (registrar == nullptr) return;
#if defined(__APPLE__)
    const pthread_t self = pthread_self();
    const size_t size = pthread_get_stacksize_np(self);
    registrar(static_cast<const char*>(pthread_get_stackaddr_np(self)) - size, size);
#elif defined(__linux__)
    pthread_attr_t attributes;
    if (pthread_getattr_np(pthread_self(), &attributes) == 0) {
        void* base = nullptr;
        size_t size = 0;
        if (pthread_attr_getstack(&attributes, &base, &size) == 0) registrar(base, size);
        pthread_attr_destroy(&attributes);
    }
#endif
}

// The calling host thread's guest thread; a host thread new to the kernel becomes the main thread.
Thread* current(Lock& lock) {
    if (t_self != nullptr) {
        return t_self;
    }
    register_current_stack();
    auto thread = std::make_unique<Thread>();
    thread->id = g_next_thread_id++;
    thread->priority = thread->initial_priority = g_main_priority;
    Thread* adopted = thread.get();
    g_threads[adopted->id] = std::move(thread);
    g_main_adopted = true;
    t_self = adopted;
    if (g_running == nullptr) {
        give_token(adopted);
    } else {
        enqueue_ready(adopted, false);
        wait_for_token(lock, adopted);
    }
    return adopted;
}

void run_handlers(Lock& lock, Domain domain, int cause) {
    std::vector<Handler> handlers = g_handlers[static_cast<int>(domain)][cause];
    const bool was_in_interrupt = t_in_interrupt;
    t_in_interrupt = true;
    lock.unlock();
    for (const Handler& handler : handlers) {
        handler.function(cause);
    }
    lock.lock();
    t_in_interrupt = was_in_interrupt;
}

void deliver_pending(Lock& lock) {
    while (!t_in_interrupt && g_interrupts_enabled && !g_pending_interrupts.empty()) {
        const Domain domain = g_pending_interrupts.front().first;
        const int cause = g_pending_interrupts.front().second;
        g_pending_interrupts.pop_front();
        if (g_enabled[static_cast<int>(domain)] & (1u << cause)) {
            run_handlers(lock, domain, cause);
        }
    }
}

// Nothing runs: the queued interrupts arrive here, one at a time, then the best ready thread runs. An interrupt is queued for
// the running thread's next kernel call, so whoever leaves the processor idle calls this: with every thread blocked there is
// no next call, and the interrupt that would wake one of them would wait for ever. An interrupt raised meanwhile is queued and
// taken by the same loop.
void run_idle(Lock& lock) {
    if (g_running != nullptr || g_idle_interrupt) {
        return;
    }
    g_idle_interrupt = true;
    deliver_pending(lock);
    g_idle_interrupt = false;
    if (g_running == nullptr) {
        release_token();
    }
}

// A ready thread of higher priority takes the token from the running one, which keeps its place at the front of its queue.
void maybe_preempt(Lock& lock, Thread* self) {
    if (t_in_interrupt) {
        return;
    }
    const Thread* best = peek_ready();
    if (best != nullptr && best->priority < self->priority) {
        enqueue_ready(self, true);
        release_token();
        wait_for_token(lock, self);
    }
}

// Every call that can switch threads begins here: queued interrupts arrive, and a ready thread of higher priority
// (made ready by one of them) runs before the call goes on.
Thread* enter(Lock& lock) {
    Thread* self = current(lock);
    deliver_pending(lock);
    maybe_preempt(lock, self);
    return self;
}

void block(Lock& lock, Thread* self, State state) {
    const unsigned generation = self->generation;  // a handler may terminate this thread before it waits
    self->state = state;
    release_token();
    run_idle(lock);
    wait_for_token(lock, self, generation);
}

int ready_for_wakeup(Thread* thread, bool failed);

// Wakes the threads whose delay is over. When nothing runs it also hands the token on, so a machine whose threads are all
// delayed keeps going; otherwise the woken thread runs at the running thread's next kernel call.
void timer_main() {
    Lock lock(g_mutex);
    for (;;) {
        if (g_timers.empty()) {
            g_timer_changed.wait(lock);
            continue;
        }
        const auto first = g_timers.begin();
        if (std::chrono::steady_clock::now() < first->first) {
            g_timer_changed.wait_until(lock, first->first);
            continue;
        }
        const TimedWake due = first->second;
        g_timers.erase(first);
        Thread* thread = find_thread(due.thread_id);
        if (thread != nullptr && thread->generation == due.generation && thread->state == State::Waiting &&
            thread->delaying) {
            ready_for_wakeup(thread, false);
            run_idle(lock);
        }
    }
}

void host_thread_main(Thread* thread, unsigned generation) {
    t_self = thread;
    register_current_stack();
    Lock lock(g_mutex);
    thread->wake.wait(lock, [&] { return g_running == thread || thread->generation != generation; });
    if (thread->generation != generation) {
        return;
    }
    void (*entry)(void*) = thread->entry;
    void* argument = thread->argument;
    lock.unlock();
    entry(argument);
    ExitThread();
}

// Takes a thread out of the queue of the semaphore it waits on.
void leave_semaphore_queue(Thread* thread) {
    if (thread->waiting_semaphore == 0) {
        return;
    }
    const auto semaphore = g_semaphores.find(thread->waiting_semaphore);
    if (semaphore != g_semaphores.end()) {
        auto& waiters = semaphore->second.waiters;
        for (auto it = waiters.begin(); it != waiters.end(); ++it) {
            if (*it == thread) {
                waiters.erase(it);
                break;
            }
        }
    }
    thread->waiting_semaphore = 0;
}

int ready_for_wakeup(Thread* thread, bool failed) {
    thread->wait_failed = failed;
    thread->delaying = false;
    leave_semaphore_queue(thread);
    enqueue_ready(thread, false);
    return 0;
}

int change_priority(int thread_id, int priority, bool from_interrupt) {
    Lock lock(g_mutex);
    Thread* self = from_interrupt ? nullptr : enter(lock);
    Thread* thread = thread_id == 0 ? self : find_thread(thread_id);
    if (thread == nullptr) {
        return kErrorUnknownId;
    }
    if (priority < 1 || priority > SLY2_HOST_LOWEST_PRIORITY) {
        return kErrorInvalid;
    }
    const int old_priority = thread->priority;
    if (thread->state == State::Ready) {
        remove_from_ready(thread);
        thread->priority = priority;
        enqueue_ready(thread, false);
    } else {
        thread->priority = priority;
    }
    if (self != nullptr) {
        maybe_preempt(lock, self);
    }
    return old_priority;
}

int rotate_queue(int priority, bool from_interrupt) {
    Lock lock(g_mutex);
    Thread* self = from_interrupt ? nullptr : enter(lock);
    if (priority < 1 || priority > SLY2_HOST_LOWEST_PRIORITY) {
        return kErrorInvalid;
    }
    auto& queue = g_ready[priority];
    if (self != nullptr && self->priority == priority && !queue.empty()) {
        // the caller runs at this priority: it goes behind the others, which then run
        enqueue_ready(self, false);
        release_token();
        wait_for_token(lock, self);
        return 0;
    }
    if (queue.size() > 1) {
        queue.push_back(queue.front());
        queue.pop_front();
    }
    return 0;
}

int wake(int thread_id, bool from_interrupt) {
    Lock lock(g_mutex);
    Thread* self = from_interrupt ? nullptr : enter(lock);
    Thread* thread = find_thread(thread_id);
    if (thread == nullptr) {
        return kErrorUnknownId;
    }
    if (thread->state == State::Sleeping) {
        ready_for_wakeup(thread, false);
        if (self != nullptr) {
            maybe_preempt(lock, self);
        }
    } else if (thread->state != State::Dormant) {
        ++thread->wakeup_count;
    } else {
        return kErrorWrongState;
    }
    return 0;
}

int release_wait(int thread_id, bool from_interrupt) {
    Lock lock(g_mutex);
    Thread* self = from_interrupt ? nullptr : enter(lock);
    Thread* thread = find_thread(thread_id);
    if (thread == nullptr) {
        return kErrorUnknownId;
    }
    if (thread->state != State::Waiting && thread->state != State::Sleeping) {
        return kErrorWrongState;
    }
    ready_for_wakeup(thread, true);
    if (self != nullptr) {
        maybe_preempt(lock, self);
    }
    return 0;
}

int terminate(int thread_id, bool from_interrupt) {
    Lock lock(g_mutex);
    Thread* self = from_interrupt ? nullptr : enter(lock);
    Thread* thread = find_thread(thread_id);
    if (thread == nullptr) {
        return kErrorUnknownId;
    }
    if (thread == self) {
        return kErrorWrongState;  // ExitThread ends the caller
    }
    if (thread->state == State::Dormant) {
        return kErrorWrongState;
    }
    if (thread->state == State::Ready) {
        remove_from_ready(thread);
    }
    leave_semaphore_queue(thread);
    thread->state = State::Dormant;
    thread->priority = thread->initial_priority;
    thread->wakeup_count = 0;
    ++thread->generation;
    thread->wake.notify_all();
    return 0;
}

int signal(int semaphore_id, bool from_interrupt) {
    Lock lock(g_mutex);
    Thread* self = from_interrupt ? nullptr : enter(lock);
    const auto found = g_semaphores.find(semaphore_id);
    if (found == g_semaphores.end()) {
        return kErrorUnknownId;
    }
    Semaphore& semaphore = found->second;
    ++semaphore.signals;
    semaphore.last_signal_from = t_signal_from;
    if (!semaphore.waiters.empty()) {
        Thread* waiter = semaphore.waiters.front();
        semaphore.waiters.pop_front();
        waiter->waiting_semaphore = 0;
        waiter->wait_failed = false;
        enqueue_ready(waiter, false);
        if (self != nullptr) {
            maybe_preempt(lock, self);
        }
        return semaphore_id;
    }
    if (semaphore.count >= semaphore.max_count) {
        return kErrorSemaphoreOverflow;
    }
    ++semaphore.count;
    return semaphore_id;
}

int add_handler(Domain domain, int cause, int (*handler)(int)) {
    if (cause < 0 || cause >= SLY2_HOST_CAUSES || handler == nullptr) {
        return kErrorInvalid;
    }
    Lock lock(g_mutex);
    const int id = g_next_handler_id++;
    g_handlers[static_cast<int>(domain)][cause].push_back({id, handler});
    return id;
}

int remove_handler(Domain domain, int cause, int id) {
    if (cause < 0 || cause >= SLY2_HOST_CAUSES) {
        return kErrorInvalid;
    }
    Lock lock(g_mutex);
    auto& handlers = g_handlers[static_cast<int>(domain)][cause];
    for (auto it = handlers.begin(); it != handlers.end(); ++it) {
        if (it->id == id) {
            handlers.erase(it);
            return 0;
        }
    }
    return kErrorUnknownId;
}

int set_enabled(Domain domain, int cause, bool enabled) {
    if (cause < 0 || cause >= SLY2_HOST_CAUSES) {
        return kErrorInvalid;
    }
    Lock lock(g_mutex);
    uint32_t& mask = g_enabled[static_cast<int>(domain)];
    const bool was_enabled = (mask & (1u << cause)) != 0;
    mask = enabled ? (mask | (1u << cause)) : (mask & ~(1u << cause));
    return was_enabled ? 1 : 0;
}

void raise(Domain domain, int cause) {
    if (cause < 0 || cause >= SLY2_HOST_CAUSES) {
        return;
    }
    Lock lock(g_mutex);
    if (!(g_enabled[static_cast<int>(domain)] & (1u << cause))) {
        return;
    }
    if (!g_interrupts_enabled) {
        g_pending_interrupts.emplace_back(domain, cause);  // stays pending until interrupts are enabled again
    } else if (t_self != nullptr) {
        run_handlers(lock, domain, cause);  // the interrupt arrives now, in this thread
        maybe_preempt(lock, t_self);
    } else {
        // delivered at the running thread's next kernel call, or here when nothing runs
        g_pending_interrupts.emplace_back(domain, cause);
        run_idle(lock);
    }
}

}  // namespace

extern "C" {

void sly2_host_set_stack_registrar(Sly2HostStackRegistrar registrar) { g_stack_registrar.store(registrar); }

int sly2_host_adopt_main_thread(int priority) {
    Lock lock(g_mutex);
    if (g_main_adopted || t_self != nullptr || priority < 1 || priority > SLY2_HOST_LOWEST_PRIORITY) {
        return kErrorInvalid;
    }
    g_main_priority = priority;
    current(lock);
    return 0;
}

void sly2_host_raise_intc(int cause) { raise(Domain::Intc, cause); }

void sly2_host_deliver_intc(int cause) {
    Lock lock(g_mutex);
    if (cause >= 0 && cause < SLY2_HOST_CAUSES && (g_enabled[static_cast<int>(Domain::Intc)] & (1u << cause))) run_handlers(lock, Domain::Intc, cause);
}
void sly2_host_raise_dmac(int channel) { raise(Domain::Dmac, channel); }

int func_002355E0(int thread, void* argument) { return StartThread(thread, argument); }

int CreateThread(void* param) {
    if (param == nullptr) {
        return kErrorInvalid;
    }
    const auto* parameters = static_cast<const Sly2HostThreadParam*>(param);
    if (parameters->entry == nullptr || parameters->initPriority < 1 ||
        parameters->initPriority > SLY2_HOST_LOWEST_PRIORITY) {
        return kErrorInvalid;
    }
    Lock lock(g_mutex);
    enter(lock);
    auto thread = std::make_unique<Thread>();
    thread->id = g_next_thread_id++;
    thread->entry = reinterpret_cast<void (*)(void*)>(parameters->entry);
    thread->priority = thread->initial_priority = parameters->initPriority;
    const int id = thread->id;
    g_threads[id] = std::move(thread);
    return id;
}

int DeleteThread(int thread_id) {
    Lock lock(g_mutex);
    enter(lock);
    Thread* thread = find_thread(thread_id);
    if (thread == nullptr) {
        return kErrorUnknownId;
    }
    if (thread->state != State::Dormant) {
        return kErrorWrongState;
    }
    g_threads.erase(thread_id);
    return 0;
}

int StartThread(int thread_id, void* argument) {
    Lock lock(g_mutex);
    Thread* self = enter(lock);
    Thread* thread = find_thread(thread_id);
    if (thread == nullptr) {
        return kErrorUnknownId;
    }
    if (thread->state != State::Dormant) {
        return kErrorWrongState;
    }
    thread->argument = argument;
    thread->wait_failed = false;
    const unsigned generation = ++thread->generation;
    enqueue_ready(thread, false);
    std::thread(host_thread_main, thread, generation).detach();
    maybe_preempt(lock, self);
    return 0;
}

void ExitThread(void) {
    Lock lock(g_mutex);
    Thread* self = current(lock);
    self->state = State::Dormant;
    self->priority = self->initial_priority;
    self->wakeup_count = 0;
    ++self->generation;
    release_token();
    run_idle(lock);
    lock.unlock();
    pthread_exit(nullptr);
}

void ExitDeleteThread(void) {
    Lock lock(g_mutex);
    Thread* self = current(lock);
    const int id = self->id;
    self->state = State::Dormant;
    ++self->generation;
    release_token();
    run_idle(lock);
    g_threads.erase(id);  // nothing waits on this thread's condition variable any more
    lock.unlock();
    pthread_exit(nullptr);
}

int TerminateThread(int thread) { return terminate(thread, false); }
int iTerminateThread(int thread) { return terminate(thread, true); }
int ChangeThreadPriority(int thread, int priority) { return change_priority(thread, priority, false); }
int iChangeThreadPriority(int thread, int priority) { return change_priority(thread, priority, true); }
// A loop with no body that waits on a flag (staged: FlushFrames) calls this: queued interrupts arrive and a higher thread they made ready runs.
void sly2_host_poll(void) {
    Lock lock(g_mutex);
    enter(lock);
}

int RotateThreadReadyQueue(int priority) { return rotate_queue(priority, false); }
int iRotateThreadReadyQueue(int priority) { return rotate_queue(priority, true); }

int GetThreadId(void) {
    Lock lock(g_mutex);
    return current(lock)->id;
}

int SleepThread(void) {
    Lock lock(g_mutex);
    Thread* self = enter(lock);
    if (self->wakeup_count > 0) {
        --self->wakeup_count;
        return 0;
    }
    self->wait_failed = false;
    block(lock, self, State::Sleeping);
    return self->wait_failed ? kErrorWrongState : 0;
}

int WakeupThread(int thread) { return wake(thread, false); }
int iWakeupThread(int thread) { return wake(thread, true); }

int SuspendThread(int thread_id) {
    Lock lock(g_mutex);
    Thread* self = enter(lock);
    Thread* thread = thread_id == 0 ? self : find_thread(thread_id);
    if (thread == nullptr) {
        return kErrorUnknownId;
    }
    switch (thread->state) {
        case State::Ready:
            remove_from_ready(thread);
            thread->state = State::Suspended;
            return 0;
        case State::Running:
            block(lock, self, State::Suspended);
            return 0;
        case State::Waiting:
        case State::Sleeping:
            thread->state = State::WaitingSuspended;
            return 0;
        default:
            return kErrorWrongState;
    }
}

int ResumeThread(int thread_id) {
    Lock lock(g_mutex);
    Thread* self = enter(lock);
    Thread* thread = find_thread(thread_id);
    if (thread == nullptr) {
        return kErrorUnknownId;
    }
    if (thread->state == State::Suspended) {
        enqueue_ready(thread, false);
        maybe_preempt(lock, self);
        return 0;
    }
    if (thread->state == State::WaitingSuspended) {
        thread->state = thread->waiting_semaphore != 0 ? State::Waiting : State::Sleeping;
        return 0;
    }
    return kErrorWrongState;
}

int ReleaseWaitThread(int thread) { return release_wait(thread, false); }
int iReleaseWaitThread(int thread) { return release_wait(thread, true); }

int CreateSema(void* param) {
    if (param == nullptr) {
        return kErrorInvalid;
    }
    const auto* parameters = static_cast<const Sly2HostSemaParam*>(param);
    if (parameters->maxCount < 1 || parameters->initCount < 0 || parameters->initCount > parameters->maxCount) {
        return kErrorInvalid;
    }
    Lock lock(g_mutex);
    const int id = g_next_semaphore_id++;
    Semaphore& semaphore = g_semaphores[id];
    semaphore.id = id;
    semaphore.count = semaphore.initial_count = parameters->initCount;
    semaphore.max_count = parameters->maxCount;
    semaphore.created_from = __builtin_return_address(0);
    return id;
}

int DeleteSema(int semaphore_id) {
    Lock lock(g_mutex);
    Thread* self = enter(lock);
    const auto found = g_semaphores.find(semaphore_id);
    if (found == g_semaphores.end()) {
        return kErrorUnknownId;
    }
    std::deque<Thread*> waiters = std::move(found->second.waiters);
    g_semaphores.erase(found);
    for (Thread* waiter : waiters) {
        waiter->waiting_semaphore = 0;
        waiter->wait_failed = true;
        enqueue_ready(waiter, false);
    }
    maybe_preempt(lock, self);
    return 0;
}

int SignalSema(int semaphore) { t_signal_from = __builtin_return_address(0); return signal(semaphore, false); }
int iSignalSema(int semaphore) { t_signal_from = __builtin_return_address(0); return signal(semaphore, true); }

int WaitSema(int semaphore_id) {
    Lock lock(g_mutex);
    Thread* self = enter(lock);
    const auto found = g_semaphores.find(semaphore_id);
    if (found == g_semaphores.end()) {
        return kErrorUnknownId;
    }
    Semaphore& semaphore = found->second;
    ++semaphore.waits;
    if (semaphore.count > 0) {
        --semaphore.count;
        return semaphore_id;
    }
    semaphore.waiters.push_back(self);
    self->waiting_semaphore = semaphore_id;
    self->waiting_from = __builtin_return_address(0);
    self->wait_failed = false;
    block(lock, self, State::Waiting);
    return self->wait_failed ? kErrorUnknownId : semaphore_id;
}

// The status the game reads: current count, maximum, initial count, threads waiting, then the attribute and option words
// (the layout the matched C declares for it; only the count is used there). The attribute and option are not kept.
static std::string symbol_of(const void* address) {
    Dl_info symbol{};
    if (address == nullptr || !dladdr(address, &symbol) || symbol.dli_sname == nullptr) return "?";
    char text[512];
    std::snprintf(text, sizeof text, "%s+%#lx", symbol.dli_sname, static_cast<unsigned long>(static_cast<const char*>(address) - static_cast<const char*>(symbol.dli_saddr)));
    return text;
}

void sly2_host_dump_threads(void* stdio_stream) {
    FILE* stream = static_cast<FILE*>(stdio_stream);
    Lock lock(g_mutex);
    static const char* const names[] = {"dormant", "ready", "running", "waiting", "sleeping", "suspended", "waiting+suspended"};
    std::vector<const Thread*> ordered;
    for (const auto& entry : g_threads) ordered.push_back(entry.second.get());
    std::sort(ordered.begin(), ordered.end(), [](const Thread* left, const Thread* right) { return left->id < right->id; });
    for (const Thread* thread : ordered) {
        Dl_info symbol{};
        const bool named = thread->entry != nullptr && dladdr(reinterpret_cast<void*>(thread->entry), &symbol) && symbol.dli_sname != nullptr;
        std::fprintf(stream, "thread %2d %-17s priority %3d entry %s (%p)", thread->id, names[static_cast<int>(thread->state)], thread->priority,
                     named ? symbol.dli_sname : "?", reinterpret_cast<void*>(thread->entry));
        if (thread->delaying) std::fprintf(stream, " in a delay");
        if (thread->waiting_semaphore != 0) {
            const auto semaphore = g_semaphores.find(thread->waiting_semaphore);
            std::fprintf(stream, " on semaphore %d (count %d)", thread->waiting_semaphore,
                         semaphore == g_semaphores.end() ? -1 : semaphore->second.count);
            std::fprintf(stream, ", waiting in %s, created in %s", symbol_of(thread->waiting_from).c_str(),
                         semaphore == g_semaphores.end() ? "?" : symbol_of(semaphore->second.created_from).c_str());
        }
        std::fprintf(stream, "\n");
    }
    std::vector<const Semaphore*> semaphores;
    for (const auto& entry : g_semaphores) semaphores.push_back(&entry.second);
    std::sort(semaphores.begin(), semaphores.end(), [](const Semaphore* left, const Semaphore* right) { return left->id < right->id; });
    for (const Semaphore* semaphore : semaphores)
        std::fprintf(stream, "semaphore %2d count %d/%d waits %ld signals %ld created in %s, last signalled from %s\n", semaphore->id, semaphore->count,
                     semaphore->max_count, semaphore->waits, semaphore->signals, symbol_of(semaphore->created_from).c_str(),
                     symbol_of(semaphore->last_signal_from).c_str());
}

int ReferSemaStatus(int semaphore_id, void* status) {
    Lock lock(g_mutex);
    enter(lock);
    const auto found = g_semaphores.find(semaphore_id);
    if (found == g_semaphores.end() || status == nullptr) {
        return found == g_semaphores.end() ? kErrorUnknownId : kErrorInvalid;
    }
    int* words = static_cast<int*>(status);
    words[0] = found->second.count;
    words[1] = found->second.max_count;
    words[2] = found->second.initial_count;
    words[3] = static_cast<int>(found->second.waiters.size());
    words[4] = 0;
    words[5] = 0;
    return semaphore_id;
}

int PollSema(int semaphore_id) {
    Lock lock(g_mutex);
    enter(lock);
    const auto found = g_semaphores.find(semaphore_id);
    if (found == g_semaphores.end()) {
        return kErrorUnknownId;
    }
    if (found->second.count > 0) {
        --found->second.count;
        return semaphore_id;
    }
    return kErrorSemaphoreZero;
}

int AddIntcHandler(int cause, int (*handler)(int), int) { return add_handler(Domain::Intc, cause, handler); }
int RemoveIntcHandler(int cause, int handler) { return remove_handler(Domain::Intc, cause, handler); }
int EnableIntc(int cause) { return set_enabled(Domain::Intc, cause, true); }
int DisableIntc(int cause) { return set_enabled(Domain::Intc, cause, false); }
int AddDmacHandler(int channel, int (*handler)(int), int) { return add_handler(Domain::Dmac, channel, handler); }
int RemoveDmacHandler(int channel, int handler) { return remove_handler(Domain::Dmac, channel, handler); }
int EnableDmac(int channel) { return set_enabled(Domain::Dmac, channel, true); }

// The EE's Count register (294.912 MHz); the game's own TickReadCount(CLOCK *) reads it through ReadCountRegister (host ps2inline.h).
uint64_t sly2_host_count_register(void) {
    const auto elapsed = std::chrono::steady_clock::now().time_since_epoch();
    const uint64_t nanoseconds = static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(elapsed).count());
    return static_cast<uint64_t>((static_cast<unsigned __int128>(nanoseconds) * kTicksPerSecond) / 1000000000ull);
}

// Retail's SDK function that waits a number of microseconds (a blocking delay, not a busy wait: it creates a semaphore, sets
// an alarm that signals it, and waits on it, so other threads run meanwhile). With interrupts disabled it fails with
// 0x80008008, as retail does. The decompilation has not named it.
int func_00235518(int microseconds) {
    Lock lock(g_mutex);
    Thread* self = enter(lock);
    if (!g_interrupts_enabled) {
        return static_cast<int>(0x80008008u);
    }
    if (!g_timer_thread_started) {
        g_timer_thread_started = true;
        std::thread(timer_main).detach();
    }
    const auto when = std::chrono::steady_clock::now() + std::chrono::microseconds(microseconds < 0 ? 0 : microseconds);
    g_timers.emplace(when, TimedWake{self->id, self->generation});
    g_timer_changed.notify_one();
    self->delaying = true;
    self->wait_failed = false;
    block(lock, self, State::Waiting);
    return self->wait_failed ? kErrorWrongState : 0;
}

// The SDK's interrupt-guarded wrappers of the raw syscalls: disable interrupts if they were enabled, make the call, and
// restore. Retail's names are addresses; DisableDmac is the only name the game has for its
// channel call, and DisableIntcSafe passes its argument to DisableIntc.
int DisableIntcSafe(int cause) {
    const int was_enabled = DIntr();
    const int result = DisableIntc(cause);
    if (was_enabled) {
        EIntr();
    }
    return result;
}

int DisableDmac(int channel) {
    const int was_enabled = DIntr();
    const int result = set_enabled(Domain::Dmac, channel, false);
    if (was_enabled) {
        EIntr();
    }
    return result;
}

// Cache and kernel-memory routines of the SDK. A host has coherent caches and no kernel to patch, so each does nothing.
// func_00234F48 and func_00235078 round a start and an end down to 64-byte lines and write back or invalidate the data cache
// between them under DIntr and EIntr (through _sceSDC and _sceIDC); func_0023B170 writes back and
// invalidates a buffer given as a start and a size (`cache` over 64-byte lines).
void _sceSDC(void*, void*) {}
void func_00234F48(void*, void*) {}
void func_00235078(void*, void*) {}
void func_0023B170(void*, int) {}

// func_00239728, func_00239910 and func_0023B228 copy a block of code into kernel memory (a destination in 0x80000000 and up,
// a source, a size) to patch the PS2 kernel, and InitTLB32MB sets up its TLB; func_00239A40 writes a word to an
// uncached address (the EE timer registers) at error level. None means anything on a host. func_00239598, which searches
// kernel memory for code, is not defined: its callers loop until two searches agree, which only the kernel's layout makes happen.
void func_00239728(unsigned, void*, int) {}
void func_00239910(unsigned, void*, int) {}
void func_0023B228(unsigned, void*, int) {}
void InitTLB32MB(void) {}
void func_00239A40(unsigned, int) {}

// Retail's address-named pair that brackets a critical section: `was = DIntr(); ...; if (was) EIntr();`
// (26 sources). The first reads the status register's interrupt-enable bit, disables interrupts, and returns 1 when
// they were enabled; the second reads the bit, enables interrupts and returns 1 when they were enabled. The
// decompilation names neither yet.
// A handler may call them on a host thread that is no guest thread, which must not become one.
int DIntr(void) {
    Lock lock(g_mutex);
    if (!t_in_interrupt) {
        current(lock);
    }
    const bool was_enabled = g_interrupts_enabled;
    g_interrupts_enabled = false;
    return was_enabled ? 1 : 0;
}

int EIntr(void) {
    Lock lock(g_mutex);
    const bool was_enabled = g_interrupts_enabled;
    if (t_in_interrupt) {
        g_interrupts_enabled = true;
        return was_enabled ? 1 : 0;  // the loop that runs the handler delivers what was raised meanwhile
    }
    Thread* self = current(lock);
    g_interrupts_enabled = true;
    deliver_pending(lock);  // what was raised meanwhile arrives now
    maybe_preempt(lock, self);
    return was_enabled ? 1 : 0;
}

void FlushCache(int) {}
void iFlushCache(int) {}

int GetMemorySize(void) { return kMemorySize; }

}  // extern "C"
