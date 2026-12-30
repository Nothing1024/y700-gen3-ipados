# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Verify control changes and steady-state SEE data on the existing host worker."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

MODEL = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sensor_standby54.py")))
CASES = r"""
static void checkText() {
    // Independent encoding, including the original truncation rule.
    char ref[96]{};
    unsigned pos=0;
    for (unsigned i=0;i<gSens.remoteCount && pos+4<sizeof(ref);++i) {
        auto &s=gSens.remote[i];
        int n=snprintf(ref+pos,sizeof(ref)-pos,"%s%x:%x",i?" ":"",s.service,s.instance);
        assert(n>0);
        pos+=n;
    }
    assert(!strcmp(ref,native_qrtr_text));
    assert(unsigned(native_qrtr_stats[9])==gSens.remoteCount);
}

static void service(unsigned kind, unsigned port, unsigned inst) {
    uint8_t pkt[52]{};
    put32(pkt,1); put32(pkt+4,kind); put32(pkt+8,7); put32(pkt+12,port);
    put32(pkt+20,20);
    auto *w=pkt+kQrtrHeader;
    put32(w,kind); put32(w+4,0x200+port); put32(w+8,inst);
    put32(w+12,7); put32(w+16,port);
    onQrtrRx(nullptr,pkt,sizeof(pkt));
    pump(); checkText();
}

int main() {
    unsigned wasted=0;
    for (unsigned n:{1u,8u,24u}) {
        init(); checkText();
        for (unsigned i=1;i<n;++i) service(kQrtrNewServer,100+i,i);
        if (n>1) {
            service(kQrtrNewServer,101,0xaa);
            service(kQrtrDelServer,101,0xaa);
            service(kQrtrNewServer,101,1);
        }
        assert(gSens.remoteCount==n);
        unsigned before=formatted;
        // Synthetic one-indication packets, 50+50+25+10 Hz for one minute.
        for (unsigned t=0;t<3000;++t) {
            now+=20;
            queue(kSensAccel); queue(kSensGyro);
            if (!(t%2)) queue(kSensMag);
            if (!(t%5)) queue(kSensAls);
            pump();
            checkText();
            assert(!gSens.rxCount && !gSens.rxDrops && gSens.qrtrResumes==resumes);
            assert(unsigned(native_qrtr_stats[1])==gSens.qrtrRx);
            assert(unsigned(native_qrtr_stats[2])==gSens.qrtrData);
            assert(unsigned(native_qrtr_stats[4])==gSens.qrtrTx);
            assert(gSens.qrtrData==resumes && !gSens.qrtrBad && !gSens.qrtrTxFail);
        }
        assert(emitted==7500 && reports && resumes==8100);
        assert(gSens.sens[kSensAls].events==600 && gSens.sscInds==8100);
        printf("services=%u packets=%u hex_fields=%u\n",n,resumes,formatted-before);
        wasted+=formatted-before;

        enqueue(kQrtrBye,55); pump(); checkText(); assert(!native_qrtr_text[0]);
        enqueue(kQrtrNewServer,55); pump(); checkText(); assert(native_qrtr_text[0]);
        onQrtrState(nullptr,0); pump(); checkText(); assert(!native_qrtr_text[0]);
        service(kQrtrNewServer,101,0xff);
        onQrtrState(nullptr,1); pump(); checkText(); assert(!native_qrtr_text[0]);
        enqueue(kQrtrNewServer,55); pump(); checkText(); assert(native_qrtr_text[0]);
        enqueue(kQrtrData,55); pump(); checkText(); assert(resumes==8101);
    }
    return wasted!=0;
}
"""


def source(pkg):
    src = MODEL["source"](pkg).split("int main()")[0]
    assert src.count("char digits[8];") == 1
    src = src.replace("char digits[8];", "++formatted; char digits[8];")
    return "#include <cstring>\nstatic unsigned formatted;\n" + src + CASES


class SensorIdle(unittest.TestCase):
    def test_data(self):
        pkg = MODEL["SEE"]["PACKAGE"]
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "services"
            subprocess.run([env.get("CXX","clang++"), "-DTB321FU_IPADOS27=1",
                            "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-const-variable", "-Wno-unused-variable", "-pthread",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", str(pkg), "-x", "c++", "-", "-o", str(exe)],
                           input=source(pkg), text=True, env=env, check=True, timeout=30)
            result = subprocess.run([str(exe)], cwd=d, env=env, capture_output=True,
                                    text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
