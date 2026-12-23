// Out-of-guest telemetry. The guest cannot write to the emulator's stderr.
#define _GNU_SOURCE
#include <errno.h>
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

int main(int argc, char **argv) {
    if (argc < 2) return 125;
    uint64_t start = now();
    pid_t child = fork();
    if (child < 0) return 125;
    if (!child) {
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
