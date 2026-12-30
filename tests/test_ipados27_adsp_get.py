# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the board ADSP send queue with synthetic GETs and no hardware."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PKG = Path(__file__).resolve().parents[1] / "package"
HOST = r"""
#include <cassert>
#include <cstdint>
#include <cstring>
#include "Tb321fuBatteryGet.h"
constexpr unsigned SHENG_ADSP_MAX_MESSAGE=1200, QCOM_GLINK_NAME=32, kEvSend=16;
enum { QcomGlinkOk, QcomGlinkAgain };
struct QcomGlinkChannel { bool up; unsigned intent_asked; } wire;
struct ShengAdspClient { void (*state)(void *, int); };
int gGlink, native_adsp_audio[8];
using IOLock=bool;
bool held, paused;
unsigned epoch, received, wakes, expectedField=TbStatus;
void IOLockLock(bool *p) { assert(p && !held); held=true; }
void IOLockUnlock(bool *p) { assert(p && held); held=false; }
void wake(unsigned bits) { assert(!held && bits==kEvSend); ++wakes; }
int qcom_glink_send(int *, QcomGlinkChannel *ch, const uint8_t *bytes, unsigned length) {
    assert(!held && ch==&wire && ch->up);
    if (paused) return QcomGlinkAgain;
    uint8_t get[TbMessage];
    assert(tb321fu_battery_get(get,expectedField)==length && !memcmp(bytes,get,length));
    ++received;
    return QcomGlinkOk;
}
// QUEUE
void notify(void *, int up) {
    // The battery callback can take its own lock. No send lock may be held.
    assert(!held && wire.up==bool(up));
    ++epoch;
}
void change(bool up) {
    wire.up=up;
    clientState(gClients,&wire,up);
}
int main() {
    auto &c=gClients[0];
    gClientCount=1;
    gClientLock=&held;
    static Message queue[kQueue];
    c.queue=queue;
    c.glink=&wire;
    c.client.state=notify;
    strcpy(c.name,"PMIC_RTR_ADSP_APPS");
    uint8_t status[TbMessage], online[TbMessage];
    assert(tb321fu_battery_get(status,TbStatus)==sizeof(status));
    assert(tb321fu_battery_get(online,TbOnline)==sizeof(online));
    change(true);
    assert(sheng_adsp_send(nullptr,status,sizeof(status))==-2);
    assert(sheng_adsp_send(&c,nullptr,sizeof(status))==-2);
    assert(sheng_adsp_send(&c,status,SHENG_ADSP_MAX_MESSAGE+1u)==-1);
    assert(!wakes && !c.count);
#if TB321FU_IPADOS27
    const unsigned first=epoch;
    // Saturate the queue with alternating scoped and ordinary sends.
    for (unsigned i=0;i<kQueue;++i) {
        if (i%2) assert(!sheng_adsp_send(&c,status,sizeof(status)));
        else assert(!tb321fu_adsp_send_battery_get(&c,online,sizeof(online),first));
    }
    assert(tb321fu_adsp_send_battery_get(&c,status,sizeof(status),first)==-1);
    assert(wakes==kQueue && c.count==kQueue);
    change(false);
    pumpSends();
    assert(!received);
    change(true);
    pumpSends();
    assert(received==kQueue/2 && !c.count);
    // Reconnect between the caller's last epoch check and actual enqueue.
    assert(tb321fu_adsp_send_battery_get(&c,online,sizeof(online),first)!=0);
    assert(!c.count && wakes==kQueue);
    // An accepted GET stalled by transport pressure must not cross a reset.
    paused=true;
    assert(!tb321fu_adsp_send_battery_get(&c,online,sizeof(online),epoch));
    pumpSends();
    assert(c.count==1);
    change(false);
    change(true);
    paused=false;
    pumpSends();
    assert(received==kQueue/2 && !c.count);
    // Same-generation retries keep the queued GET until it is accepted.
    expectedField=TbOnline;
    paused=true;
    assert(!tb321fu_adsp_send_battery_get(&c,online,sizeof(online),epoch));
    pumpSends();
    assert(c.count==1);
    paused=false;
    pumpSends();
    assert(received==kQueue/2+1 && !c.count);
#endif
    // Reuse every slot with ordinary messages. No old stamp may leak through.
    expectedField=TbStatus;
    const unsigned before=received;
    for (unsigned i=0;i<kQueue;++i) assert(!sheng_adsp_send(&c,status,sizeof(status)));
    change(false);
    change(true);
    pumpSends();
    assert(!held && !c.count && received==before+kQueue);
}
"""


def unit():
    code = (PKG / "Tb321fuAdsp.cpp").read_text()

    def part(start, end):
        pos = code.index(start)
        return code[pos:code.index(end, pos)]

    queue = (part("constexpr unsigned kClients =", "\n\nstruct Window") + "\n"
             + part("struct Message {", "} // namespace")
             + part("struct ShengAdspChannel {", "namespace {")
             + part("ShengAdspChannel gClients[", "Opd2404RpmhInfo gLcxInfo")
             + part("void clientState(", "void clientReceive(")
             + part("void noteChannel(", "bool attachIrqs(")
             + part("#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27\nstatic int enqueueAdsp(",
                    'extern "C" void tb321fu_adsp_start('))
    return HOST.replace("// QUEUE", queue)


class AdspGetQueue(unittest.TestCase):
    def test_scoped_and_ordinary_sends(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        for mobile in (True, False):
            with self.subTest(ipados=mobile), tempfile.TemporaryDirectory() as td:
                binary = Path(td) / "test"
                subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-O1", "-Wall", "-Wextra",
                                "-Werror", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                "-fno-omit-frame-pointer", f"-DTB321FU_IPADOS27={int(mobile)}",
                                "-I", str(PKG), "-x", "c++", "-", "-o", str(binary)],
                               input=unit(), env=env, text=True, cwd=td, check=True, timeout=30)
                subprocess.run([str(binary)], env=env, cwd=td, check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
