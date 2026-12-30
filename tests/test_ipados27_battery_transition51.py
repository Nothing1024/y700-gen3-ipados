# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Simulate registry reads between ordinary battery writes on the iPadOS path."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


OBSERVER = r'''
static constexpr const char *keys[] = {
    kIOPMPSExternalConnectedKey, kIOPMPSIsChargingKey, kIOPMFullyChargedKey
};
static unsigned order[] = {0, 1, 2};
struct Tb321fuBattery : OSObject {
    unsigned registered=0, writes=0, reject=0, cancel=0;
    bool ignore=false;
    const char *skipStage=nullptr;
    // Reads may land after any successful single-key copy. The end state
    // must be exact. A legal intermediate triple is allowed during a change.
    int inspect() {
        int bits=0;
        for (unsigned k=0; k<3; ++k) {
            auto *v=getProperty(keys[k]);
            assert(v==kOSBooleanTrue || v==kOSBooleanFalse);
            if (v==kOSBooleanTrue) bits|=1<<k;
        }
        assert(!(bits&2) || ((bits&1) && !(bits&4)));
        for (auto *k:{"AppleRawExternalConnected","ExternalChargeCapable"})
            assert(!getProperty(k) || getProperty(k)==getProperty(keys[0]));
        assert(!getProperty("AdapterInfo") || matches("AdapterInfo",bits&1));
        return bits;
    }
'''

COPIES = r'''
        unsigned step=0;
        for (unsigned k:order) {
            if (auto *value=held.getObject(keys[k])) visible.flags[keys[k]]=value;
            if (registered) inspect();
            if (++step==cancel) return;
        }
        for (auto &p:held.flags) {
            if (!rejectAlias(p.first.c_str())) visible.flags[p.first]=p.second;
        }
        if (registered) inspect();
        // Also interrupt after the cable aliases have been copied.
        if (cancel==4) return;
'''

CHECKS = r'''
struct State {
    int status, online;
    int bits() const { return online | ((status==1)<<1) | ((status==4)<<2); }
    Tb321fuBatteryReading reading() const {
        return {{status,1,9900,4376000,online,2630,0,52,6550000,6321000},(1u<<TbFields)-1};
    }
};
static constexpr State states[]={{1,1},{2,1},{3,1},{4,1},{2,0},{3,0},{4,0}};

static void stable(Tb321fuBattery &b, State s, unsigned notices) {
    assert(b.registered==1 && !b.settingsChangedSinceUpdate && b.notifications==notices);
    assert(b.inspect()==s.bits());
    assert(b.getProperty("AppleRawExternalConnected")==b.getProperty(keys[0]));
    assert(b.getProperty("ExternalChargeCapable")==b.getProperty(keys[0]));
    assert(b.matches("AdapterInfo",s.online));
}

static void first(Tb321fuBattery &b, State s) {
    auto r=s.reading();
    assert(tb321fu_battery_percent(&r)==99 && b.publish(r,99));
    stable(b,s,1);
    b.writes=0;
}

static void recover(Tb321fuBattery &b, State s, unsigned notices) {
    assert(b.settingsChangedSinceUpdate && b.notifications==notices);
    if (b.registered) b.inspect();
    b.reject=b.cancel=0;
    b.skipStage=nullptr;
    for (unsigned i=0;i<4;++i) {
        assert(b.publish(s.reading(),99));
        stable(b,s,notices+1);
    }
}

int main() {
    unsigned trials=0, changes=0;
    do {
        for (auto a:states) for (auto b:states) {
            Tb321fuBattery normal;
            first(normal,a);
            const bool changed=a.bits()!=b.bits();
            for (unsigned i=0;i<2;++i) {
                assert(normal.publish(b.reading(),99));
                stable(normal,b,1u+unsigned(changed));
            }
            ++trials;
            if (changed) ++changes;
        }
    } while (std::next_permutation(order,order+3));
    assert(trials==294 && changes==228);
    do {
        for (auto a:states) for (auto b:states) {
            if (a.bits()==b.bits()) continue;
            unsigned n=unsigned(__builtin_popcount(unsigned(a.bits()^b.bits())));
            for (unsigned at=1; at<=n; ++at) {
                // Reject each required write or acknowledge it without copying.
                for (bool ignored:{false,true}) {
                    Tb321fuBattery p;
                    first(p,a);
                    p.reject=at;
                    p.ignore=ignored;
                    assert(!p.publish(b.reading(),99) && p.writes>=at);
                    assert(p.inspect()==a.bits());
                    recover(p,b,1);
                }
            }
            for (unsigned stop=1; stop<=4; ++stop) {
                // A second refusal during rollback may leave a legal third
                // state. Never claim success, notify, or skip the next retry.
                for (unsigned fail=0; fail<=n; ++fail) {
                    Tb321fuBattery p;
                    first(p,a);
                    p.cancel=stop;
                    p.reject=fail ? n+fail : 0;
                    assert(!p.publish(b.reading(),99) && p.writes>=p.reject);
                    if (!fail) assert(p.inspect()==a.bits());
                    recover(p,b,1);
                }
            }
        }
    } while (std::next_permutation(order,order+3));
    for (auto s:states) for (unsigned k=0; k<3; ++k) {
        Tb321fuBattery p;
        p.skipStage=keys[k];
        assert(!p.publish(s.reading(),99) && !p.registered);
        recover(p,s,0);
        Tb321fuBattery r;
        r.reject=k+1;
        assert(!r.publish(s.reading(),99) && !r.registered);
        recover(r,s,0);
    }
}
'''


def unit():
    # Reuse the host-only registry, the actual board publisher and its setters.
    src = runpy.run_path(str(ROOT / 'tests/test_ipados27_battery_current26.py'))['unit']()
    src = src[:src.index('void exercise(unsigned fault)')]
    old_flags = '''        for (auto &p:held.flags) {
            if (!rejectAlias(p.first.c_str())) visible.flags[p.first]=p.second;
        }'''
    edits = [
        ('struct Tb321fuBattery : OSObject {', OBSERVER),
        ('auto flag = value ? &yes : &no;',
         'if (skipStage && !strcmp(key,skipStage)) return;\n        auto flag = value ? &yes : &no;'),
        ('visible.flags[k]=v;', '''if (++writes==reject) return ignore;
        visible.flags[k]=v;
        if (registered) inspect();'''),
        ('assert(flags==kIOServiceSynchronous);', '++registered; assert(flags==kIOServiceSynchronous);'),
        (old_flags, COPIES),
    ]
    for old, new in edits:
        if src.count(old) != 1:
            raise AssertionError(f'Battery host fixture changed near {old!r}')
        src = src.replace(old, new)
    return '#include <algorithm>\n' + src + CHECKS


class BatteryTransitions(unittest.TestCase):
    def test_registry_interleavings_and_retry(self):
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'transitions'
            subprocess.run([env.get('CXX', 'clang++'), '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            '-DTB321FU_IPADOS27=1', '-DTB321FU_BATTERY_SNAPSHOT=0',
                            '-I', ROOT / 'package', '-x', 'c++', '-', '-o', exe],
                           input=unit(), text=True, cwd=tmp, env=env, check=True, timeout=45)
            subprocess.run([exe], cwd=tmp, env=env, check=True, timeout=15)


if __name__ == '__main__':
    unittest.main()
