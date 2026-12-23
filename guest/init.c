// Minimal Linux guest PID 1. Only this supervisor owns the serial console.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/reboot.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>
#include <unistd.h>
#include <time.h>

static uint64_t uptime_us(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_BOOTTIME, &t)) _exit(125);
    return (uint64_t)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}

static void shutdown_now(void) {
    reboot(RB_POWER_OFF);
    reboot(RB_AUTOBOOT);
    _exit(125);
}
static void fail(const char *stage) {
    dprintf(1, "\nBOLT/1 ERROR %s\n", stage);
    shutdown_now();
}
static void timeout(int sig) {
    (void)sig;
    static const char msg[] = "\nBOLT/1 ERROR wall\n";
    (void)write(1, msg, sizeof(msg)-1);
    shutdown_now();
}
static void bound(int which, rlim_t n) {
    struct rlimit r = {n,n};
    if (setrlimit(which,&r)) _exit(124);
}

#ifdef BOLT_CHECKPOINT
#include "checkpoint.h"
#endif

int main(void) {
    if (getpid()!=1) return 125;
    signal(SIGALRM, timeout);
    alarm(30);
    if (mount("proc","/proc","proc",MS_NOSUID|MS_NODEV|MS_NOEXEC|MS_RDONLY,NULL)) fail("proc");
    if (mount("tmpfs","/tmp","tmpfs",MS_NOSUID|MS_NODEV|MS_NOEXEC,"size=4m,mode=1777")) fail("tmpfs");
    if (mknod("/dev/null", S_IFCHR|0666,makedev(1,3)) && errno!=EEXIST) fail("null");
    if (mknod("/dev/urandom", S_IFCHR|0444,makedev(1,9)) && errno!=EEXIST) fail("random");
    if (chmod("/dev/console",0600)) fail("console");
#ifdef BOLT_CHECKPOINT
    bring_up();
#endif
    if (chmod("/task.json",0444)) fail("input");
    int pipefd[2];
    if (pipe2(pipefd,O_CLOEXEC)) fail("pipe");
    uint64_t start=uptime_us();
    pid_t child=fork();
    if (child<0) fail("fork");
    if (child==0) {
        close(pipefd[0]);
        int null=open("/dev/null",O_RDWR);
        if (null<0 || dup2(null,0)<0 || dup2(pipefd[1],1)<0 || dup2(null,2)<0) _exit(125);
        close(null);
        close(pipefd[1]);
        if (clearenv() || setenv("LANG","C.UTF-8",1) || setenv("HOME","/tmp",1)) _exit(125);
        bound(RLIMIT_NPROC,16);
        bound(RLIMIT_NOFILE,64);
        bound(RLIMIT_FSIZE,131072);
        bound(RLIMIT_CORE,0);
        bound(RLIMIT_CPU,14);
        bound(RLIMIT_AS, 2147483648UL);
        if (setgroups(0,NULL) || setgid(65534) || setuid(65534) ||
            prctl(PR_SET_NO_NEW_PRIVS,1,0,0,0) || chdir("/tmp")) _exit(125);
        if (access("/driver.py",F_OK)==0) {
            execl("/usr/bin/python3","python3","-I","-S","-B","/driver.py",(char *)0);
        } else {
            execl("/usr/bin/node","node","--no-warnings","--experimental-strip-types","--disable-wasm-trap-handler","--max-old-space-size=48","/driver.cjs",(char *)0);
        }
        _exit(126);
    }
    close(pipefd[1]);
    static char buf[65537];
    size_t used=0;
    for (;;) {
        ssize_t n=read(pipefd[0],buf+used,sizeof(buf)-used);
        if (n<0) fail("read");
        if (!n) break;
        used+=(size_t)n;
        if (used>=sizeof(buf)) fail("output-limit");
    }
    int status=0;
    struct rusage r={0};
    if (wait4(child,&status,0,&r)!=child) fail("wait");
    uint64_t end=uptime_us();
    if (!WIFEXITED(status)) fail("signal");
    if (WEXITSTATUS(status)) {
        dprintf(1,"\nBOLT/1 EXIT %d\n",WEXITSTATUS(status));
        shutdown_now();
    }
    // Any unexpected helper process prevents acceptance.
    if (waitpid(-1,&status,WNOHANG)!=-1 || errno!=ECHILD) fail("descendants");
    if (!used || memchr(buf,'\n',used) || memchr(buf,'\r',used)) fail("framing");
    dprintf(1,"\nBOLT/1 METRICS %llu %llu %ld\n",(unsigned long long)start,
            (unsigned long long)(end-start),r.ru_maxrss);
    dprintf(1,"BOLT/1 OK %zu\n",used);
    if (write(1,buf,used)!=(ssize_t)used) fail("write");
    dprintf(1,"\nBOLT/1 END\n");
    shutdown_now();
}
