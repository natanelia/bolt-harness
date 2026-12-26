// Linux benchmark fixture only. Waiting in the Python parent directly can
// include the parent's pre-exec RSS in the child's reported high-water mark.
// Fork here from a small, fixed image and report the *child's* wait4 counters.
// No shell, redirects, parsing of user files, or provider credentials.
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>

static long long ns() {
    timespec ts{};
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) std::_Exit(125);
    return ts.tv_sec * 1000000000LL + ts.tv_nsec;
}

static long long us(timeval tv) {
    return tv.tv_sec * 1000000LL + tv.tv_usec;
}

int main(int argc, char **argv) {
    if (argc < 2 || argv[1][0] != '/') return 125;
    const auto start = ns();
    const auto pid = fork();
    if (pid < 0) return 125;
    if (!pid) {
        // Never leave a long-lived child if the benchmark driver goes away.
        alarm(20);
        execv(argv[1], argv + 1);
        std::_Exit(126);
    }
    rusage ru{};
    int status{};
    pid_t waited;
    do {
        waited = wait4(pid, &status, 0, &ru);
    } while (waited == -1 && errno == EINTR);
    if (waited != pid || !WIFEXITED(status)) return 125;
    const auto wall = ns() - start;
#ifdef BOLT_READ_TASK
    // Share CLOCK_MONOTONIC with the local fixture in this same namespace.
    std::fprintf(stderr, "\nBOLT_READ_TASK %lld\n", start);
#endif
    std::fprintf(stderr,
        "{\"wall_ns\":%lld,\"cpu_us\":%lld,\"maxrss_kib\":%ld,"
        "\"minor_faults\":%ld,\"voluntary_switches\":%ld,\"forced_switches\":%ld}\n",
        wall, us(ru.ru_utime) + us(ru.ru_stime), ru.ru_maxrss, ru.ru_minflt,
        ru.ru_nvcsw, ru.ru_nivcsw);
    return WEXITSTATUS(status);
}
