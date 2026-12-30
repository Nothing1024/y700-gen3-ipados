// SPDX-License-Identifier: BSD-2-Clause-Patent
// Original silent calibration pattern derived from the board's motion/scene.c.
// Author at 960x540 in integer coordinates, then draw hard edges at native resolution.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

enum { W = 960*SCALE, H = 540*SCALE, N = W*H };
typedef struct { uint8_t y, u, v; } Color;
static const Color bars[10] = {
    {16,128,128}, {48,128,128}, {96,128,128}, {104,128,128}, {160,128,128}, {235,128,128},
    {122,72,128}, {122,184,128}, {122,128,72}, {122,128,184}
};

static Color scene(int x, int y, int f) {
    int i=x/80, j=y/60;
    Color c={40 + j*3 + ((i^j)&1)*6 + (x%80==0 || y%60==0)*12,
             140+((i+2*j)%4)*2, 117-((i+2*j)%4)*2};
    // Diagonal tread and an independently moving diamond cross stripe boundaries.
    int a=x-(-22+25*f), b=y-(395-13*f);
    if (a>=0 && a<210 && b>=0 && b<94) {
        c=(Color){170,86,79};
        if (a<4 || a>=206 || b<4 || b>=90) c=(Color){222,116,132};
        else if ((a+b/2+f*4)%42<16) c=(Color){126,94,83};
        if (b>32 && b<62 && a>8 && a<202) c=(Color){48,135,115};
        if (b>38 && b<56 && a>14 && a<196 && ((a-15)/14)%2==0) c=(Color){192,94,72};
    }
    int dx=x-(903-30*f), dy=y-(116+11*f), d=abs(dx)+abs(dy);
    if (d<82 && d>40) c=d>=76 || d<46 ? (Color){225,132,117} : (Color){144,172,69};
    if (abs(dx)<18 && abs(dy)<13) c=(Color){189,148,100};
    // A low-contrast tile trails a high-contrast ring that enters and leaves frame.
    int u=x-(-20+35*f), v=y-(121+19*(15-abs(f-15)));
    if (u>=-138 && u < -74 && abs(v)<34) c=(Color){95+((u+138)/8%2)*9,128,128};
    int rr=u*u+v*v;
    if (rr<67*67) {
        c=(Color){117,80,195};
        if (rr>61*61) c=(Color){222,121,133};
        else if (rr<31*31) c=(Color){61,128,128};
        if (abs(u)<4 || abs(v)<4) c=(Color){214,109,136};
    }
    // Neutral patches include the adjacent low-contrast pair at 96 and 104.
    if (y>=507 && y<533 && x>=30 && x<930) c=bars[(x-30)/90];
    // Fixed clock on top, frame-number Gray code immediately below on the left.
    if (y>=10 && y<26 && x>=30 && x<930) {
        int n=(x-30)/30;
        if ((x-30)%30<28) c=(Color){n==f ? 230 : n<f ? 111 : 48,128,128};
    }
    if (y>=32 && y<48 && x>=30 && x<130) {
        int bit=(x-30)/20;
        c=(Color){((f^(f>>1))>>bit)&1 ? 224 : 24,128,128};
    }
    return c;
}

int main(void) {
    static uint8_t buf[N*3/2];
    for (int f=0; f<FRAMES; ++f) {
        for (int y=0;y<H;y+=2) for (int x=0;x<W;x+=2) {
            Color c=scene(x/SCALE,y/SCALE,f);
            int p=y*W+x, k=(y/2)*(W/2)+x/2;
            buf[p]=buf[p+1]=buf[p+W]=buf[p+W+1]=c.y;
            buf[N+k]=c.u;
            buf[N+N/4+k]=c.v;
        }
        // Four stationary combs with one-, two-, four- and eight-pixel line widths.
        for (int y=32*SCALE;y<48*SCALE;++y) for (int x=0;x<256;++x)
            buf[y*W+W-30*SCALE-256+x] = ((x>>(x/64))&1) ? 216 : 32;
        // Contrast at the last visible row makes off-by-one bottom cropping observable.
        for (int x=0;x<W;++x) buf[(H-1)*W+x] = x < W/2 ? 220 : 26;
        if (fwrite(buf,1,sizeof buf,stdout)!=sizeof buf) return 1;
    }
    return fflush(stdout)!=0;
}
