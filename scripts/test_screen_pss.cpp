// Linux fixture, no CLI required. Run from the source root.
// d=$(mktemp -d)
// g++ -std=c++23 -O2 -static scripts/test_screen_pss.cpp -o "$d/test"
// bwrap --unshare-all --die-with-parent --cap-drop ALL --clearenv --proc /proc --ro-bind "$d/test" /test -- /test
#ifdef NDEBUG
#error "Compile this fixture with assertions enabled"
#endif
#include "screen_pss.h"
#include <cassert>
#include <csignal>
#include <sys/prctl.h>
#include <sys/wait.h>

static pid_t fixture(bool readable) {
    int sync[2];
    assert(pipe(sync) == 0);
    pid_t pid = fork();
    assert(pid >= 0);
    if (!pid) {
        if (!readable && prctl(PR_SET_DUMPABLE, 0)) _exit(1);
        if (write(sync[1], ".", 1) != 1) _exit(1);
        for (;;) pause();
    }
    close(sync[1]);
    char ready;
    assert(read(sync[0], &ready, 1) == 1);
    close(sync[0]);
    return pid;
}

int main() {
    using namespace screen_pss;
    Totals total{};
    auto rollup = "Rss:  13 kB\nPss: 8 kB\nPss_Anon: 7 kB\nSwapPss: 0 kB\n";
    assert(add_rollup(rollup, total) && add_rollup(rollup, total));
    for (auto invalid : {"Rss: 13 kB\nPss: 8 kB\n",
                         "Rss: 13 kB\nPss: 8 kB\nSwapPss: 2 kB",
                         "Rss: 1 kB\nPss: 2 kB\nSwapPss: 0 kB\n",
                         "Rss: 3 kB\nPss: 2 kB\nPss: 2 kB\nSwapPss: 0 kB\n",
                         "Rss: 3 kB\nPss: 2 MB\nSwapPss: 0 kB\n",
                         "Rss: 3 kB\nPss: 2 kB\nSwapPss: -1 kB\n"}) assert(!add_rollup(invalid, total));
    assert(total.rss == 26 && total.pss == 16 && !total.swap);

    if (!isolated()) return 2;
    auto child = fixture(true);
    Sample one, two, denied;
    one.record(true, child);
    assert(!std::strcmp(one.status, "sampled") && one.processes == 1);
    auto helper = fixture(true);
    two.record(true, child);
    assert(!std::strcmp(two.status, "sampled") && two.processes == 2);
    auto restricted = fixture(false);
    denied.record(true, child);
    assert(!std::strcmp(denied.status, "unavailable") && denied.processes == 3);
    for (auto pid : {child, helper, restricted}) {
        assert(!kill(pid, SIGKILL));
        assert(waitpid(pid, nullptr, 0) == pid);
    }
}
