/* Type one Ctrl+C into the test process's own newly created terminal,
 * after it has displayed the read plan. No host terminal is involved. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pty.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc != 2 || argv[1][0] != '/' || mkdir("input", 0700)) return 2;
    FILE *file = fopen("input/line.md", "wx");
    if (!file) return 2;
    for (unsigned i = 0; i < 32768; ++i)
        if (fwrite("aaaaaaaaaaaaaaa ", 1, 16, file) != 16) return 2;
    if (fclose(file)) return 2;
    alarm(60);
    setbuf(stdout, NULL);
    int master;
    struct winsize size = {.ws_row = 40, .ws_col = 512};
    pid_t pid = forkpty(&master, NULL, NULL, &size);
    if (pid < 0) {
        perror("Test terminal unavailable");
        return 2;
    }
    if (!pid) {
        execl(argv[1], argv[1], "/tmp/home/bh.exe", "--json", "--state", "private",
              "ask", "--base", "input", "--path", "line.md", "--limit", "1",
              "--query", "a", "--query", "aa", "--query", "aaa", "--query", "aaaa",
              "--query", "aaaaa", "--query", "aaaaaa", "--query", "aaaaaaa", "--query", "aaaaaaaa",
              (char *)NULL);
        _exit(127);
    }
    char buf[16385];
    size_t used = 0;
    int sent = 0;
    while (used + 1 < sizeof buf) {
        ssize_t n = read(master, buf + used, sizeof buf - used - 1);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0 && errno != EIO) return 2;
        if (n <= 0) break;
        if (fwrite(buf + used, 1, (size_t)n, stdout) != (size_t)n) return 2;
        used += (size_t)n;
        buf[used] = 0;
        if (!sent && strstr(buf, "\"event\":\"plan\"") && strchr(buf, '}')) {
            if (write(master, "\003", 1) != 1) return 2;
            sent = 1;
        }
    }
    close(master);
    int status;
    while (waitpid(pid, &status, 0) == -1) {
        if (errno != EINTR) return 2;
    }
    if (!WIFEXITED(status)) return 2;
    printf("\ninterrupt   exit %d   control character sent %d\n", WEXITSTATUS(status), sent);
    if (!sent || WEXITSTATUS(status) != 130 || used+1 >= sizeof buf || access("private", F_OK)==0)
        return 2;
    puts("CONSOLE-PASS");
    return 0;
}
