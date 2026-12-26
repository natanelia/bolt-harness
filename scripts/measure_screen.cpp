// Internal Linux PTY probe for bench_first_screen.py. Compiled and started
// before each measured interval. The CLI inherits only the isolated slave PTY.
// Its stdout and stderr share a terminal. No prompts or keystrokes are sent.
#include <cerrno>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <poll.h>
#include <pty.h>
#include <sys/ioctl.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>
#ifdef BOLT_SCREEN_PSS
#include "screen_pss.h"
#endif

static std::uint64_t ns() {
    timespec t{};
    if (clock_gettime(CLOCK_MONOTONIC, &t)) std::_Exit(125);
    return t.tv_sec * 1000000000ULL + t.tv_nsec;
}

static bool write_all(int fd, const char *s, std::size_t n) {
    while (n) {
        const auto count = write(fd, s, n);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) return false;
        s += count;
        n -= count;
    }
    return true;
}

// The controller recognizes CSI queries even across PTY read boundaries.
// Never relay arbitrary input bytes or respond to a non-CSI escape string.
static bool reply(int fd, const unsigned char (&cmd)[3], const winsize& size) {
    const char *s;
    char cursor[24];
    switch (cmd[0]) {
        case 'P':
            if (!cmd[1] || cmd[1] > size.ws_row || !cmd[2] || cmd[2] > size.ws_col) return false;
            std::snprintf(cursor, sizeof(cursor), "\033[%d;%dR", cmd[1], cmd[2]);
            s = cursor;
            break;
        case 'A': s = "\033[?1;2c"; break;  // Primary device attributes
        case 'B': s = "\033[>0;0;0c"; break;
        case 'K': s = "\033[?0u"; break;    // No extended keyboard flags
        case 'D': s = "\033[?1007;0$y"; break;  // Alternate scrolling unsupported
        case 'S': s = "\033[?2026;2$y"; break;  // Synchronized mode available, reset
        case 'U': s = "\033[?2027;0$y"; break;  // Grapheme clustering unsupported
        default: return false;
    }
    return write_all(fd, s, std::strlen(s));
}

int main(int argc, char **argv) {
    if (argc < 2 || argv[1][0] != '/') return 125;
    int master, slave;
    winsize size{40, 120, 0, 0};
    if (openpty(&master, &slave, nullptr, nullptr, &size)) return 125;
    pollfd fds[]{{STDIN_FILENO, POLLIN, 0}, {master, POLLIN, 0}};
    unsigned total = 0, frames = 0, replies = 0;
    bool stop = false;

#ifdef BOLT_SCREEN_PSS
    const bool scoped = screen_pss::isolated();
#endif
    const auto start = ns();
    const auto pid = fork();
    if (pid < 0) return 125;
    if (!pid) {
        close(master);
        if (setsid() < 0 || ioctl(slave, TIOCSCTTY, 0)) std::_Exit(126);
        for (int fd = 0; fd < 3; ++fd) if (dup2(slave, fd) != fd) std::_Exit(126);
        close(slave);
        execv(argv[1], argv + 1);
        std::_Exit(126);
    }
    close(slave);
    while (ns() - start < 25000000000ULL) {
        if (poll(fds, 2, 25000) <= 0) break;
        if (fds[0].revents) {
            unsigned char command[3];
            if (read(STDIN_FILENO, command, sizeof(command)) != sizeof(command)) break;
            if (command[0] == 'X') { stop = true; break; }
            if (++replies > 64 || !reply(master, command, size)) break;
        }
        if (fds[1].revents) {
            // Wire format on x86-64: little-endian elapsed nanoseconds, size, PTY bytes.
            char frame[12 + 4096];
            const auto count = read(master, frame + 12, sizeof(frame) - 12);
            const auto elapsed = ns() - start;
            if (count <= 0 || (total += count) > 131072 || ++frames > 1024) break;
            const auto length = static_cast<std::uint32_t>(count);
            std::memcpy(frame, &elapsed, 8);
            std::memcpy(frame + 8, &length, 4);
            if (!write_all(STDOUT_FILENO, frame, count + 12)) break;
        }
    }
    // Stop at the controller's first recognized screen. Time spent recognizing
    // it and stopping the child is intentionally outside the read timestamp.
    const auto stopped = ns() - start;
#ifdef BOLT_SCREEN_PSS
    screen_pss::Sample memory;
    if (stop) memory.record(scoped, pid);
#endif
    if (kill(pid, SIGKILL)) return 125;
    rusage usage{};
    int status{};
    if (wait4(pid, &status, 0, &usage) != pid || !stop || !WIFSIGNALED(status) ||
        WTERMSIG(status) != SIGKILL) return 125;
    close(master);
#ifdef BOLT_SCREEN_PSS
    std::fputc('{', stderr);
    memory.emit();
    std::fputc(',', stderr);
#endif
    std::fprintf(stderr,
#ifndef BOLT_SCREEN_PSS
                 "{"
#endif
                 "\"stop_ns\":%llu,\"replies\":%u,\"wait4_maxrss_kib\":%ld}\n",
                 static_cast<unsigned long long>(stopped), replies, usage.ru_maxrss);
    return 0;
}
