# SPDX-License-Identifier: BSD-2-Clause-Patent
"""C clock and C++ consumer with synthetic counters. No IOKit, media or audio endpoints."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from tb321fu_ipados27_audio_clock import INPUTS, stage

SOURCE = next((p for p in (ROOT / "drivers/NativeIOA2Audio",
                           (ROOT.parent / "refs/UniXNU/drivers/NativeIOA2Audio" if (ROOT.parent / "refs/UniXNU/drivers/NativeIOA2Audio").is_dir() else ROOT.parent / "refs-ipados27/UniXNU/drivers/NativeIOA2Audio"))
               if (p / "src/NativeIOA2Core.c").is_file()), None)

PROGRAM = r"""
#include <cassert>
#include <cstdint>
#include "NativeIOA2Audio.h"
#include "NativeIOA2Core.h"

static_assert(NATIVE_IOA2_RATE==48000 && NATIVE_IOA2_RING_FRAMES==4096);
static_assert(sizeof(NativeIOA2ClockState)==64);
constexpr uint64_t ring=NATIVE_IOA2_RING_FRAMES, period=480, ticks=400;
constexpr NativeIOA2Timebase tb={ticks,1};
constexpr NativeIOA2Slew board={1,{716,1126,1280}};
constexpr NativeIOA2Slew flat={0,{0,0,0}};

struct Replay {
    NativeIOA2ClockState st{};
    uint64_t sample=0, host=0;
    const NativeIOA2Slew *slew;
    explicit Replay(const NativeIOA2Slew *s) : slew(s) { native_ioa2_clock_reset(&st,1); }
    bool push(uint64_t now, uint64_t frame, bool timer=false) {
        uint64_t next=0, at=0;
        bool ok=timer ? native_ioa2_clock_tick(&st,&tb,slew,now,&next,&at) :
                        native_ioa2_clock_on_dma(&st,slew,frame,now,&next,&at);
        if (ok) {
            assert(next>sample && next%ring==0 && at>host);
            assert(at<=now || (host==now && at==now+1));
            sample=next;
            host=at;
        } else assert(!next && !at);
        return ok;
    }
};

void continuous(const NativeIOA2Slew *slew) {
    Replay r(slew);
    uint64_t wraps=0;
    // Check the bounded inverse against the original transition thresholds.
    for (uint64_t n=1;n<=24000;++n) {
        const uint64_t frames=n*period, now=1+ticks*frames;
        assert(!r.push(now,0,true));
        bool crossed=frames>=native_ioa2_slew_target_hw_frames(wraps+1,slew);
        assert(r.push(now,frames)==crossed);
        if (crossed) {
            ++wraps;
            assert(r.sample==wraps*ring);
            assert(r.host==1+ticks*native_ioa2_slew_target_hw_frames(wraps,slew));
        }
        assert(!r.st.dma_offset && r.st.wrap_count==wraps);
    }
}

void recovery(const NativeIOA2Slew *slew, bool delayed) {
    Replay r(slew);
    uint64_t frame=0, now=1;
    for (unsigned i=0;i<100;++i) {
        frame+=period;
        now+=period*ticks;
        r.push(now,frame);
    }
    for (unsigned i=0;i<64;++i) {
        // Some stalls defer notifications while the raw counter keeps running.
        // Others halt the raw counter, or restart it at zero.
        const unsigned gap=i==0?5000:300+10*(i%31);
        unsigned fallback=0;
        for (unsigned ms=5;ms<=gap;ms+=5) {
            now+=period*ticks/2;
            if (delayed) frame+=period/2;
            if (r.push(now,0,true)) {
                assert(ms>=250 && !r.st.dma_active);
                ++fallback;
            }
        }
        assert(fallback);
        if (i%3==1) frame=0;
        unsigned first=0;
        for (unsigned n=1;n<=100;++n) {
            frame+=period;
            now+=period*ticks;
            if (r.push(now,frame) && !first) first=n;
        }
        assert(first>=2 && first<=10);
    }
    // Repeated counter rollbacks without timer fallback must recover as well.
    for (unsigned i=0;i<64;++i) {
        frame=i;
        assert(!r.push(now+=period*ticks,frame));
        assert(r.st.dma_offset>0);
        unsigned first=0;
        for (unsigned n=1;n<=20;++n)
            if (r.push(now+=period*ticks,frame+=period) && !first) first=n;
        assert(first && first<=9);
    }
    native_ioa2_clock_reset(&r.st,now);
    assert(!r.st.dma_active && !r.st.dma_offset && !r.st.wrap_count);
    assert(!r.push(now-1,1));
}

void bounds() {
    Replay r(&flat);
    assert(!r.push(1,0));
    assert(r.push(100,ring));
    // Preserve the existing IOA2 tie break for two wraps at one host tick.
    assert(r.push(100,2*ring) && r.host==101);
    assert(!r.push(99,0) && !r.st.dma_offset && r.st.prev_dma_frames==2*ring);
    assert(!r.push(102,0) && r.st.dma_offset==2*ring);
    assert(!r.push(103,UINT64_MAX) && r.st.prev_dma_host==102);
    assert(r.push(104,ring) && r.sample==3*ring);
    Replay nearLimit(&flat);
    assert(!nearLimit.push(UINT64_MAX-1,0));
    assert(nearLimit.push(UINT64_MAX,ring) && nearLimit.host==UINT64_MAX);
    assert(!nearLimit.push(UINT64_MAX,2*ring));
    // These huge gaps must not loop once per wrap under the interrupt lock.
    Replay timer(&board);
    assert(timer.push(UINT64_MAX,0,true));
    assert(timer.sample>UINT64_C(1000000000000000));
    Replay large(&flat);
    assert(!large.push(1,0));
    assert(large.push(2,UINT64_MAX));
    assert(large.st.wrap_count==UINT64_MAX/ring-4);
    assert(!native_ioa2_clock_tick(nullptr,&tb,&flat,4,&r.sample,&r.host));
    assert(!native_ioa2_clock_on_dma(&r.st,&flat,1,105,nullptr,&r.host));
}

int main() {
    continuous(&flat);
    continuous(&board);
    recovery(&flat,false);
    recovery(&flat,true);
    recovery(&board,false);
    recovery(&board,true);
    bounds();
}
"""


@unittest.skipUnless(SOURCE, "requires the staged NativeIOA2Audio source tree")
class AudioClock(unittest.TestCase):
    def test_replay_c_core_from_cpp(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            staged = stage(SOURCE, out)
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            flags = ["-Wall", "-Wextra", "-Werror", "-O1", "-fsanitize=address,undefined",
                     "-fno-sanitize-recover=all", "-fno-omit-frame-pointer",
                     "-I", str(out), "-I", str(SOURCE / "include")]
            subprocess.run(["clang", "-std=c11", *flags, "-c", str(staged), "-o", "clock.o"],
                           cwd=temp, env=env, check=True, timeout=30)
            subprocess.run(["clang++", "-std=c++17", *flags, "clock.o", "-x", "c++", "-", "-o", "test"],
                           input=PROGRAM, text=True, cwd=temp, env=env, check=True, timeout=30)
            subprocess.run([str(out / "test")], cwd=temp, env=env, check=True, timeout=10)

    def test_pinned_inputs_and_isolated_repeatable_outputs(self):
        with tempfile.TemporaryDirectory() as temp:
            src, out = Path(temp) / "source", Path(temp) / "staged"
            for name in INPUTS:
                (src / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(SOURCE / name, src / name)
            with self.assertRaises(ValueError):
                stage(src, src / "include")
            self.assertEqual(stage(src, out), out.resolve() / "NativeIOA2Core.c")
            pair = {p.name: p.read_bytes() for p in out.iterdir()}
            self.assertEqual(set(pair), {"NativeIOA2Core.h", "NativeIOA2Core.c"})
            stage(src, out)
            for name, digest in INPUTS.items():
                path = src / name
                data = path.read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                path.write_bytes(data + b"\n")
                with self.subTest(name=name), self.assertRaises(ValueError):
                    stage(src, out)
                path.write_bytes(data)
            self.assertEqual(pair, {p.name: p.read_bytes() for p in out.iterdir()})


if __name__ == "__main__":
    unittest.main()
