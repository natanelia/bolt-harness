// Strict decoder for the controller's bounded newc subset. Invoked only in
// Linux PID 1, in the empty root of a restored VM before spawning any child.
// Never extract a general cpio file or accept metadata supplied by a project.
#include <stdint.h>
#include <stddef.h>
#include <string.h>

#define MAX_ARCHIVE (512u * 1024u)

static int hex8(const unsigned char *s, uint32_t *v) {
    uint32_t x=0;
    for (size_t i=0;i<8;++i) {
        if (s[i]>='0' && s[i]<='9') x=x*16 + s[i]-'0';
        else if (s[i]>='a' && s[i]<='f') x=x*16 + s[i]-'a'+10;
        else return -1;
    }
    *v=x;
    return 0;
}

static int below_src(const char *name) {
    if (strncmp(name,"src/",4)) return 0;
    size_t part=0, depth=1;
    for (const char *s=name+4;*s;++s) {
        char c=*s;
        if (c=='/') {
            if (!part || s[-1]==' ' || s[-1]=='.' || ++depth>16) return 0;
            part=0;
            continue;
        }
        if ((!part && c=='.') || ++part>255) return 0;
        if (!(c>='a' && c<='z') && !(c>='A' && c<='Z') &&
            !(c>='0' && c<='9') && !strchr("-_. ",c)) return 0;
    }
    return part && name[strlen(name)-1]!=' ' && name[strlen(name)-1]!='.';
}

// Validate the complete archive once before writing. The same read-only
// buffer and parser are used on the second pass. All failures discard the VM.
typedef int (*install_file)(const char *, const unsigned char *, size_t, int);
static int unpack(const unsigned char *p, size_t n, install_file put) {
    size_t pos=0;
    uint32_t ino=55555, files=0;
    if (!n || n>MAX_ARCHIVE || n%512) return -1;
    while (n-pos>=110) {
        if (memcmp(p+pos,"070701",6)) return -1;
        pos+=6;
        uint32_t h[13];
        for (size_t i=0;i<13;++i,pos+=8) if (hex8(p+pos,&h[i])) return -1;
        if (h[2] || h[3] || h[4]!=1 || h[5] || h[7] || h[8] ||
            h[9] || h[10] || h[12]) return -1;
        size_t length=h[6], namesize=h[11];
        if (namesize<2 || namesize>389 || namesize>n-pos) return -1;
        const char *name=(const char *)(p+pos);
        if (name[namesize-1] || memchr(name,0,namesize-1)) return -1;
        pos+=namesize;
        while (pos%4) if (p[pos++]) return -1;
        if (length>n-pos || length>131072) return -1;
        if (!strcmp(name,"TRAILER!!!")) {
            if (h[0] || h[1]!=0100444 || length || files<2 || n-pos>=512) return -1;
            while (pos<n) if (p[pos++]) return -1;
            return 0;
        }
        int directory=h[1]==0040555;
        if (h[0]!=ino++ || (directory ? length!=0 : h[1]!=0100444)) return -1;
        if (!files) {
            if (directory || strcmp(name,"task.json") || !length || length>32768) return -1;
        } else if (!below_src(name)) return -1;
        if (!directory && ++files>66) return -1; // task, optional adapter, up to 64 sources
        if (put && put(name,p+pos,length,directory)) return -1;
        pos+=length;
        while (pos%4) if (p[pos++]) return -1;
    }
    return -1;
}
