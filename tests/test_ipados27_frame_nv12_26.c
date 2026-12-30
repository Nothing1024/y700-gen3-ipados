// SPDX-License-Identifier: BSD-2-Clause-Patent
// Exercise the actual serial archive independently from the decoder and GPU.
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct {
    int64_t pts;
    int width, height, format, flags, decode_error_flags, linesize[3];
    uint8_t *data[3];
} AVFrame;
enum { AV_PIX_FMT_YUV420P=0, AV_FRAME_FLAG_CORRUPT=1 };
#include "TbFrameNV1227.h"

enum { W=1280, H=720, Y=W*H, Raw=Y*3/2, Band=W*180*3/2 };
_Static_assert(Band == TbNV12StripeBytes && sizeof tb_nv12_archive <= 134*1024, "Archive budget");
static uint8_t raw[Raw], expected[Band], checked[Band+2], before[sizeof tb_nv12_archive];
static uint8_t *base[3];
static AVFrame image={.width=W,.height=H,.format=AV_PIX_FMT_YUV420P};

static void input(unsigned frame, int pad) {
    image.pts=frame;
    for (int p=0;p<3;++p) {
        int w=p ? W/2 : W, h=p ? H/2 : H, stride=w+pad*(p+1);
        const uint8_t *src=raw+(p ? Y+(p-1)*(Y/4) : 0);
        base[p]=malloc((h-1)*stride+w+p+1);
        assert(base[p]);
        image.data[p]=base[p]+p+1;
        image.linesize[p]=stride;
        for (int y=0;y<h;++y) memcpy(image.data[p]+y*stride,src+y*w,w);
    }
}
static void drop(void) {
    for (int p=0;p<3;++p) {
        free(base[p]);
        image.data[p]=NULL;
    }
}
static void rejected(unsigned clip, unsigned frame, const AVFrame *f) {
    memcpy(before,&tb_nv12_archive,sizeof before);
    assert(!tb_nv12_save(clip,frame,f));
    assert(!memcmp(before,&tb_nv12_archive,sizeof before));
}
static void compare(unsigned clip, unsigned frame) {
    for (int stripe=3;stripe>=0;--stripe) {
        memcpy(expected,raw+stripe*180*W,180*W);
        for (int i=0;i<90*W/2;++i) {
            int offset=Y+stripe*90*(W/2)+i;
            expected[180*W+2*i]=raw[offset];
            expected[180*W+2*i+1]=raw[offset+Y/4];
        }
        memset(checked,0x5a,sizeof checked);
        assert(tb_nv12_stripe(clip,frame,stripe,checked+1,Band+(stripe&1)));
        assert(checked[0]==0x5a && checked[Band+1]==0x5a);
        assert(!memcmp(expected,checked+1,Band));
    }
}
static void malformed(void) {
    memset(checked,0x5a,sizeof checked);
    assert(!tb_nv12_stripe(0,0,0,NULL,Band));
    assert(!tb_nv12_stripe(0,0,0,checked+1,Band-1));
    assert(!tb_nv12_stripe(0,0,4,checked+1,Band));
    assert(!tb_nv12_stripe(0,1,0,checked+1,Band));
    assert(!tb_nv12_stripe(1,0,0,checked+1,Band));
    assert(!tb_nv12_stripe(2,0,0,checked+1,Band));
    assert(!tb_nv12_stripe(0,30,0,checked+1,Band));
    for (unsigned i=0;i<sizeof checked;++i) assert(checked[i]==0x5a);
    // A constant stripe has exactly one group and one run in each plane.
    assert(tb_nv12_archive.offset[1]==9);
    const unsigned invalid[][2]={{0,0},{0,181},{1,0},{2,6},{3,123},{4,0},{4,91},
                                 {5,0},{6,3},{7,7},{8,2}};
    for (unsigned i=0;i<sizeof invalid/sizeof invalid[0];++i) {
        unsigned n=invalid[i][0],old=tb_nv12_archive.bytes[n];
        tb_nv12_archive.bytes[n]=(uint8_t)invalid[i][1];
        if (n==1) tb_nv12_archive.bytes[2]=0;
        if (n==5) tb_nv12_archive.bytes[6]=0;
        assert(!tb_nv12_stripe(0,0,0,checked+1,Band));
        assert(checked[0]==0x5a && checked[Band+1]==0x5a);
        tb_nv12_archive.bytes[n]=(uint8_t)old;
        if (n==1) tb_nv12_archive.bytes[2]=5;
        if (n==5) tb_nv12_archive.bytes[6]=2;
    }
    for (unsigned i=0;i<11;++i) {
        if (i==9) continue;
        tb_nv12_archive.offset[1]=i;
        assert(!tb_nv12_stripe(0,0,0,checked+1,Band));
    }
    tb_nv12_archive.offset[1]=TbNV12Limit+1;
    assert(!tb_nv12_stripe(0,0,0,checked+1,Band));
    tb_nv12_archive.offset[1]=9;
    tb_nv12_archive.crc[0]^=1;
    assert(!tb_nv12_stripe(0,0,0,checked+1,Band));
    tb_nv12_archive.crc[0]^=1;
    compare(0,0);
}
static void synthetic(void) {
    assert(!tb_nv12_bytes(0)&&!tb_nv12_bytes(1)&&!tb_nv12_bytes(2));
    memset(raw,42,sizeof raw);
    input(0,11);
    rejected(0,0,NULL);rejected(0,1,&image);rejected(1,0,&image);
    rejected(2,0,&image);rejected(0,30,&image);
    for (unsigned p=0;p<3;++p) {
        uint8_t *data=image.data[p];
        int stride=image.linesize[p];
        image.data[p]=NULL;rejected(0,0,&image);image.data[p]=data;
        image.linesize[p]=(p?W/2:W)-1;rejected(0,0,&image);
        image.linesize[p]=16385;rejected(0,0,&image);
        image.linesize[p]=stride;
    }
    int *fields[]={&image.width,&image.height,&image.format,&image.flags,&image.decode_error_flags};
    for (unsigned i=0;i<sizeof fields/sizeof fields[0];++i) {
        *fields[i]^=1;rejected(0,0,&image);*fields[i]^=1;
    }
    image.pts=-1;rejected(0,0,&image);image.pts=0;
    assert(tb_nv12_save(0,0,&image)&&tb_nv12_bytes(0)==36);
    rejected(0,0,&image);drop();malformed();
    // An over-capacity first plane must leave the accepted frame intact.
    for (int x=0;x<Raw;++x) raw[x]=(uint8_t)(x*37u+(x/W)*53u);
    input(1,7);rejected(0,1,&image);drop();
    memset(raw,42,sizeof raw);compare(0,0);
    // Different run boundaries in both chroma planes and luma rows.
    for (int p=0;p<3;++p) {
        unsigned w=p?W/2:W,h=p?H/2:H,offset=p?Y+(p-1)*Y/4:0;
        for (unsigned y=0;y<h;++y) for (unsigned x=0;x<w;++x)
            raw[offset+y*w+x]=(uint8_t)((x/(33+11*p))*31+(y/(13+7*p))*61);
    }
    input(1,13);assert(tb_nv12_save(0,1,&image));drop();compare(0,1);
    // A full archive fails without dropping a stripe from any earlier frame.
    for (int y=0;y<H;++y) for (int x=0;x<W;++x) raw[y*W+x]=(uint8_t)(x/5);
    memset(raw+Y,100,Raw-Y);
    unsigned n=2;
    for (;;++n) {
        assert(n<60);
        input(n%30,n%2);
        if (tb_nv12_bytes(0)+tb_nv12_bytes(1)+3096>TbNV12Limit) {
            rejected(n/30,n%30,&image);drop();
            assert(!tb_nv12_stripe(n/30,n%30,0,checked,Band));
            break;
        }
        assert(tb_nv12_save(n/30,n%30,&image));drop();
    }
    for (unsigned i=2;i<n;++i) compare(i/30,i%30);
    memset(raw,42,sizeof raw);
    compare(0,0);
    // Retry the same ordinal with a different image that fills exactly
    // the remaining space. Each additional Y run costs 3 bytes, UV costs 4.
    unsigned room=TbNV12Limit-tb_nv12_bytes(0)-tb_nv12_bytes(1);
    assert(room>=44 && room<3096);
    unsigned pairs=(room-36)%3, single=(room-36-pairs*4)/3;
    for (unsigned y=0;y<180;++y) for (unsigned x=0;x<W;++x)
        raw[y*W+x]=(uint8_t)(x<single ? x : single);
    for (unsigned y=0;y<90;++y) for (unsigned x=0;x<W/2;++x)
        raw[Y+y*(W/2)+x]=(uint8_t)(x<pairs ? x : pairs);
    input(n%30,1);assert(tb_nv12_save(n/30,n%30,&image));drop();compare(n/30,n%30);
    assert(tb_nv12_bytes(0)+tb_nv12_bytes(1)==TbNV12Limit);
    ++n;
    input(n%30,0);rejected(n/30,n%30,&image);drop();
    compare((n-1)/30,(n-1)%30);
}
int main(int argc,char **argv) {
    (void)argv;
    if (argc==1) {synthetic();return 0;}
    for (unsigned n=0;n<60;++n) {
        assert(fread(raw,1,sizeof raw,stdin)==sizeof raw);
        unsigned clip=n/30,frame=n%30,used=tb_nv12_bytes(clip);
        input(frame,(n%3)*7);
        assert(tb_nv12_save(clip,frame,&image));drop();
        compare(clip,frame);
        printf("%u\n",tb_nv12_bytes(clip)-used);
    }
    assert(getchar()==EOF);
    for (unsigned i=240;i>0;--i) {
        unsigned n=i-1;
        assert(tb_nv12_stripe(n/120,(n/4)%30,n%4,checked,Band));
    }
    assert(tb_nv12_bytes(0)==3572 && tb_nv12_bytes(1)==96242);
    rejected(1,29,&image);
    return 0;
}
