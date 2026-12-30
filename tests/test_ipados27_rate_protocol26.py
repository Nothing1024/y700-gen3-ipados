# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline v10 report counts, status precedence and compatibility with the v9 reader."""
from pathlib import Path
import runpy
import unittest


V9 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_app_pcm26.py')))
parse, line, record, pcm = (V9[k] for k in ('parse', 'line', 'record', 'observation'))


def rate(status='ok', code=0, passes=2, checked=960, errors=0):
    return dict(status=status, code=code, passes=passes, checked=checked, errors=errors)


def row(sample, **overrides):
    ok = sample['status'] == 'ok'
    return record(version=10, rate=sample, ok=ok, status='ok' if ok else 'rate') | overrides


class RateProtocol(unittest.TestCase):
    def reject(self, obj):
        with self.subTest(sample=obj.get('rate')), self.assertRaises(ValueError):
            parse(line(obj))

    def test_complete_and_strict_fields(self):
        good = row(rate())
        raw = line(good)
        self.assertEqual(parse(raw), good)
        self.assertEqual(parse(raw.rjust(4096)), good)
        self.assertEqual(parse(line(record())), record())
        self.reject(dict(good, version=9))
        self.reject(record(version=10))
        self.reject(dict(good, rate=None))
        self.reject(dict(good, rate=rate() | dict(extra=1)))
        for key in rate():
            self.reject(dict(good, rate={k: v for k, v in rate().items() if k != key}))
            for value in (True, False, 0.0, None, [], {}):
                self.reject(dict(good, rate=rate() | {key: value}))
        for other in (raw.rjust(4097), raw.replace(b'"passes":', b'"passes":2,"passes":'), raw[:-1], raw+raw):
            with self.assertRaises(ValueError):
                parse(other)

    def test_all_failure_states(self):
        samples = [rate('budget', passes=0, checked=0), rate('continuity', 0, 1, 960, 1)]
        for n in (0, 1):
            samples.extend(rate(s, 0, n, 0) for s in ('create', 'layout', 'guard', 'short', 'extra', 'limit', 'input'))
            samples.extend(rate(s, code, n, 0) for s in ('create', 'convert', 'dispose')
                           for code in (-2147483648, -50, 2147483647))
            samples.extend((rate('channel', 0, n, 960, 960), rate('ramp', 0, n, 704, 704)))
        for s in samples:
            failure = row(s, late=V9['V8']['V7']['V5']['OLD']['later']())
            self.assertEqual(parse(line(failure)), failure)
            self.reject(dict(failure, ok=True, status='ok'))
            self.reject(dict(failure, rate=dict(s, checked=s['checked']+1)))
            self.reject(dict(failure, rate=dict(s, passes=2)))
            for errors in (-1, s['checked']+1):
                self.reject(dict(failure, rate=dict(s, errors=errors)))
            early = dict(failure, status='js', js_ok=False, js_result=0, late=None)
            self.assertEqual(parse(line(early)), early)

    def test_order_and_dependencies(self):
        skip = rate('skipped', 0, 0, 0)
        blocked = row(skip, pcm=pcm('budget', f=0, i=0), status='pcm')
        self.assertEqual(parse(line(blocked)), blocked)
        self.reject(dict(blocked, status='rate'))
        self.reject(dict(blocked, rate=rate()))
        self.reject(dict(blocked, rate=rate('budget', 0, 0, 0)))
        self.reject(dict(blocked, rate=dict(skip, passes=1)))
        self.reject(row(skip))
        self.reject(row(rate(), ok=False, status='rate'))
        for bad in (rate('unknown', 0, 0, 0), rate(code=1), rate(passes=1), rate(errors=1),
                    rate('guard', 1, 0, 0), rate('create', -2147483649, 0, 0),
                    rate('convert', 2147483648, 0, 0), rate('dispose', 0, 0, 0), rate('convert', 0, 1, 0),
                    rate('budget', 0, 1, 0), rate('continuity', 0, 0, 960, 1), rate('ramp', 0, 0, 704, 0),
                    rate('channel', 0, 1, 960, 0), rate('continuity', 0, 1, 960, 0)):
            self.reject(row(bad))


if __name__ == '__main__':
    unittest.main()
