// x86 guest PID 1 only. No host mounts, devices, network, or monitor.
// The standard QEMU fw_cfg file interface supplies one immutable input.
// Only the restoring instance has an input file. The builder has an initrd.
#include "archive.h"
#include <sys/io.h>
#include <sys/ioctl.h>

#define FW_PORT 0x510
#define HEADER 86u // "BOLT/1", 16 decimal epoch digits and 64 random bytes
#ifndef RNDRESEEDCRNG
#define RNDRESEEDCRNG _IO('R', 0x07)
#endif

static void fw_read(void *p, size_t n) {
    unsigned char *str=p;
    for (size_t i=0;i<n;++i) str[i]=inb(FW_PORT+1);
}
static uint32_t fw_word(void) {
    uint32_t v;
    fw_read(&v,sizeof(v));
    return __builtin_bswap32(v);
}
static uint32_t fw_select_input(void) {
    outw(0x19,FW_PORT);
    uint32_t count=fw_word();
    if (count>512) fail("directory");
    for (uint32_t i=0;i<count;++i) {
        uint32_t size=fw_word();
        uint16_t selector=fw_word()>>16;
        char name[56];
        fw_read(name,sizeof(name));
        if (!memcmp(name,"opt/bolt/input",sizeof("opt/bolt/input"))) {
            outw(selector,FW_PORT);
            return size;
        }
    }
    fail("missing-input");
    return 0;
}

static int install(const char *name, const unsigned char *data, size_t size, int directory) {
    // The archive can only create new regular files and directories under
    // the initially empty /src, plus /task.json. No links, devices or overwrites.
    if (directory) return mkdir(name,0555);
    int fd=open(name,O_WRONLY|O_CLOEXEC|O_CREAT|O_EXCL|O_NOFOLLOW,0444);
    if (fd<0) return -1;
    if (write(fd,data,size)!=(ssize_t)size) { close(fd); return -1; }
    return close(fd);
}

// A fixed selector keeps the checkpoint safe even if captured halfway
// through a port read. The variable firmware directory is read only after
// migration. The runtime never supplies a kernel or an initrd.
static uint32_t builder_has_initrd(void) {
    outw(0x0b,FW_PORT); // FW_CFG_INITRD_SIZE
    return fw_word()!=0;
}

static void bring_up(void) {
    if (chdir("/") || ioperm(FW_PORT,2,1)) fail("fw-open");
    if (!builder_has_initrd()) fail("builder");
    dprintf(1,"\nBOLT/BUILDER READY\n");
    do { usleep(10000); } while (builder_has_initrd());
    alarm(30);
    uint32_t length=fw_select_input();
    if (length<=HEADER || length>HEADER+MAX_ARCHIVE) fail("input-size");
    unsigned char header[HEADER];
    static unsigned char archive[MAX_ARCHIVE];
    fw_read(header,HEADER);
    fw_read(archive,length-HEADER);
    if (ioperm(FW_PORT,2,0)) fail("fw-close");
    if (memcmp(header,"BOLT/1",6)) fail("version");
    uint64_t epoch=0;
    for (size_t i=6;i<22;++i) {
        if (header[i]<'0' || header[i]>'9') fail("clock");
        epoch=epoch*10+header[i]-'0';
    }
    struct timespec now={.tv_sec=(time_t)epoch};
    if (!epoch || clock_settime(CLOCK_REALTIME,&now)) fail("clock");

    // Never start an interpreter with the builder's random stream.
    int fd=open("/dev/urandom",O_WRONLY|O_CLOEXEC);
    if (fd<0 || write(fd,header+22,64)!=64 || ioctl(fd,RNDRESEEDCRNG,0) || close(fd)) fail("reseed");
    memset(header,0,sizeof(header));
    if (unpack(archive,length-HEADER,NULL) || unpack(archive,length-HEADER,install)) fail("archive");
    memset(archive,0,length-HEADER);
}
