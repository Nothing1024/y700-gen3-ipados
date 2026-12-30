// SPDX-License-Identifier: BSD-2-Clause-Patent
// Synthetic 1280x720, 30 Hz BT.709 video-range I420. No external inputs.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
enum {W=1280,H=720,F=30};
typedef struct {int y,u,v;} Color;
static const Color palette[]={
    {16,128,128},{48,128,128},{96,128,128},{160,128,128},{235,128,128},
    {122,72,128},{122,184,128},{122,128,72},{122,128,184},{122,128,128}
};
static Color scene(int x,int y,int f) {
    int i=x/64,j=y/60, a=x%64,b=y%60;
    int grid=(a<2 || b<2), m=(((i^j)&1)*5 + ((i*7+j*3)%4)*2);
    int l=33 + 3*(y/90)+m+grid*14;
    Color c={l,142+((i+2*j)%5)*2,117-((i+2*j)%4)*2};
    if((a==31||a==32)&&(b>=26 && b<34))c.y+=18;
    if((b==29||b==30)&&(a>=28 && a<36))c.y+=18;
    if((a<8&&b<8)&&(i+j)%3==0)c=(Color){105,142,87};
    // Subtle static diagonal calibration rails and four stripe dividers.
    if((x+2*y)%224<3)c.y+=13;
    if(y%180==0||y%180==179)c=(Color){105,136,110};
    // A moving tread intersects each band; it starts at the lower edge.
    int tx=x-(-54+37*f),ty=y-(654-23*f);
    if(0<=tx&&tx<286&&0<=ty&&ty<118){
        c=(Color){170,86,79};
        if(tx<5||tx>=281||ty<5||ty>=113)c=(Color){222,116,132};
        else if((tx+ty/2+f*6)%46<20)c=(Color){126,94,83};
        if(ty>40&&ty<78&&tx>11&&tx<275)c=(Color){48,135,115};
        if(ty>47&&ty<71&&tx>17&&tx<269&&((tx-17)/18)%2==0)c=(Color){192,94,72};
    }
    // Counter-moving hollow diamond, coloured rims and non-square centre.
    int dx=x-(1225-39*f),dy=y-(175+13*f);
    int d=abs(dx)+abs(dy);
    if(d<111&&d>55)c=d>=103||d<62?(Color){225,132,117}:(Color){144,172,69};
    if(abs(dx)<24&&abs(dy)<17)c=(Color){189,148,100};
    // Fast clipped annulus, alternate horizontal direction within the body.
    int u=x-(-24+47*f),v=y-(185+25*(15-abs(f-15)));
    int rr=u*u+v*v;
    if(rr<94*94) {
        c=(Color){117,80,195};
        if(rr>87*87)c=(Color){222,121,133};
        else if(rr<39*39)c=(Color){61,128,128};
        else if(rr<46*46 || (v+110+3*f)%31<5)c=(Color){175,50,165};
        if(abs(u)<7||abs(v)<7)c=(Color){214,109,136};
    }
    // Fixed neutral and chroma references. Moving stepped time index above.
    if(y>=680&&y<708&&x>=40&&x<1240)c=palette[(x-40)/120];
    if(y>=12&&y<24&&x>=40&&x<1240&&x%40<36) {
        int n=(x-40)/40;
        c=n==f?(Color){233,128,128}:n<f?(Color){122,103,100}:(Color){72,134,123};
    }
    return c;
}
int main(void) {
    static uint8_t buf[W*H*3/2];
    for(int f=0;f<F;f++){
        for(int y=0;y<H;y+=2)for(int x=0;x<W;x+=2) {
            int su=0,sv=0;
            for(int i=0;i<4;i++) {
                int col=x+(i&1),row=y+(i>>1);
                Color c=scene(col,row,f);
                buf[row*W+col]=(uint8_t)c.y; su+=c.u;sv+=c.v;
            }
            int pos=(y/2)*(W/2)+(x/2);
            buf[W*H+pos]=(su+2)/4;
            buf[W*H*5/4+pos]=(sv+2)/4;
        }
        if(fwrite(buf,1,sizeof buf,stdout)!=sizeof buf)return 2;
    }
}
