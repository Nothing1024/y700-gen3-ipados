# SPDX-License-Identifier: BSD-2-Clause-Patent
"""CoreVideo transfer-only mode. Synthetic pixels, paired clocks and raw result replay."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import unittest

TESTS = Path(__file__).resolve().parent
RAW = runpy.run_path(str(TESTS/'test_ipados27_results25.py'))
CLI = runpy.run_path(str(TESTS/'test_ipados27_video_negotiation_gates26.py'))
live = runpy.run_path(str(TESTS/'test_ipados27_capture_modes26.py'))['live']
parse = runpy.run_path(str(TESTS.parent/'tools/tb321fu-cv27/protocol.py'))['parse_cv']


def line(d):
    return json.dumps(d, separators=(',', ':')).encode() + b'\n'


def packet(**changes):
    rows = [dict(stage='ok', rc=0, dst=True, dst_surface=False, src=i>=4, src_surface=False,
                 checked=[0, 0, 0, 0, 1382400, 3686400][i], changed=0, max_error=0,
                 errors=0, us=11) for i in range(6)]
    return dict(platform='ipados', version=5, probe='transfer', t=45, cpu_mc=55000, gpu_mc=45000,
                status='ok', ok=True, elapsed_us=100, rows=rows) | changes


def sample(t, **changes):
    return RAW['snapshot'](t, aux=dict(thermalStage=2, thermalSamples=t*8, speedLimitPct=100) | changes)


class Protocol(unittest.TestCase):
    def reject(self, d):
        with self.assertRaises(ValueError):
            parse(line(d))

    def test_valid_prefix_and_host_separation(self):
        d = packet()
        self.assertEqual(parse(line(d)), d)
        host = packet(platform='macos', t=0, cpu_mc=0, gpu_mc=0)
        self.assertEqual(parse(line(host), platform='macos'), host)
        self.reject(host)
        with self.assertRaises(ValueError):
            parse(line(d), platform='macos')
        for i in range(6):
            for status in ('thermal', 'snapshot', 'timeout'):
                v = packet(status=status, ok=False, rows=d['rows'][:i]+[None]*(6-i),
                           elapsed_us=1000000 if status=='timeout' else 250)
                self.assertEqual(parse(line(v)), v)
                self.reject(v | dict(ok=True))
                self.reject(v | dict(status='failed'))
        blank = packet(t=0, cpu_mc=0, gpu_mc=0, rows=[None]*6, elapsed_us=0, ok=False, status='snapshot')
        self.assertEqual(parse(line(blank)), blank)
        self.reject(blank | dict(cpu_mc=1))
        self.reject(blank | dict(elapsed_us=1))

    def test_strict_wire_and_clock(self):
        raw = line(packet())
        for bad in (b'', raw[:-1], raw+raw, raw[:-1]+b'\r\n', b' '*4096+raw,
                    b'{"t":45,'+raw[1:], raw.replace(b'{"stage"', b'{"rc":0,"stage"', 1)):
            with self.assertRaises(ValueError):
                parse(bad)
        for k, values in dict(t=(0, 40, 44, 51, 60, 45.0, True), version=(1, 4, 6, 5.0),
                              cpu_mc=(0, 80000, True), gpu_mc=(-1, 80000, False), ok=(1, False),
                              status=('failed','thermal',None), elapsed_us=(65, 1000000, 77.0),
                              probe=('cv', None), extra=(False,)).items():
            for v in values:
                with self.subTest(k=k,v=v):
                    self.reject(packet(**{k:v}))
        for i in range(6):
            d = packet()
            d['rows'][i] = None
            self.reject(d)
            for key in ('src','dst','changed','us','rc','checked','stage','max_error','errors'):
                d = packet()
                d['rows'][i][key] = 0 if key in ('src','dst') else True
                self.reject(d)

    def test_real_errors_and_color_tolerance(self):
        d = packet()
        d['rows'][5].update(changed=2764800, max_error=1)
        self.assertTrue(parse(line(d))['ok'])
        for diff in (dict(changed=2764801), dict(max_error=2), dict(checked=3686399),
                     dict(errors=1), dict(changed=0), dict(src=False), dict(dst=False)):
            b = deepcopy(d)
            b['rows'][5].update(diff)
            self.reject(b)
        for index in (4,5):
            f = packet(status='failed', ok=False)
            f['rows'][index].update(stage='pixels', changed=1, errors=1, max_error=1)
            self.assertFalse(parse(line(f))['ok'])
            self.reject(f | dict(ok=True,status='ok'))
            f['rows'][index].update(stage='transfer', checked=0,changed=0,errors=0,max_error=0,rc=-12911)
            self.assertFalse(parse(line(f))['ok'])
            f['rows'][index]['rc']=0
            self.reject(f)
        for i in range(4):
            b=packet(status='failed', ok=False)
            b['rows'][i].update(dst=False,stage='allocate',rc=-6662)
            self.assertFalse(parse(line(b))['ok'])
            b['rows'][i]['dst_surface']=True
            self.reject(b)

    def test_fresh_count_clock_and_thermal_coherence(self):
        for t in (45,50,55):
            d = packet(t=t)
            a,b = [RAW['DECODER']['decode_live'](sample(i)) for i in (t-5,t)]
            self.assertTrue(live.cv_transfer_matches(d, [a,b]))
            for invalid in ([b], [b,a], [a,a,b], [a,b,b]):
                self.assertFalse(live.cv_transfer_matches(d, invalid))
            for block,key,value in (('compact','sampleCount',1), ('compact','elapsedMs',t*1000+2001),
                                    ('compact','powerValid',1),('compact','powerValid',2),
                                    ('compact','gpuMC',41000), ('compact','cpuMaxMC',54999),
                                    ('auxiliaryTerminal','speedLimitPct',99), ('auxiliaryTerminal','irisObserved',2),
                                    ('auxiliaryTerminal','thermalSamples',(t-5)*8),
                                    ('auxiliaryTerminal','thermalCritActive',1),
                                    ('auxiliaryTerminal','thermalOverCrit',1),
                                    ('auxiliaryTerminal','thermalStage',1)):
                c=deepcopy(b)
                c[block][key]=value
                self.assertFalse(live.cv_transfer_matches(d, [a,c]), key)
            if t == 55:
                hot=packet(t=55,status='thermal',ok=False,elapsed_us=0,rows=[None]*6)
                self.assertFalse(live.cv_transfer_matches(hot,[a,b]))
                b['auxiliaryTerminal']['speedLimitPct']=68
                self.assertTrue(live.cv_transfer_matches(hot,[a,b]))


class Capture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        helper=CLI['NegotiationGates']
        helper.setUpClass()
        cls.gates=helper()

    def test_packer(self):
        flags=['--cv-probe','--cv-transfer']
        args=CLI['BASE']+flags
        for f in ('--cv-probe','--muted','--live-telemetry','--autoreset=95'):
            candidate=[a for a in args if a!=f]
            if f=='--autoreset=95':
                candidate.append('--autoreset=90')
            self.gates.reject(candidate)
        for extra in ('--cv-surface','--app-probe','--video-probe','--av-probe','--perf-probe',
                      '--frame-probe','--swdecode-probe','--draw-probe'):
            self.gates.reject([*args,extra])
        kwargs,report,opts=self.gates.simulate('--cv-transfer',kind='cv')
        self.assertEqual(kwargs,dict(transfer=True))
        self.assertIs(report['cv_transfer'], True)
        self.assertIs(opts['cv_transfer'], True)
        old,base,default=self.gates.simulate(kind='cv')
        self.assertEqual(old,{})
        self.assertNotIn('cv_transfer',default)
        self.assertEqual(base['variants'],report['variants'])
        for bad in (0,1,None,'1',{},[]):
            with self.assertRaises(ValueError):
                self.gates.options(dict(report,cv_transfer=bad))
        for control in (dict(muted_adsp=False),dict(cv_surface=True)):
            with self.assertRaises(ValueError):
                self.gates.options(report | control)

    def test_no_mixed_versions(self):
        for version in range(1,6):
            for mode in (3,4,5):
                opt=dict(cv=True, seconds=95, cv_surface=mode==4, cv_transfer=mode==5)
                row=dict(version=version)
                if version==5:
                    row['t']=45
                if version == mode or (version <= 3 and mode == 3):
                    live.check_probe_mode('cv',row,opt)
                else:
                    with self.assertRaises(ValueError):
                        live.check_probe_mode('cv',row,opt)

    def replay(self, packet, *, points=(40,45,90), gate=None):
        c=RAW['Results']()
        c.setUp()
        self.addCleanup(c.doCleanups)
        opts=self.gates.simulate('--cv-transfer',kind='cv')[2]
        c.save('image',opts)
        c.capture(*(sample(t, **(gate or {}) if t==45 else {}) for t in points))
        data=json.loads((c.folder/'live.json').read_bytes())
        raw=line(packet)
        (c.folder/'cv.jsonl').write_bytes(raw)
        data['probes']=dict(cv=live.parse_probe('cv',raw,opts))
        c.save('live',data)
        return c,opts,RAW['summarize'](c.folder)

    def test_summarize_packets_and_raw_data(self):
        c,opts,good=self.replay(packet())
        self.assertTrue(good['capture_and_probes_ok'])
        self.assertTrue(good['cv']['temperature_matches'])
        for change in (dict(cv_transfer=False),dict(cv_surface=True),dict(muted_adsp=False),
                       dict(seconds=90),dict(cv_transfer=1),dict(app=True)):
            c.save('image',opts | change)
            with self.assertRaises(ValueError):
                RAW['summarize'](c.folder)
        c.save('image',opts)
        (c.folder/'cv.jsonl').write_bytes(line(packet(cpu_mc=54900)))
        with self.assertRaises(ValueError):
            RAW['summarize'](c.folder)

    def test_no_success_without_paired_temperature(self):
        for row,other in ((packet(cpu_mc=54000),{}),(packet(),dict(points=(45,90))),
                          (packet(),dict(gate=dict(speedLimitPct=76)))):
            _,_,bad=self.replay(row,**other)
            self.assertFalse(bad['capture_and_probes_ok'])
            self.assertFalse(bad['cv']['temperature_matches'])
        _,_,bad=self.replay(packet(ok=False,status='timeout',elapsed_us=1000000,rows=[None]*6))
        self.assertFalse(bad['capture_and_probes_ok'])
        self.assertTrue(bad['cv']['temperature_matches'])
