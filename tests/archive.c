// Standalone tests of the bounded guest decoder. No port I/O or VM necessary.
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "../guest/archive.h"

static unsigned char body[MAX_ARCHIVE+512];
static size_t pos;
static unsigned int next_id;
static int calls;

static void entry(const char *name, unsigned int mode, const char *data) {
    unsigned int ino=strcmp(name,"TRAILER!!!") ? next_id++ : 0;
    size_t n=strlen(name)+1, bytes=strlen(data);
    assert(pos+110+n+bytes+6<sizeof(body));
    int len=snprintf((char *)body+pos,111,"070701%08x%08x%08x%08x%08x%08x%08x%08x%08x%08x%08x%08x%08x",
                    ino,mode,0u,0u,1u,0u,(unsigned int)bytes,0u,0u,0u,0u,(unsigned int)n,0u);
    assert(len==110);
    pos+=110;
    memcpy(body+pos,name,n);
    pos=(pos+n+3)&~(size_t)3;
    memcpy(body+pos,data,bytes);
    pos=(pos+bytes+3)&~(size_t)3;
}

static void start(void) {
    pos=0;
    next_id=55555;
    memset(body,0,sizeof(body));
    entry("task.json",0100444,"{}");
}

static size_t finish(void) {
    entry("TRAILER!!!",0100444,"");
    return (pos+511)&~(size_t)511;
}

static int inspect(const char *name, const unsigned char *data, size_t n, int dir) {
    const char *paths[]={"task.json","src/pkg","src/pkg/main.py"};
    const char *contents[]={"{}","","value = 42\n"};
    assert(calls<3 && !strcmp(name,paths[calls]));
    assert(dir==(calls==1) && n==strlen(contents[calls]));
    assert(!memcmp(data,contents[calls],n));
    ++calls;
    return 0;
}
static int deny(const char *name, const unsigned char *data, size_t n, int dir) {
    (void)name; (void)data; (void)n; (void)dir;
    return -1;
}

int main(void) {
    start();
    entry("src/pkg",0040555,"");
    size_t third=pos;
    entry("src/pkg/main.py",0100444,"value = 42\n");
    size_t len=finish();
    assert(!unpack(body,len,NULL));
    assert(!unpack(body,len,inspect) && calls==3);
    assert(unpack(body,len,deny));
    for (size_t i=0;i<len;++i) assert(unpack(body,i,NULL));
    assert(unpack(body,len+512,NULL));
    assert(unpack(body,sizeof(body),NULL));
    for (size_t offset=0;offset<110;++offset) {
        unsigned char prior=body[third+offset];
        body[third+offset]=255;
        assert(unpack(body,len,NULL));
        body[third+offset]=prior;
    }
    body[third+110+8]=0;
    assert(unpack(body,len,NULL));
    body[third+110+8]='m';
    assert(!unpack(body,len,NULL));
    body[len-1]=1;
    assert(unpack(body,len,NULL));
    body[len-1]=0;
    memcpy(body+third+94,"ffffffff",8);
    assert(unpack(body,len,NULL));
    memcpy(body+third+94,"00000010",8);
    memcpy(body+third+54,"ffffffff",8);
    assert(unpack(body,len,NULL));

    const char *bad[]={"task.json","../src/file","src/../init","src//foo","src/foo/",
        "src/dir/.git","src/dir/..","src/dir./x","src/file ","src/a\\b","/src/file","src/","src/./file",
        "src/a/b/c/d/e/f/g/h/i/j/k/l/m/n/o/p/q"};
    for (size_t i=0;i<sizeof(bad)/sizeof(*bad);++i) {
        start();
        entry(bad[i],0100444,"x");
        assert(unpack(body,finish(),NULL));
    }
    unsigned int modes[]={0120777,0100644,0104755,0010644,0060666,0040555};
    for (size_t i=0;i<sizeof(modes)/sizeof(*modes);++i) {
        start();
        entry("src/a.py",modes[i],"x");
        assert(unpack(body,finish(),NULL));
    }
    for (int count=0;count<=66;++count) {
        start();
        for (int i=0;i<count;++i) {
            char name[64];
            snprintf(name,sizeof(name),"src/test %d.ts",i);
            entry(name,0100444,"");
        }
        assert((unpack(body,finish(),NULL)==0)==(count>0 && count<=65));
    }
    char *file=malloc(131074);
    assert(file);
    memset(file,'a',131073);
    file[131073]=0;
    start();
    entry("src/large.py",0100444,file);
    assert(unpack(body,finish(),NULL));
    file[131072]=0;
    start();
    entry("src/large.py",0100444,file);
    assert(!unpack(body,finish(),NULL));
    free(file);
    puts("newc subset passed valid, truncated, oversized, metadata, path and write-failure checks");
    return 0;
}
