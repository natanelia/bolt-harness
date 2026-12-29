/* The Wine carrier receives a tar stream on stdin. Give only the synthetic
 * console test its own terminal and return its process status to the lab. */
#define _GNU_SOURCE
#include <errno.h>
#include <pty.h>
#include <stdio.h>
#include <sys/wait.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc != 2 || argv[1][0] != '/') return 2;
    int master;
    int report = dup(STDOUT_FILENO);
    if (report < 0) return 2;
    /* A wedged console server must never hold the test container open. */
    alarm(60);
    setbuf(stdout, NULL);
    struct winsize size = {.ws_row = 40, .ws_col = 132};
    pid_t pid = forkpty(&master, NULL, NULL, &size);
    if (pid < 0) {
        perror("Test terminal unavailable");
        return 2;
    }
    if (!pid) {
        if (dup2(report, STDOUT_FILENO) < 0 || dup2(report, STDERR_FILENO) < 0) _exit(2);
        close(report);
        execl(argv[1], argv[1], "/tmp/home/console.exe", "Z:\\tmp\\home\\bh.exe", "--interrupt", (char *)NULL);
        _exit(127);
    }
    close(report);
    char buf[4096];
    size_t total = 0;
    for (;;) {
        ssize_t len = read(master, buf, sizeof buf);
        if (len < 0 && errno == EINTR) continue;
        if (len < 0 && errno != EIO) return 2;
        if (len <= 0) break;
        total += (size_t)len;
        if (total > 65536 || fwrite(buf, 1, (size_t)len, stdout) != (size_t)len) return 2;
    }
    close(master);
    int status;
    while (waitpid(pid, &status, 0) == -1) {
        if (errno != EINTR) return 2;
    }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 2;
}
