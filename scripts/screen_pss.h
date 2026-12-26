// Optional post-screen sampling for the isolated Linux PTY benchmark.
#pragma once

#include <algorithm>
#include <array>
#include <cerrno>
#include <charconv>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <dirent.h>
#include <fcntl.h>
#include <linux/magic.h>
#include <string_view>
#include <sys/stat.h>
#include <sys/vfs.h>
#include <unistd.h>

namespace screen_pss {

using Clock = std::chrono::steady_clock;
using KiB = std::uint64_t;
struct Totals { KiB rss{}, pss{}, swap{}; };

// A fresh bwrap --unshare-all --proc /proc gives init PID 1, then this
// launcher PID 2. Check the mount and namespace before enumerating anything.
struct Inventory {
    using Entry = std::pair<pid_t, ino_t>;
    std::array<Entry, 128> entries{};
    int count{};

    bool read() {
        DIR* dir = opendir("/proc");
        if (!dir) return false;
        bool init = false, launcher = false;
        errno = 0;
        while (auto* entry = readdir(dir)) {
            const char* name = entry->d_name;
            if (*name < '0' || *name > '9') continue;
            pid_t id{};
            const char* end = name + std::strlen(name);
            auto result = std::from_chars(name, end, id);
            if (result.ec != std::errc{} || result.ptr != end || !entry->d_ino ||
                count == static_cast<int>(entries.size())) {
                closedir(dir);
                return false;
            }
            if (id == 1) init = true;
            else if (id == 2) launcher = true;
            else entries[count++] = {id, entry->d_ino};
        }
        bool ok = errno == 0 && init && launcher;
        closedir(dir);
        std::sort(entries.begin(), entries.begin() + count);
        return ok;
    }
};

inline bool isolated() {
    struct statfs fs{};
    char self[2];
    Inventory before;
    return getpid() == 2 && getppid() == 1 && !statfs("/proc", &fs) && fs.f_type == PROC_SUPER_MAGIC
        && readlink("/proc/self", self, sizeof self) == 1 && self[0] == '2'
        && before.read() && !before.count;
}

// Only consume complete rollup counters. Missing SwapPss withholds the sample.
inline bool add_rollup(std::string_view body, Totals& total) {
    Totals row;
    unsigned mask = 0;
    while (!body.empty()) {
        auto n = body.find('\n');
        if (n == body.npos) return false;
        auto line = body.substr(0, n);
        body.remove_prefix(n + 1);
        auto key = line.substr(0, line.find(':'));
        unsigned bit = key == "Rss" ? 1 : key == "Pss" ? 2 : key == "SwapPss" ? 4 : 0;
        if (!bit) continue;
        if ((mask & bit) || key.size() == line.size()) return false;
        mask |= bit;
        line.remove_prefix(key.size() + 1);
        while (line.starts_with(' ')) line.remove_prefix(1);
        KiB value{};
        auto result = std::from_chars(line.begin(), line.end(), value);
        if (result.ec != std::errc{} || std::string_view(result.ptr, line.end()) != " kB" ||
            value > (KiB{1} << 45)) return false;
        if (bit == 1) row.rss = value;
        else if (bit == 2) row.pss = value;
        else row.swap = value;
    }
    if (mask != 7 || !row.pss || row.pss > row.rss) return false;
    total.rss += row.rss;
    total.pss += row.pss;
    total.swap += row.swap;
    return true;
}

inline bool measure(Inventory::Entry entry, Totals& total) {
    char path[32];
    std::snprintf(path, sizeof path, "/proc/%d", entry.first);
    int dir = open(path, O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC | O_PATH);
    if (dir < 0) return false;
    struct stat info{};
    int fd = -1;
    if (!fstat(dir, &info) && info.st_ino == entry.second)
        fd = openat(dir, "smaps_rollup", O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    close(dir);
    if (fd < 0) return false;
    char data[4096], extra;
    auto bytes = read(fd, data, sizeof data);
    bool complete = bytes > 0 && read(fd, &extra, 1) == 0;
    close(fd);
    return complete && add_rollup({data, static_cast<std::size_t>(bytes)}, total);
}

struct Sample {
    const char* status = "scope";
    int processes = -1;
    Totals total{};
    long long elapsed_ns{};

    void record(bool scoped, pid_t child) {
        if (!scoped) return;
        auto start = Clock::now();
        status = collect(start, child);
        elapsed_ns = std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - start).count();
    }

    // This is a running sample. Matching inventories cannot detect a helper
    // that starts and exits entirely between the two reads.
    const char* collect(Clock::time_point start, pid_t child) {
        Inventory before, after;
        if (!before.read()) return "unavailable";
        processes = before.count;
        auto deadline = start + std::chrono::milliseconds(250);
        bool found = false, complete = true;
        for (int i = 0; i < processes; ++i) {
            if (Clock::now() > deadline) return "unavailable";
            if (before.entries[i].first == child) found = true;
            if (!measure(before.entries[i], total)) {
                complete = false;
                break;
            }
        }
        if (!after.read()) return "unavailable";
        if (before.entries != after.entries) return "changed";
        return found && complete && Clock::now() <= deadline ? "sampled" : "unavailable";
    }

    void emit() const {
        std::fprintf(stderr, "\"pss\":{\"status\":\"%s\",\"elapsed_ns\":%lld,\"processes\":", status, elapsed_ns);
        if (processes < 0) std::fputs("null", stderr);
        else std::fprintf(stderr, "%d", processes);
        if (!std::strcmp(status, "sampled"))
            std::fprintf(stderr, ",\"rss_kib\":%llu,\"pss_kib\":%llu,\"swap_pss_kib\":%llu}",
                         (unsigned long long)total.rss, (unsigned long long)total.pss, (unsigned long long)total.swap);
        else std::fputs(",\"rss_kib\":null,\"pss_kib\":null,\"swap_pss_kib\":null}", stderr);
    }
};
} // namespace screen_pss
