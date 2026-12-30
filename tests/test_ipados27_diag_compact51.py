# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compile the actual registration and perf paths against in-memory stand-ins."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

SOURCE = (Path(__file__).resolve().parents[1] / 'package/Tb321fuDiagSysctl.cpp').read_text()

# Frozen legacy order. The mock gives each kind/flag a distinct bit.
BITS = ('CTLTYPE_NODE CTLTYPE_STRING CTLTYPE_OPAQUE CTLTYPE_INT CTLTYPE_QUAD '
        'CTLFLAG_RW CTLFLAG_RD CTLFLAG_LOCKED CTLFLAG_ANYBODY CTLFLAG_OID2').split()
OIDS = """node|673|tb321fu|N|TB321FU live telemetry and control
snapshot|580|snapshot27|S,tb321fu_snapshot27|Timed iPadOS 27 SUM4, AUX5 and RAD1 records
sensor_counts|580|sensorcounts27|S,tb321fu_sensorcounts27|Timed iPadOS 27 sensor counts
load_history|580|loadhistory27|S,tb321fu_loadhistory27|Timed iPadOS 27 CPU counters
early|708|early27|S,tb321fu_early27|Timed iPadOS 27 SUM4, AUX5 and RAD1 at 5, 10, 15, 20 and 25 s
vtdelivery|580|vtdelivery27|S,tb321fu_vtdelivery27|Timed iPadOS 27 VideoToolbox delivery counters
vtfixture|580|vtsequence27|S,tb321fu_vtsequence27|Timed synthetic video fixture counters
vtfixture|580|vtfixture27|S,tb321fu_vtfixture27|Timed synthetic video fixture counters
telemetry|578|telemetry_json|A|TB321FU subsystem telemetry JSON
perf|578|perf|A|TB321FU subsystem detailed performance and peripheral report
control|546|control|A|TB321FU dynamic runtime control
fb_preview|580|fb_preview|S|TB321FU 800x1280 RGB24 hardware scanout framebuffer preview
lpm|936|lpm|I|TB321FU Low Power Mode ceiling toggle (0/1)
build_id|706|build_id|A|TB321FU embedded Git build identifier
touch_mode|936|touch_mode|I|TB321FU touch mode (0=Direct Touch, 1=Trackpad)
touch_rot|936|touch_rot|I|TB321FU touch gesture display rotation (0/90/180/270)
touch_action|578|touch_action|A|TB321FU queued multi-finger gesture action pop
touch_gestures|706|touch_gestures|A|TB321FU multi-finger touch gesture telemetry
charge_limit|936|charge_limit|I|TB321FU battery charge limit % (0=off, 60..100)
rtc_offset|688|rtc_offset|Q|TB321FU PMK8550 read-only RTC wall-clock offset (seconds)
rtc_seconds|712|rtc_seconds|IU|TB321FU PMK8550 raw hardware RTC seconds (read-only)
nightshift|936|nightshift|I|TB321FU hardware DPU PCC Night Shift warmth % (0..100)
vtraster|580|vtraster27|S,tb321fu_vtraster27|Timed iPadOS 27 VideoToolbox copy coverage""".splitlines()

PRE = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
struct sysctl_oid;
struct Req {};
#define SYSCTL_HANDLER_ARGS (sysctl_oid *oidp, void *arg1, int arg2, Req *req)
'''

INIT = r'''
struct sysctl_oid_list { unsigned n; };
struct sysctl_oid {
    sysctl_oid_list *oid_parent;
    int oid_number, oid_kind;
    void *oid_arg1;
    const char *oid_name;
    int (*oid_handler) SYSCTL_HANDLER_ARGS;
    const char *oid_fmt, *oid_descr;
    int oid_version;
};
static sysctl_oid_list tb321fu_children, sysctl__kern_children;
static sysctl_oid tb321fu_node_oid;
#define OID_AUTO (-1)
#define SYSCTL_OID_VERSION 17
#define SLIST_INIT(p) ((p)->n=0)
static void sysctl_register_oid(sysctl_oid *p) {
    const bool root = p==&tb321fu_node_oid;
    assert(p->oid_parent==(root ? &sysctl__kern_children : &tb321fu_children));
    assert(p->oid_arg1==(root ? &tb321fu_children : nullptr));
    assert(p->oid_version==SYSCTL_OID_VERSION && p->oid_number==OID_AUTO);
    int idx = root ? 0 : p->oid_handler(nullptr,nullptr,0,nullptr);
    assert(p==objects[idx] && (root ? !p->oid_handler : idx>0));
    printf("%d|%d|%s|%s|%s\n",idx,p->oid_kind,p->oid_name,p->oid_fmt,p->oid_descr);
}
'''


def init_program():
    items = list(dict.fromkeys(r.split('|')[0] for r in OIDS))
    defs = [f'#define {name} (1u << {i})' for i, name in enumerate(BITS)]
    for i, name in enumerate(items[1:], 1):
        defs.append(f'static sysctl_oid tb321fu_{name}_oid;')
        defs.append(f'int sysctl_tb321fu_{name}(sysctl_oid*,void*,int,Req*) {{return {i};}}')
    table = ','.join('&tb321fu_'+key+'_oid' for key in items)
    standin = INIT.replace('static void sysctl_register_oid', '\n'.join(defs) +
                           '\nstatic sysctl_oid *objects[]={' + table + '};\nstatic void sysctl_register_oid')
    start = SOURCE.index('#endif', SOURCE.index('static int sysctl_tb321fu_snapshot SYSCTL_HANDLER_ARGS')) + len('#endif')
    helper = SOURCE[start:SOURCE.index('}  // namespace', start)]
    start = SOURCE.index('extern "C" void\ntb321fu_diag_sysctl_init')
    registration = SOURCE[start:SOURCE.index('\tprintf("[TB321FU-DIAG]', start)]
    return PRE + standin + helper + registration + '}\nint main(){tb321fu_diag_sysctl_init();tb321fu_diag_sysctl_init();}\n'


REPORTS = """tb321fu_cpufreq_report tb321fu_thermal_report opd2404_rpmh_report
tb321fu_iris33_report tb321fu_wifi_power_report opd2404_wifi_sysctl_report tb321fu_bluetooth_report
tb321fu_adsp_report tb321fu_sensors_report tb321fu_audio_report tb321fu_battery_perf_report
tb321fu_rtc_perf_report tb321fu_power_idle_report tb321fu_dualc_report tb321fu_dp_report
tb321fu_dpu_pcc_report tb321fu_cam_report tb321fu_touch_gesture_report tb321fu_dpu_power_report""".split()

PERF = r'''
using tb321fu_perf_reporter_t = unsigned (*)(char *,size_t);
static unsigned fill;
static char *first;
template<unsigned N> static unsigned report(char *p,size_t room){
    if (N==0) first=p;
    assert(room>128 && p+room==first+16384);
    const unsigned n=N==0?fill:1;
    assert(n<room);
    memset(p,'A'+N,n);
    p[n]=0;
    return n;
}
static int sink(Req*, const char *buf,size_t n) {
    assert(n<=16384 && strlen(buf)+1==n);
    assert(fwrite(buf,1,n,stdout)==n);
    return 37;
}
static uint32_t opt_u32(const volatile uint32_t *p){return p?*p:0u;}
static void native_legacy_dpu_irq_stats(uint32_t *p){p[0]=19;}
#define SYSCTL_OUT sink
'''

SIZES = (1, 16110, 16111, 16127, 16128, 16254, 16255, 16256, 16383)


def perf_program():
    a = SOURCE.index('static tb321fu_perf_reporter_t gExtraReporters')
    code = SOURCE[a:SOURCE.index('static int\nsysctl_tb321fu_control', a)]
    # The callback variables in the fixture model the addresses of weak functions.
    for name in REPORTS:
        code = code.replace('&'+name+' &&', name+' &&')
    # In this fixture the optional display counters are always present.
    code = re.sub(r'(?<!opt_u32\()&native_\w+(?:\[0\])*(?= *(?:\?|&&|\)))', 'true', code)
    fields = re.findall(r'extern (volatile uint(?:32|64)_t native_(?:legacy|ufs)_\w+(?:\[\d+\])*) ', SOURCE)
    decls = ['static ' + f + ';' for f in fields if f.split()[2].split('[')[0] in code]
    decls += [f'static tb321fu_perf_reporter_t {fn};' for fn in REPORTS]
    main = ['int main(){', 'native_legacy_swap_rejected_count=1;',
            'for(unsigned mode=0;mode<3;mode++){']
    main += [f'{name}=({i}<3 || mode==0 || (mode==2 && {i}%2)) ? report<{i}> : nullptr;'
             for i, name in enumerate(REPORTS)]
    main += ['gExtraReporterCount=mode==0 ? 14 : mode==1 ? 0 : 5;']
    main += [f'gExtraReporters[{i}]=report<{19+i}>;' for i in range(12) if i != 2]
    main += ['const unsigned sizes[]={' + ','.join(map(str,SIZES)) + '};',
             'for(unsigned n:sizes){ fill=n; Req q{}; assert(sysctl_tb321fu_perf(nullptr,nullptr,0,&q)==37); }}}']
    return '\n'.join([PRE, PERF, *decls, code, *main])


def expected(mode, size):
    buf = ''
    def add(i):
        nonlocal buf
        if (i < 3 or mode == 0 or (mode == 2 and (i >= 19 or i % 2))) and len(buf)+128 < 16384:
            buf += chr(65+i)*(size if i == 0 else 1)
    for i in range(18):
        add(i)
    if len(buf)+256 < 16384:
        buf += ('TB321FU dpu-scanout: state=0x0 flips=0 maps=0 fail=0 late=0 max_latch_us=0 cpu_fb=0 gpu_wait=0 '
                'vblank_irq=(en=0 cnt=19 emp=0 storm=0 hit=0)\n')
    add(18)
    if len(buf)+256 < 16384:
        buf += ('TB321FU legacy-rej: cnt=1 reason=0 st=(0,0,0) opt=(0,0,0) dim=0x0 '
                'r0=(0,0,0,0) r1=(0,0,0,0) surf=0x0 fmt=0 pl=0 str=0\n')
    for i in range((12,0,5)[mode]):
        if i != 2:
            add(i+19)
    return (buf+'\0').encode()


def replay(source, flags=()):
    env = {k:v for k,v in os.environ.items() if k!='SDKROOT'}
    with tempfile.TemporaryDirectory() as root:
        exe = Path(root)/'test'
        subprocess.run(['clang++', '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        *flags, '-x', 'c++', '-', '-o', exe], env=env, text=True,
                       input=source, check=True, timeout=45)
        return subprocess.check_output([exe], env=env, timeout=10)


class Diagnostics(unittest.TestCase):
    def test_registration(self):
        keys = list(dict.fromkeys(r.split('|')[0] for r in OIDS))
        options = ['-DTB321FU_'+s+'=1' for s in ('IPADOS27','VT_FIXTURE','VT_SEQUENCE')]
        for count in range(4):
            with self.subTest(options=options[:count]):
                rows = []
                for row in OIDS:
                    key, rest = row.split('|',1)
                    if key == 'vtfixture':
                        if count < 2 or ('vtsequence27' in rest) != (count == 3):
                            continue
                    elif (1 <= keys.index(key) <= 5 or key == 'vtraster') and not count:
                        continue
                    rows.append(f'{keys.index(key)}|{rest}')
                self.assertEqual(replay(init_program(),options[:count]).decode().splitlines(),rows)

    def test_callbacks(self):
        actual = replay(perf_program()).split(b'\0')
        self.assertEqual(len(actual),3*len(SIZES)+1)
        for mode in range(3):
            for j, n in enumerate(SIZES):
                with self.subTest(mode=mode, fill=n):
                    self.assertEqual(actual[mode*len(SIZES)+j]+b'\0',expected(mode,n))


if __name__ == '__main__':
    unittest.main()
