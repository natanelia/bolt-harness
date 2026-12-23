// Out-of-guest telemetry. The guest cannot write to the emulator's stderr.
#define _GNU_SOURCE
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static uint64_t us(struct timeval t) {
    return (uint64_t)t.tv_sec * 1000000 + t.tv_usec;
}

static uint64_t now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) _exit(125);
    return (uint64_t)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}

static void expired(int sig) {
    (void)sig;
    // The launcher is container PID 1. Its exit terminates the private namespace.
    _exit(124);
}

int main(int argc, char **argv) {
    if (argc < 2) return 125;
    if (getpid()!=1 || signal(SIGALRM, expired)==SIG_ERR) return 125;
    alarm(50);
    uint64_t start = now();
    pid_t child = fork();
    if (child < 0) return 125;
    if (!child) {
        struct rlimit address = {512ULL << 20, 512ULL << 20};
        struct rlimit cpu = {45, 45};
        if (setrlimit(RLIMIT_AS, &address) || setrlimit(RLIMIT_CPU, &cpu)) _exit(125);
        execv(argv[1], argv + 1);
        _exit(126);
    }
    struct rusage r = {0};
    int status = 0;
    if (wait4(child, &status, 0, &r) != child) return 125;
    dprintf(2, "BOLT/M %llu %llu %ld\n", (unsigned long long)(now()-start),
            (unsigned long long)(us(r.ru_utime)+us(r.ru_stime)), r.ru_maxrss);
    return WIFEXITED(status) ? WEXITSTATUS(status) : 125;
}
