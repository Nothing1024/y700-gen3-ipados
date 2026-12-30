# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Count completed NV12 row loops independently from frame delivery."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

D = runpy.run_path(str(Path(__file__).with_name("test_ipados27_delivery25.py")))
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}

COPY = D["HARNESS"].split("static Client client{};")[0] + r"""
static Client client{};
static Session session{};
static uint8_t picture[1472*1200];
static uint8_t target[1472*1200];
static unsigned visible, other;
static void counters() {
    uint32_t delivery[24], values[8];
    tb321fu_vt_delivery(delivery);
    tb321fu_vt_raster(values);
    const unsigned indices[] = {7,8,9,10,18,5};
    for (unsigned i=0; i<6; ++i) assert(values[i]==delivery[indices[i]]);
    assert(values[6]==visible && values[7]==other);
}
int main() {
    session.client=&client;
    session.captureWidth=1280;
    session.captureHeight=736;
    session.captureStride=1344;
    Mapped source{};
    source.bytes=picture;
    source.length=sizeof picture;
    for (unsigned i=0; i<sizeof picture; ++i) picture[i]=uint8_t(i*13u+(i>>12));
    SurfaceView out{};
    out.base=uintptr_t(target); out.size=sizeof target;
    out.planes=2; out.format=cc("420v");
    out.plane[0]={1280,720,32,1312};
    out.plane[1]={640,360,32+1312*720,1344};
    counters();
    for (unsigned n=0; n<12; ++n) {
        auto v=out;
        session.captureWidth=1280;
        session.captureHeight=736;
        session.captureStride=1344;
        bool full=false;
        switch(n) {
        case 0: full=true; break;
        case 1: v.plane[0].width=1278; break;
        case 2: v.plane[0].height=718; break;
        case 3: v.plane[1].width=639; break;
        case 4: v.plane[1].height=359; break;
        case 5: v.plane[0].bytesPerRow=1279; break;
        case 6: v.plane[1].bytesPerRow=1279; break;
        case 7: v.format=cc("420f"); break;
        case 8: session.captureHeight=704; break;
        case 9: session.captureWidth=1248; break;
        case 10: v.plane[0].height=736; v.plane[1].height=368;
                 v.plane[1].offset=32+1312*736; full=true; break;
        case 11: session.captureStride=1280; full=true; break;
        }
        memset(target,0x5a,sizeof target);
        copyFrame(&session,source,v);
        if (full) {
            ++visible;
            for(unsigned p=0; p<2; ++p) {
                auto &plane=v.plane[p];
                for(unsigned y=0;y<(p?360:720);++y) {
                    uint8_t *row=target+plane.offset+y*plane.bytesPerRow;
                    assert(!memcmp(picture+(y+p*session.captureHeight)*session.captureStride,row,1280));
                    for(unsigned x=1280; x<plane.bytesPerRow;++x) assert(row[x]==0x5a);
                }
            }
        } else ++other;
        counters(); counters();
    }
    uint32_t errors=vt_host_errors;
    out.base=0; // The host-only mapping stub returns no backing store.
    copyFrame(&session,source,out);
    assert(vt_host_errors==errors+1);
    counters();
    delivery::note(delivery::CopySent);
    delivery::note(delivery::DirectSent);
    delivery::guestReply(cc("Demt"),true,-12911,false);
    delivery::guestReply(cc("Demt"),false,0,false);
    counters();
    assert(visible==3 && other==9);
}
"""


class CopyDiagnostics(unittest.TestCase):
    @unittest.skipUnless(D["SOURCE"].is_file() and D["STUBS"], "requires staged TB321FU QcomIris and host stubs")
    def test_row_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "VtHost.cpp"
            source.write_bytes(D["SOURCE"].read_bytes())
            for patch in ("Tb321fuAv1Order.patch", "Tb321fuVtDelivery.patch"):
                subprocess.run(["patch", "-s", "-F", "0", "-f", "-i", D["PATCHES"] / patch, source],
                               cwd=tmp, env=ENV, check=True)
            exe = Path(tmp) / "copy"
            subprocess.run(["clang++", "-std=gnu++20", "-O1", "-Wall", "-Werror", "-x", "c++", "-",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", D["STUBS"], "-I", D["IRIS"] / "kernel", "-o", exe],
                           input=COPY.encode(), cwd=tmp, env=ENV, check=True)
            subprocess.run([exe], cwd=tmp, env=ENV, timeout=10, check=True)

    def test_live_read_only(self):
        diag = (D["ROOT"] / "package/Tb321fuDiagSysctl.cpp").read_text()
        begin = diag.index("static int sysctl_tb321fu_vtraster SYSCTL_HANDLER_ARGS")
        handler = diag[begin:diag.index("\n}", begin)+2]
        harness = r"""
#include <stdint.h>
#include <errno.h>
#include <cassert>
struct request { void *newptr; };
#define SYSCTL_HANDLER_ARGS (int oidp, int arg1, int arg2, struct request *req)
static bool live;
static unsigned calls;
static bool tb321fu_ipados27_snapshot(uint32_t *words) { words[191]=1; return live; }
static void tb321fu_vt_raster(uint32_t out[8]) { ++calls; out[7]=91; }
#define SYSCTL_OUT(req,buf,size) ((size)==32 && !(buf)[0] && (buf)[7]==91 ? 0 : EINVAL)
""" + handler + r"""
int main() {
    request req{};
    assert(sysctl_tb321fu_vtraster(0,0,0,&req)==ENOENT && !calls);
    live=true; req.newptr=&req;
    assert(sysctl_tb321fu_vtraster(0,0,0,&req)==EPERM && !calls);
    req.newptr=nullptr;
    assert(!sysctl_tb321fu_vtraster(0,0,0,&req) && calls==1);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/"live"
            subprocess.run(["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-x", "c++", "-", "-o", exe],
                           input=harness.encode(), cwd=tmp, env=ENV, check=True)
            subprocess.run([exe], cwd=tmp, env=ENV, timeout=5, check=True)


if __name__ == "__main__":
    unittest.main()

