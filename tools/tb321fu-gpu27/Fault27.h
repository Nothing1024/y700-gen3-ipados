// SPDX-License-Identifier: BSD-2-Clause-Patent
// Local, one-shot diagnosis of a fatal signal in the probe. No crash dump.
#pragma once
#include <dlfcn.h>
#include <mach-o/getsect.h>
#include <signal.h>
#include <stdatomic.h>
#include <sys/ucontext.h>
#if __has_feature(ptrauth_calls)
#include <ptrauth.h>
#define TB_CODE(f) ((const void *)ptrauth_strip((f), ptrauth_key_function_pointer))
#else
#define TB_CODE(f) ((const void *)(f))
#endif

enum TbImage { TbProbe, TbMetal, TbNative, TbObjC, TbDispatch, TbOther };
static struct { atomic_uintptr_t low, high; } tb_text[TbOther];
static atomic_int tb_fault_fd = -1;
_Static_assert(ATOMIC_INT_LOCK_FREE == 2 && ATOMIC_POINTER_LOCK_FREE == 2,
               "Signal report requires lock-free atomic loads and exchange");

// Resolve a handful of known entry points before submission. Do not walk
// dyld's image list or call into dyld from a signal handler.
static void tb_image(enum TbImage slot, const void *entry, const char *expected)
{
    Dl_info info;
    if (!entry || !dladdr(entry, &info) || !info.dli_fbase || !info.dli_fname) return;
    const char *slash = strrchr(info.dli_fname, '/');
    if (expected && strcmp(expected, slash ? slash + 1 : info.dli_fname)) return;
    unsigned long size = 0;
    uintptr_t start = (uintptr_t)getsegmentdata(info.dli_fbase, "__TEXT", &size);
    if (!start || size > UINTPTR_MAX - start || (uintptr_t)entry - start >= size) return;
    atomic_store(&tb_text[slot].low, start);
    atomic_store(&tb_text[slot].high, start + size);
}

static enum TbImage tb_fault_image(int sig, void *context)
{
    const ucontext_t *uc = context;
    if (sig == SIGABRT || !uc || !uc->uc_mcontext) return TbOther;
#if defined(__arm64__)
    uintptr_t pc = __darwin_arm_thread_state64_get_pc(uc->uc_mcontext->__ss);
#elif defined(__x86_64__)
    uintptr_t pc = uc->uc_mcontext->__ss.__rip;
#else
    uintptr_t pc = 0;
#endif
    for (unsigned i = 0; i < TbOther; ++i) {
        uintptr_t high = atomic_load(&tb_text[i].high);
        if (pc < high && pc >= atomic_load(&tb_text[i].low)) return (enum TbImage)i;
    }
    return TbOther;
}

// Every possible payload is a string literal. No formatting, symbol lookup,
// copying of signal context or allocation is allowed in this path.
#define TB_WRITE_FAULT(s, image) do { \
    static const char line[] = "{\"fault\":\"" s "\",\"image\":\"" image "\"}\n"; \
    (void)write(fd, line, sizeof line - 1); \
} while (0)
#define TB_FAULT_CASE(s) case s: \
    switch (image) { \
        case TbProbe:    TB_WRITE_FAULT(#s, "probe"); break; \
        case TbMetal:    TB_WRITE_FAULT(#s, "metal"); break; \
        case TbNative:   TB_WRITE_FAULT(#s, "native"); break; \
        case TbObjC:     TB_WRITE_FAULT(#s, "objc"); break; \
        case TbDispatch: TB_WRITE_FAULT(#s, "dispatch"); break; \
        default:         TB_WRITE_FAULT(#s, "other"); break; \
    } break

static void tb_fault(int sig, siginfo_t *info, void *context)
{
    (void)info;
    const int fd = atomic_exchange(&tb_fault_fd, -1);
    if (fd >= 0) {
        const enum TbImage image = tb_fault_image(sig, context);
        switch (sig) {
            TB_FAULT_CASE(SIGABRT);
            TB_FAULT_CASE(SIGBUS);
            TB_FAULT_CASE(SIGFPE);
            TB_FAULT_CASE(SIGILL);
            TB_FAULT_CASE(SIGSEGV);
            TB_FAULT_CASE(SIGTRAP);
        }
    }
    // Darwin exempts some signals from SA_RESETHAND. Restore the default
    // explicitly and deliver the same signal to this thread upon return.
    const struct sigaction reset = {.sa_handler = SIG_DFL};
    if (sigaction(sig, &reset, NULL) || raise(sig)) _exit(128 + sig);
}
#undef TB_FAULT_CASE
#undef TB_WRITE_FAULT

static void tb_watch(int fd)
{
    const int yes = 1;
    if (fcntl(fd, F_SETFL, O_NONBLOCK) ||
        setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof yes)) return;
    tb_image(TbProbe, TB_CODE(&tb_watch), NULL);
    tb_image(TbObjC, TB_CODE(&objc_lookUpClass), "libobjc.A.dylib");
    tb_image(TbDispatch, TB_CODE(&dispatch_time), "libdispatch.dylib");
    atomic_store(&tb_fault_fd, fd);
    const int signals[] = {SIGABRT, SIGBUS, SIGFPE, SIGILL, SIGSEGV, SIGTRAP};
    const struct sigaction action = {.sa_sigaction = tb_fault, .sa_flags = SA_SIGINFO};
    for (unsigned i = 0; i < sizeof signals / sizeof *signals; ++i) {
        struct sigaction old;
        if (!sigaction(signals[i], NULL, &old) && old.sa_handler == SIG_DFL)
            (void)sigaction(signals[i], &action, NULL);
    }
}
