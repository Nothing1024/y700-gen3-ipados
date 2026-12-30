# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the board's coordinate transform and digitizer report in local memory."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "package"
MODEL = r"""
#include <cstdio>
#include <cstring>
#include "Tb321fuTouchBoard.h"
#include "Tb321fuNvtProtocol.h"
#include "Tb321fuIpados27Hid.h"

// Stock ABS_MT_POSITION_X/Y include both endpoints. ABS_MT_SLOT is 0..9.
static_assert(TB_TOUCH_MAX_X == 16000 && TB_TOUCH_MAX_Y == 25600 && TB_NVT_MAX_FINGERS == 10);
namespace edge { [[maybe_unused]] static uint32_t native_touch_hid_multi[3]; }
struct Wire {
    int prevIds[10]={-1,-1,-1,-1,-1,-1,-1,-1,-1,-1}, prevX[10]={}, prevY[10]={};
    uint8_t bytes[62]={};
    uint32_t seq=0;
    tb321fu_hid27::Delivery stats{0,0,0,0,0,0,tb321fu_hid27::noRetry};
    // TRANSFORM
    void send(const tb_nvt_pt_state &st, unsigned orient=0) {
        // CONTACTS
        const unsigned count=cnt;
        Wire *self=this;
        // PACK
        memcpy(bytes, report, sizeof report);
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        stats.complete(true,false,seq+2,seq,prevIds,prevX,prevY,nextIds,nextX,nextY,downCount,slot);
#endif
    }
    unsigned coord(unsigned pos) const { return bytes[pos]+256u*bytes[pos+1]; }
};

static unsigned expected(unsigned v,unsigned maximum) {
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    return v*32767/maximum;
#else
    return v>=maximum ? 32767 : v*32767/(maximum-1);
#endif
}
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"line %u: %s\n",__LINE__,#x); return 1; } } while(0)
int main() {
    for (unsigned o=0;o<8;++o) for (unsigned axis=0;axis<2;++axis) {
        Wire w;
        tb_nvt_pt_state s{};
        s.mask=1;
        for (unsigned p=0;p<=(axis?25600u:16000u);++p) {
            const unsigned x=axis?8000:p, y=axis?p:12800;
            s.slots[0]={uint16_t(x),uint16_t(y)};
            w.send(s,o);
            unsigned u=(o&4)?y*5/8:x, v=(o&4)?x*8/5:y;
            if (o&1) u=16000-u;
            if (o&2) v=25600-v;
            CHECK(w.bytes[0]==3 && w.bytes[1]==3 && w.bytes[2]==1 && w.bytes[61]==1);
            CHECK(w.coord(3)==expected(u,16000) && w.coord(5)==expected(v,25600));
        }
    }
    // The middle finger lifts first. A continuing contact changes report slot,
    // moves into the bottom band and then lifts at its last position.
    Wire w;
    tb_nvt_pt_state s{};
    s.mask=(1u<<1)|(1u<<4)|(1u<<9);
    s.slots[1]={0,25119}; s.slots[4]={8000,25121}; s.slots[9]={15999,25120};
    w.send(s);
    CHECK(w.bytes[61]==3 && w.bytes[2]==2 && w.bytes[8]==5 && w.bytes[14]==10);
    s.mask&=~(1u<<4);
    s.slots[9]={16000,25600};
    w.send(s);
    CHECK(w.bytes[61]==3 && w.bytes[7]==3 && w.bytes[8]==10);
    CHECK(w.coord(9)==32767 && w.coord(11)==32767);
    CHECK(w.bytes[13]==2 && w.bytes[14]==5 && w.coord(15)==expected(8000,16000));
    CHECK(w.coord(17)==expected(25121,25600));
    s.mask=0;
    w.send(s);
    CHECK(w.bytes[61]==2 && w.bytes[1]==2 && w.bytes[2]==2 && w.bytes[7]==2 && w.bytes[8]==10);
    CHECK(w.coord(5)==expected(25119,25600) && w.coord(9)==32767 && w.coord(11)==32767);
    for (int id:w.prevIds) CHECK(id==-1);
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    CHECK(w.stats.releases==3 && w.stats.bottom==1);
#endif
    return 0;
}
"""


def section(source, begin, end):
    first = source.index(begin)
    return source[first:source.index(end, first)]


def replay(package=PACKAGE, sanitize=False):
    hid = (package / "NativeHidInput.cpp").read_text()
    probe = (package / "Tb321fuTouchProbe.cpp").read_text()
    body = section(hid, "void touchSend(uint32_t retrySeq", "        IOReturn result=kIOReturnNoMemory;")
    code = MODEL.replace("// TRANSFORM", section(hid, "static unsigned transformCoordinate(",
                                                "// One finger set"))
    code = code.replace("// CONTACTS", section(probe, "int ids[TB_NVT_MAX_FINGERS], xs[", "if (gMailboxLock)"))
    code = code.replace("// PACK", body[body.index("unsigned char report[1+TOUCH_FINGERS"):])
    code = section(hid, "#define TOUCH_FINGERS ", "\n") + "\n" + code
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "contact-test"
        for args in ([], ["-DTB321FU_IPADOS27=1"]):
            subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-O2", "-Wall", "-Wextra",
                            "-Werror", *(["-fsanitize=address,undefined"] if sanitize else []),
                            *args, "-I", str(package), "-x", "c++", "-", "-o", out],
                           input=code, text=True, check=True, env=env, timeout=60)
            subprocess.run([out], check=True, env=env, timeout=20)


class TouchContacts(unittest.TestCase):
    def test_contacts(self):
        replay()


if __name__ == "__main__":
    unittest.main()
