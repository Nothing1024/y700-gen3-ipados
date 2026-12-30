// SPDX-License-Identifier: BSD-2-Clause-Patent
// One mobile -> mobile launch of this executable. No input, path selection,
// environment inheritance, privilege changes or process enumeration.
#pragma once
#include <errno.h>
#include <spawn.h>
#include <sys/wait.h>

enum { TbWorkerSocket = 32, TbMobile = 501 };
#define TB_WORKER_ARG "--single-worker"
#define TB_WORKER_PATH "/usr/libexec/tb321fu-gpu27"

static bool tb_mobile(void)
{
    return getuid() == TbMobile && geteuid() == TbMobile;
}

static bool tb_worker_socket(void)
{
    struct sockaddr_in local = {0}, remote = {0};
    socklen_t l = sizeof local, r = sizeof remote;
    int type = 0;
    socklen_t size = sizeof type;
    return tb_mobile() &&
        !getsockopt(TbWorkerSocket, SOL_SOCKET, SO_TYPE, &type, &size) &&
        size == sizeof type && type == SOCK_STREAM &&
        !getsockname(TbWorkerSocket, (struct sockaddr *)&local, &l) && l == sizeof local &&
        !getpeername(TbWorkerSocket, (struct sockaddr *)&remote, &r) && r == sizeof remote &&
        local.sin_family == AF_INET && remote.sin_family == AF_INET &&
        local.sin_addr.s_addr == htonl(INADDR_LOOPBACK) && local.sin_port == htons(43274) &&
        remote.sin_addr.s_addr == htonl(INADDR_LOOPBACK);
}

static const char *tb_child_outcome(int fd)
{
    if (!tb_mobile()) return "identity_error";
    posix_spawnattr_t attr;
    posix_spawn_file_actions_t files;
    if (posix_spawnattr_init(&attr)) return "setup_error";
    if (posix_spawn_file_actions_init(&files)) {
        posix_spawnattr_destroy(&attr);
        return "setup_error";
    }
    // Only the connected socket survives exec. The listener is already closed.
    const bool setup = !posix_spawnattr_setflags(&attr, POSIX_SPAWN_CLOEXEC_DEFAULT) &&
        !(fd == TbWorkerSocket ? posix_spawn_file_actions_addinherit_np(&files, fd) :
                                 posix_spawn_file_actions_adddup2(&files, fd, TbWorkerSocket));
    pid_t pid = -1;
    char *const args[] = {TB_WORKER_PATH, TB_WORKER_ARG, NULL};
    char *const env[] = {NULL};
    const int rc = setup ? posix_spawn(&pid, TB_WORKER_PATH, &files, &attr, args, env) : -1;
    posix_spawn_file_actions_destroy(&files);
    posix_spawnattr_destroy(&attr);
    if (!setup) return "setup_error";
    if (rc == EACCES || rc == EPERM) return "spawn_denied";
    if (rc == ENOSYS || rc == ENOTSUP || rc == ENOENT || rc == ENOEXEC) return "spawn_unavailable";
    if (rc || pid <= 0) return "spawn_failed";

    // The worker sets its own 6 s alarm. The existing 8 s alarm bounds
    // the entire observation, including process creation and reaping.
    int status;
    if (waitpid(pid, &status, 0) != pid) return "wait_error";
    if (WIFEXITED(status)) {
        if (WEXITSTATUS(status) == 0) return "exit_ok";
        if (WEXITSTATUS(status) == 2) return "worker_rejected";
        return "exit_nonzero";
    }
    if (!WIFSIGNALED(status)) return "wait_error";
    switch (WTERMSIG(status)) {
        case SIGKILL: return "SIGKILL";
        case SIGABRT: return "SIGABRT";
        case SIGSEGV: return "SIGSEGV";
        case SIGBUS: return "SIGBUS";
        case SIGFPE: return "SIGFPE";
        case SIGILL: return "SIGILL";
        case SIGTRAP: return "SIGTRAP";
        case SIGSYS: return "SIGSYS";
        case SIGALRM: return "SIGALRM";
        case SIGTERM: return "SIGTERM";
        case SIGPIPE: return "SIGPIPE";
        default: return "signal_other";
    }
}

static int tb_supervise(const struct Result *r)
{
    char line[144];
    int n = snprintf(line, sizeof line,
        "{\"platform\":\"ipados\",\"version\":5,\"stage\":\"spawn\",\"t\":%u,\"gpu_mc\":%d}\n",
        r->t, r->gpu);
    if (n <= 0 || n >= (int)sizeof line || !publish(r->peer, line, (size_t)n)) return 1;
    const char *outcome = tb_child_outcome(r->peer);
    n = snprintf(line, sizeof line, "{\"child\":\"%s\"}\n", outcome);
    const bool sent = n > 0 && n < (int)sizeof line && publish(r->peer, line, (size_t)n);
    close(r->peer);
    return sent && !strcmp(outcome, "exit_ok") ? 0 : 1;
}
