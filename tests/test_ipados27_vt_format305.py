# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the v21 prefix and v22 format marginals using only in-process stand-ins."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / "test_ipados27_vt_sync_delivery271.py"))
D, ENV = BASE["D"], BASE["ENV"]
PATCHES = D["PATCHES"]
FLAGS = ["clang++", "-std=gnu++20", "-O1", "-Wall", "-Werror", "-fsanitize=address,undefined",
         "-fno-sanitize-recover=all", "-DTB321FU_VT_SYNC271=1", "-I", PATCHES]
ENABLE = "-DTB321FU_VT_FORMAT305=1"


def once(text, old, new):
    if text.count(old) != 1:
        raise AssertionError(old)
    return text.replace(old, new)


def counter_harness():
    old = (HERE / "ipados27_vt_sync271.cpp").read_text()
    text = old[:old.index("struct Request {")]
    return text + r"""
struct Request {const void *newptr = nullptr; bool oldptr = false; size_t oldlen = 0, oldidx = 0;};
static uint32_t words[18];
static int capture(Request *req, const uint32_t *src, size_t bytes) {
    assert(!wantWrite && !req->newptr && (bytes == 48 || bytes == 72));
    ++copies;
    if (req->oldptr) {
        if (req->oldidx + bytes > req->oldlen) return ENOMEM;
        memcpy(words, src, bytes);
    }
    req->oldidx += bytes;
    return 0;
}
#define SYSCTL_HANDLER_ARGS (void *oidp, void *arg1, int arg2, Request *req)
#define SYSCTL_OUT(req, src, bytes) capture(req, src, bytes)
#include "Tb321fuVtSync271.inc"

int main() {
    using namespace tb_sync271;
    Request req{};
    auto read = [&]{return sysctl_tb321fu_vtsync(&tb321fu_vtsync_oid, nullptr, 0, &req);};
    timer = 94;
    assert(!arm());
#ifdef TB321FU_VT_FORMAT305
    noteFormat305(Pool, Video305);
#endif
    assert(read()==ENOENT && !copies);
    timer = 95;
    assert(arm() && read()==ENOENT && !copies);
    snapshot = true;
    note(Input, Ok);
    note(Mapped, Error);
#ifdef TB321FU_VT_FORMAT305
    noteFormat305(Input, Video305);
    noteFormat305(Mapped, Full305);
#endif
    // Distinct per-field totals. The prefix counts the existing outcomes,
    // which need not line up one for one with the format categories.
    for(unsigned i=0;i<6;i++) {
        const auto site = i<3 ? Pool : Sent;
        for(unsigned n=0;n<=i;n++) {
            note(site, Result((i+1)%3));
#ifdef TB321FU_VT_FORMAT305
            const Pixel305 kinds[] = {Video305, Full305, Other305};
            noteFormat305(site,kinds[i%3]);
#endif
        }
    }
    const uint32_t prefix[]={1,0,0, 3,1,2, 0,1,0, 6,4,5};
    for(unsigned len:{0u, 47u, 48u, 49u, 71u, 72u, 73u, 128u}) {
        req={nullptr,false,len,0}; assert(!read() && req.oldidx==48);
        req={nullptr,true,len,0};
        memset(words,0xff,sizeof words);
        const int rc=read();
        if(len<48){assert(rc==ENOMEM);continue;}
        assert(!rc && !memcmp(prefix,words,sizeof prefix));
#ifdef TB321FU_VT_FORMAT305
        if(len==72){
            assert(req.oldidx==72);
            for(unsigned i=0;i<6;i++) assert(words[12+i]==i+1);
            continue;
        }
#endif
        assert(req.oldidx==48);
        for(unsigned i=12;i<18;i++) assert(words[i]==UINT32_MAX);
    }
    req={nullptr,true,72,4}; assert(!read() && req.oldidx==52);
    const unsigned saved=copies;
    snapshot=false; req={nullptr,true,72,0}; assert(read()==ENOENT && copies==saved);
}
"""


def delivery_harness():
    text = BASE["HARNESS"]
    # Compare lengths and aggregate counters. No diagnostic message payloads.
    text = once(text, "assert(fwrite(bytes, 1, size, stdout) == size);", "")
    text = once(text, "static void snapshot() {", r"""
#ifdef TB321FU_VT_FORMAT305
static tb_sync271::Pixel305 selected=tb_sync271::Other305;
static unsigned seen[4][3];
void tb_sync271::noteFormat305(Site site,Pixel305 f) {
    assert((site==Pool || site==Sent) && f==selected && unsigned(f)<3);
    ++seen[site][f];
    const auto *after=seen[site], *before=observed[site];
    assert(after[0]+after[1]+after[2]==before[0]+before[1]+before[2]);
}
#endif
static void snapshot() {
    const size_t layout[]={sizeof(Mapped),sizeof(Session),__builtin_offsetof(Mapped,queued),
                           __builtin_offsetof(Mapped,memory)};
    assert(fwrite(layout,sizeof layout,1,stdout)==1);
    assert(fwrite(observed,sizeof observed,1,stdout)==1);
#ifdef TB321FU_VT_FORMAT305
    for(unsigned site=1;site<=3;site+=2){
        const auto *a=observed[site], *b=seen[site];
        assert(a[0]+a[1]+a[2]==b[0]+b[1]+b[2]);
    }
#endif
""")
    text = once(text, "    if (pool) {", r"""
    const unsigned variant=(serial-1u)%4u;
    auto &view=session.known[0].view;
    constexpr uint32_t formats[]={cc("420v"),cc("420f"),cc("x420"),cc("xf20")};
    view.format=pool ? formats[variant] : formats[0];
    session.captureP010=pool && variant>=2;
    session.captureStride=session.captureP010?4:2;
    for(auto &plane:view.plane) plane.bytesPerRow=session.captureStride;
    view.plane[1].offset=2*session.captureStride;
#ifdef TB321FU_VT_FORMAT305
    assert(m.format305==tb_sync271::Other305);
    selected=!pool || variant>=2 ? tb_sync271::Other305 :
             variant ? tb_sync271::Full305 : tb_sync271::Video305;
#endif
    if (pool) {""")
    text = once(text, "        ++expected[1][poolCode != 0];", r"""
        ++expected[1][poolCode != 0];
        // A later reply must not change the format already captured for this slot.
        session.replySurface.format=view.format=formats[(variant+1)%4];
#ifdef TB321FU_VT_FORMAT305
        assert(m.format305==selected);
#endif""")
    text = once(text, "    dropSurface(m);", r"""
    dropSurface(m);
#ifdef TB321FU_VT_FORMAT305
    assert(m.format305==tb_sync271::Other305);
#endif""")
    text = once(text, "    assert(serial == 36", r"""
#ifdef TB321FU_VT_FORMAT305
    for(unsigned k=0;k<3;k++) assert(seen[1][k] && seen[3][k]);
#endif
    assert(serial == 36""")
    return text


def stage(tmp):
    source = tmp / "VtHost.cpp"
    source.write_bytes(D["SOURCE"].read_bytes())
    for p in ("Tb321fuAv1Order.patch", "Tb321fuVtDelivery.patch", "Tb321fuHevcMain143.patch"):
        subprocess.run(["patch", "-s", "-F", "0", "-f", "-i", PATCHES / p, source],
                       cwd=tmp, env=ENV, check=True)
    anchor = "void decoderList(Client *c, const Header &h) {"
    text = once(source.read_text(), anchor, '#include "Tb321fuHevcMain143.inc"\n\n' + anchor)
    module = runpy.run_path(str(D["ROOT"] / "scripts/tb321fu_ipados27_vtsync.py"))
    source.write_text(module["stage_host"](text))
    name = Path("IOKit/IOMemoryDescriptor.h")
    stub = (D["STUBS"] / name).read_text()
    old = "int performOperation(int, uint64_t, uint64_t bytes) { ++flushes; flushed += bytes; return 0; }"
    (tmp / name).parent.mkdir()
    (tmp / name).write_text(once(stub, old, """int performOperation(int op, uint64_t off, uint64_t bytes) {
        extern int operation271(int, uint64_t, uint64_t);
        ++flushes; flushed += bytes; return operation271(op, off, bytes);
    }"""))
    return source


class Format305Test(unittest.TestCase):
    def test_counter_abi(self):
        with tempfile.TemporaryDirectory() as name:
            tmp = Path(name)
            for enabled in (False, True):
                exe = tmp / "count"
                subprocess.run([*FLAGS, *([ENABLE] if enabled else []), "-x", "c++", "-", "-o", exe],
                               cwd=tmp, env=ENV, input=counter_harness().encode(), check=True)
                subprocess.run([exe], cwd=tmp, env=ENV, check=True, timeout=10)

    @unittest.skipUnless(D["SOURCE"].is_file() and D["STUBS"], "requires staged QcomIris and vt-stub")
    def test_slot_lifetime_and_delivery(self):
        with tempfile.TemporaryDirectory() as name:
            tmp = Path(name)
            source = stage(tmp)
            test = tmp / "test.cpp"
            test.write_text(delivery_harness())
            outputs = []
            for enabled in (False, True):
                if enabled:
                    subprocess.run(["patch","-s","-F","0","-f","-i",PATCHES / "Tb321fuVtFormat305.patch",source],
                                   cwd=tmp, env=ENV, check=True)
                exe = tmp / "run"
                subprocess.run([*FLAGS, *([ENABLE] if enabled else []), "-DWITH_DELIVERY=1",
                                "-I",tmp,"-I",D["STUBS"],"-I",D["IRIS"] / "kernel",test,"-o",exe],
                               cwd=tmp, env=ENV, check=True)
                outputs.append([subprocess.check_output([exe, *args], cwd=tmp, env=ENV, timeout=10)
                                for args in ([], ["extended"])])
            self.assertTrue(all(outputs[0]))
            self.assertEqual(outputs[0], outputs[1])


if __name__ == "__main__":
    unittest.main()
