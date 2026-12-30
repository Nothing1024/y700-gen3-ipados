# SPDX-License-Identifier: BSD-2-Clause-Patent
"""A bounded, read-only Android return recheck. All input and time are synthetic."""
import contextlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tb321fu_ipados27_live as live
import tb321fu_ipados27_quiet as quiet

IDLE = runpy.run_path(str(Path(__file__).with_name('test_ipados27_quiet.py')))['SAMPLE']
PENDING = IDLE.replace('Changing=false', 'Changing=true')


def record():
    return dict(ok=True, sda17_header_matches_backup=True, build='24A446', sda18_header_sha256='c'*64,
                data=dict(seed_identity_sha256='a'*64, generation=1, pages=100, present_pages=9,
                          first_block_in_sda18=5, bitmap_sha256='b'*64))


class ReturnTransition(unittest.TestCase):
    def run_case(self, replies, waits, *, error=ValueError, name='after.json', serial=None,
                 omit_before=False, change=None):
        before, current = record(), record()
        current['data'].update(present_pages=15, bitmap_sha256='f'*64)
        serial = live.usb.SERIAL if serial is None else serial
        if change:
            change(before, current)
        responses = [subprocess.CompletedProcess([], 0, x) if isinstance(x, str) else x for x in replies]
        options = {} if omit_before else dict(before=before)
        with (mock.patch.object(live, 'command') as command, mock.patch.object(live, 'dump') as dump,
              mock.patch.object(live.time, 'sleep') as sleep, contextlib.redirect_stdout(io.StringIO()) as log,
              mock.patch.object(subprocess, 'run', side_effect=responses) as read):
            command.return_value.stdout = json.dumps(current).encode()
            if error:
                with self.assertRaises(error):
                    live.check_data(serial, Path('.'), name, **options)
                dump.assert_not_called()
            else:
                result = live.check_data(serial, Path('.'), name, **options)
                dump.assert_called_once_with(Path(name), result)
                self.assertEqual(result['battery_percent_deciC'], (90, 326))
                self.assertEqual(result.get('idle_rechecked'), True if waits else None)
                self.assertEqual(result.get('idle_transition_extra_s'), 10 if waits == [12, 10] else None)
            self.assertEqual('10 s' in log.getvalue(), waits == [12, 10])
            self.assertEqual(sleep.call_args_list, [mock.call(t) for t in waits])
            command.assert_called_once_with(sys.executable, live.HERE/'check-tb321fu-ipados27-data.py',
                                            '--serial', serial, timeout=100)
            call = mock.call(['adb', '-s', serial, 'shell', quiet.CHECK], timeout=20,
                             check=True, capture_output=True, text=True)
            self.assertEqual(read.call_args_list, [call] * len(replies))

        return log.getvalue()

    def test_only_idle_failures_after_return_emit_closed_categories(self):
        awake = IDLE.replace('Dozing', 'Awake')
        def observations(text):
            return [line for line in text.splitlines() if line.startswith('Android return idle ')]
        log = self.run_case([awake, PENDING], [12])
        entries = observations(log)
        self.assertEqual(len(entries), 2)
        self.assertRegex(entries[0], r'^Android return idle read=1 wake=Awake changing=false elapsed_ms=[0-9]+$')
        self.assertRegex(entries[1], r'^Android return idle read=2 wake=Dozing changing=true elapsed_ms=[0-9]+$')
        self.assertEqual(len(observations(self.run_case([awake, IDLE], [12], error=None))), 1)
        unlisted = PENDING.replace('Dozing', 'PRIVATE_TEST').replace('Changing=true', 'Changing=PRIVATE_FLAG')
        log = self.run_case([PENDING, PENDING.replace('Dozing', 'Asleep'), unlisted], [12, 10])
        self.assertNotIn('PRIVATE', log)
        self.assertIn('read=2 wake=Asleep changing=true', log)
        self.assertIn('read=3 wake=other changing=other', log)
        self.assertEqual(len(observations(log)), 3)
        self.assertFalse(observations(self.run_case([awake], [], name='before.json')))
        self.assertFalse(observations(self.run_case([IDLE], [], error=None)))
        for bad in (awake.replace('Powered=true', 'Powered=false'),
                    awake.replace('Muted: true', 'Muted: false'), awake.replace('326', '390')):
            self.assertFalse(observations(self.run_case([bad], [])))

    def test_only_confirmed_transitions_may_use_a_final_read(self):
        for first in (PENDING, PENDING.replace('Dozing', 'Asleep')):
            for second in (PENDING, PENDING.replace('Dozing', 'Asleep')):
                for final in (IDLE, IDLE.replace('Dozing', 'Asleep')):
                    self.run_case([first, second, final], [12, 10], error=None)
        self.run_case([IDLE], [], error=None)
        self.run_case([PENDING, IDLE], [12], error=None)
        self.run_case([PENDING], [], name='before.json')
        self.run_case([PENDING], [], name='other.json')
        self.run_case([PENDING, PENDING], [12], omit_before=True)
        self.run_case([PENDING, PENDING], [12], serial='other')

    def test_awake_unknown_untyped_and_expired_reads_cannot_extend(self):
        for value in (IDLE.replace('Dozing', 'Awake'), PENDING.replace('Dozing', 'Awake'),
                      PENDING.replace('Dozing', 'Dreaming'), PENDING.replace('Dozing', 'Unknown'),
                      PENDING.replace('Changing=true', 'Changing=unknown'), ValueError('Android not idle')):
            self.run_case([value, PENDING], [12])
            self.run_case([PENDING, value], [12])
            self.run_case([PENDING, PENDING, value], [12, 10])
        self.run_case([PENDING, PENDING, PENDING], [12, 10])
        for n in range(3):
            self.run_case([PENDING]*n + [subprocess.TimeoutExpired([], 20)], [12, 10][:n],
                          error=subprocess.TimeoutExpired)

    def test_no_invalid_sample_is_hidden(self):
        for old, new in (('TB321FU', 'other'), ('_b', '_a'), ('_b\n1', '_b\n0'), ('\n2\n', '\n0\n'),
                         ('\n0\n', '\n1\n'), ('Muted: true', 'Muted: false'), ('volume is 0', 'volume is 1'),
                         ('Powered=true', 'Powered=false'), ('90', '49'), ('326', '390'),
                         ('Changing=true', ''), ('Dozing', 'Dozing\nmWakefulness=Awake')):
            for n in range(3):
                with self.subTest(field=old, position=n):
                    self.run_case([PENDING]*n + [PENDING.replace(old, new, 1)], [12, 10][:n])

    def test_unparsed_conflicts_cannot_masquerade_as_pending_or_stable(self):
        for extra in ('mWakefulness=Awake ', 'mWakefulnessChanging=true ', 'mIsPowered=false ',
                      '  temperature: 390 ', '  level: 49 '):
            for n in range(3):
                sample = IDLE if n == 2 else PENDING
                with self.subTest(field=extra, position=n):
                    self.run_case([PENDING]*n + [sample + extra + '\n'], [12, 10][:n])
        repeated = IDLE + '  mWakefulness=Dozing\n  mWakefulnessChanging=false\n'
        self.run_case([repeated], [], error=None)

    def test_bad_identity_or_volume_cannot_qualify_for_extra_read(self):
        for change in (lambda a, b: a.update(ok=1), lambda a, b: b.update(sda17_header_matches_backup=1),
                       lambda a, b: b.update(sda18_header_sha256='e'*64),
                       lambda a, b: a.update(build='other'), lambda a, b: b['data'].update(generation=True),
                       lambda a, b: b['data'].update(generation=2), lambda a, b: a['data'].update(pages=99),
                       lambda a, b: a['data'].update(seed_identity_sha256='d'*64),
                       lambda a, b: b['data'].update(first_block_in_sda18=6),
                       lambda a, b: a['data'].pop('bitmap_sha256')):
            self.run_case([PENDING, PENDING], [12], change=change)
        self.run_case([], [], change=lambda a, b: b.update(ok=False))
