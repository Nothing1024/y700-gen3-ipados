# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline state transitions for one timed RAM boot. No subprocess or USB I/O."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tb321fu_ipados27_live as live  # noqa: E402

SERIAL = live.usb.SERIAL
ANDROID = {'locationID': 12, 'idVendor': 0x17ef, 'idProduct': 0x1234,
           'USB Serial Number': SERIAL, 'USB Address': 3, 'sessionID': 1}
BOOT = {**ANDROID, 'idVendor': 0x18d1, 'idProduct': 0xd00d, 'USB Address': 7, 'sessionID': 4}
VARS = {'is-userspace': 'no', 'unlocked': 'yes', 'current-slot': 'b',
        'slot-successful:b': 'yes', 'slot-unbootable:b': 'no'}
RETURN = ('fastboot', '-s', SERIAL, 'reboot')


class AndroidReturnTests(unittest.TestCase):
    ready = (SERIAL + '\nTB321FU\n_b\n1\n').encode()
    sleep_event = ('adb', '-s', SERIAL, 'shell', 'input keyevent KEYCODE_SLEEP')
    returned = {**ANDROID, 'USB Address': 11, 'sessionID': 7}

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(subprocess, 'run', side_effect=AssertionError('External command')))
        self.records = stack.enter_context(mock.patch.object(live, 'records', return_value=[self.returned]))
        self.command = stack.enter_context(mock.patch.object(live, 'command'))
        self.command.return_value = subprocess.CompletedProcess([], 0, self.ready)
        self.now = 0
        stack.enter_context(mock.patch.object(live.time, 'monotonic', side_effect=lambda: self.now))
        stack.enter_context(mock.patch.object(live.time, 'sleep', side_effect=self.tick))
        self.route = live.usb.Route(ANDROID, SERIAL)
        self.route.seen(BOOT)

    def tick(self, seconds):
        self.now += seconds

    def test_wait_for_enumeration_and_retry_only_timed_out_reads(self):
        apple = {'locationID': 12, 'idVendor': 0x05ac, 'idProduct': 0x12ab, 'USB Product Name': 'iPad',
                 'USBSpeed': 3, 'USB Address': 10, 'USB Serial Number': 'mock-ipad'}
        self.records.side_effect = [[BOOT], [apple], [], subprocess.TimeoutExpired([], 10)] + [[self.returned]] * 4
        self.command.side_effect = [subprocess.TimeoutExpired([], 12),
                                    subprocess.CompletedProcess([], 0, self.ready[:-2] + b'0\n'),
                                    subprocess.CompletedProcess([], 0, self.ready), None]
        live.wait_android(self.route, SERIAL)
        self.assertEqual(self.records.call_count, 8)
        self.assertEqual(self.command.call_count, 4)
        for c in self.command.call_args_list[:-1]:
            self.assertEqual(c.args[:4], ('adb', '-s', SERIAL, 'shell'))
            self.assertIn('getprop ro.serialno', c.args[4])
            self.assertNotIn('input', c.args[4])
        self.assertEqual(self.command.call_args.args, self.sleep_event)

    def test_conflicting_route_never_receives_input(self):
        r = self.returned
        for bad in ([r, r], [r, {**r, 'locationID': 13}], [{**r, 'locationID': 13}],
                    [{**r, 'USB Serial Number': 'other'}], [{**r, 'kUSBSerialNumberString': 'other'}],
                    [{**r, 'idVendor': 0xffff}], [{**r, 'idProduct': None}], [{**r, 'USB Address': True}],
                    [{**r, 'USB Address': 128}], [{**r, 'sessionID': 0}]):
            for step in (0, 1):
                with self.subTest(bad=bad, step=step):
                    self.records.side_effect = [[r]] * step + [bad]
                    self.command.reset_mock()
                    with self.assertRaises(ValueError):
                        live.wait_android(self.route, SERIAL)
                    self.assertEqual(self.command.call_count, step)
                    if step:
                        self.assertIn('getprop', self.command.call_args.args[4])

    def test_same_serial_different_enumeration_or_disconnect_before_sleep(self):
        for changed in ([], [{**self.returned, 'USB Address': 12}], [{**self.returned, 'sessionID': 8}],
                        [{**self.returned, 'idProduct': 0x2345}]):
            self.records.side_effect = [[self.returned], changed]
            self.command.reset_mock()
            with self.assertRaisesRegex(ValueError, 'connection changed'):
                live.wait_android(self.route, SERIAL)
            self.command.assert_called_once()
            self.assertIn('getprop', self.command.call_args.args[4])

    def test_conflicting_android_properties_stop_before_sleep(self):
        for old in (SERIAL.encode(), b'TB321FU', b'_b'):
            self.command.return_value = subprocess.CompletedProcess([], 0, self.ready.replace(old, b'other'))
            self.command.reset_mock()
            with self.assertRaisesRegex(ValueError, 'device or slot'):
                live.wait_android(self.route, SERIAL)
            self.command.assert_called_once()

    def test_deadline_bounds_absence_and_late_boot_completion(self):
        self.records.return_value = []
        with self.assertRaises(TimeoutError):
            live.wait_android(self.route, SERIAL)
        self.command.assert_not_called()
        self.assertEqual(self.now, 142)

        def late(*args, **kwargs):
            self.tick(143)
            return subprocess.CompletedProcess([], 0, self.ready)

        self.records.return_value = [self.returned]
        self.command.side_effect = late
        with self.assertRaises(TimeoutError):
            live.wait_android(self.route, SERIAL)
        self.command.assert_called_once()

    def test_sleep_acknowledgement_timeout_is_not_retried(self):
        self.command.side_effect = [subprocess.CompletedProcess([], 0, self.ready), subprocess.TimeoutExpired([], 30)]
        with self.assertRaises(subprocess.TimeoutExpired):
            live.wait_android(self.route, SERIAL)
        self.assertEqual(self.command.call_count, 2)
        self.assertEqual(self.command.call_args.args, self.sleep_event)


class ReturnIdleTests(unittest.TestCase):
    @mock.patch.object(live, 'dump')
    @mock.patch.object(live.time, 'sleep')
    @mock.patch.object(live, 'verify_idle')
    @mock.patch.object(live, 'command')
    def test_only_recheck_idle_during_return(self, run, idle, sleep, dump):
        run.return_value.stdout = json.dumps(dict(ok=True, sda17_header_matches_backup=True,
                                                  data={'present_pages': 25})).encode()
        for file, detail in [('before.json', 'Android not idle'), ('after.json', 'Alarm mute not confirmed')]:
            idle.side_effect = ValueError(detail)
            with self.assertRaisesRegex(ValueError, detail):
                live.check_data(SERIAL, Path('.'), file)
        sleep.assert_not_called()
        dump.assert_not_called()
        idle.side_effect = [ValueError('Android not idle'), (99, 305)]
        with contextlib.redirect_stdout(io.StringIO()):
            result = live.check_data(SERIAL, Path('.'), 'after.json')
        sleep.assert_called_once_with(12)
        self.assertTrue(result['idle_rechecked'])
        self.assertEqual(result['battery_percent_deciC'], (99, 305))
        self.assertEqual(run.call_count, 3)
        self.assertTrue(all('check-tb321fu-ipados27-data.py' in str(c.args[1]) for c in run.call_args_list))


class ProbeReaderTests(unittest.TestCase):
    def test_frame_progress_has_its_own_deadline_and_receipt(self):
        stream = mock.Mock()
        receipt = {}
        stream.recv.side_effect = [b'{"step":1}\n', b'{"step":', ConnectionResetError()]
        self.assertEqual(live.read_probe(stream, 'frame', receipt), b'{"step":1}\n')
        self.assertEqual(receipt['end'], 'reset')
        self.assertTrue(40 <= stream.settimeout.call_args.args[0] <= 42)
        stream.recv.side_effect = [b'partial\n', TimeoutError()]
        with self.assertRaises(TimeoutError):
            live.read_probe(stream, 'frame')
        self.assertLessEqual(stream.settimeout.call_args.args[0], 2)
        stream.recv.side_effect = [b'step\n' + b'x' * 4092]
        with self.assertRaises(ValueError):
            live.read_probe(stream, 'frame', {})
        for v in (1, 2, 3, 4, 5):
            parsed = {'version': v, 't': 45}
            live.check_probe_mode('frame', parsed, {'seconds': 95, 'frame_progress': v >= 2,
                                                   'frame_deferred': v >= 3, 'frame_compact': v >= 4,
                                                   'frame_all': v == 5})
            if v in (4, 5):
                with self.assertRaisesRegex(ValueError, 'Frame progress mode'):
                    live.check_probe_mode('frame', parsed, dict(seconds=95, frame_progress=True,
                                                              frame_deferred=True, frame_compact=True,
                                                              frame_all=v == 4))
            with self.assertRaises(ValueError):
                live.check_probe_mode('frame', parsed, {'seconds': 95, 'frame_progress': v != 2})

    def test_app_media_only_in_v4(self):
        for v in range(1, 5):
            sample = {'version': v, 't': 45}
            live.check_probe_mode('app', sample, {'seconds': 95, 'app_media': v == 4})
            with self.assertRaises(ValueError):
                live.check_probe_mode('app', sample, {'seconds': 95, 'app_media': v != 4})

    def test_gpu_receipt_distinguishes_connection_end_and_complete_lines(self):
        for last, end in ((b'', 'eof'), (TimeoutError(), 'timeout'),
                          (ConnectionResetError(), 'reset')):
            receipt = {}
            stream = mock.Mock()
            stream.recv.side_effect = [b'fir', b'st\n', b'second\n', last]
            self.assertEqual(live.read_probe(stream, 'gpu', receipt), b'first\nsecond\n')
            self.assertEqual(receipt['end'], end)
            self.assertLessEqual(0, receipt['first_line_us'])
            self.assertLessEqual(receipt['first_line_us'], receipt['last_line_us'])
            self.assertLessEqual(receipt['last_line_us'], receipt['elapsed_us'])

    def test_fragmented_report_and_gpu_interruption(self):
        for kind in ('app', 'gpu', 'video', 'cpu'):
            stream = mock.Mock()
            stream.recv.side_effect = [b'first\n', b'next', b'\n', b'']
            self.assertEqual(live.read_probe(stream, kind), b'first\nnext\n')
            stream.recv.side_effect = [b'first\n', b'torn', TimeoutError()]
            if kind == 'gpu':
                self.assertEqual(live.read_probe(stream, kind), b'first\n')
            else:
                with self.assertRaises(TimeoutError):
                    live.read_probe(stream, kind)
        stream.recv.side_effect = [b'x' * 4097]
        with self.assertRaises(ValueError):
            live.read_probe(stream, 'gpu')


class LiveReturnTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        patch = lambda obj, name, **kw: stack.enter_context(mock.patch.object(obj, name, **kw))
        patch(subprocess, 'run', side_effect=AssertionError('Unexpected external command'))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        patch(live.shutil, 'which', return_value='/mock')
        patch(live.time, 'sleep')
        patch(live, 'pmsg', return_value=b'')
        patch(live, 'dump')
        self.config = patch(live, 'config', return_value=dict(image_sha256='abc', video=False))
        self.data = patch(live, 'check_data', return_value={'data': {'seed_identity_sha256': 'id', 'generation': 4}})
        self.wait = patch(live, 'wait_android')
        self.observe = patch(live, 'observe', return_value=dict(
            fresh=True, snapshots=[dict(radio_samples=[dict(audio=dict(sent=0, done=0))])]))
        self.options = dict(ok=True, fastboot=dict(ok=True, serial=SERIAL, slot='b', vars=VARS.copy()),
                            image=dict(sha256='abc'))
        self.action = 'image'
        self.reply = None
        self.nodes = [ANDROID]
        self.calls = []
        self.commands = patch(live, 'command', side_effect=self.emulate)
        self.records = patch(live, 'records', side_effect=lambda: self.nodes)

    def emulate(self, *args, **kwargs):
        self.calls.append(args)
        if args == ('adb', '-s', SERIAL, 'reboot', 'bootloader'):
            self.nodes = [BOOT]
            if self.action == 'switch-timeout':
                raise subprocess.TimeoutExpired(args, 30)
        elif args[0] == sys.executable:
            self.assertEqual(args[1].name, 'check-tb321fu-prereqs.py')
            if self.action == 'probe-timeout':
                raise subprocess.TimeoutExpired(args, 60)
            if self.action == 'invalid-json':
                return subprocess.CompletedProcess(args, 1, b'{', b'')
            failed = self.action == 'image'
            return subprocess.CompletedProcess(args, int(failed),
                                               json.dumps(dict(self.options, ok=not failed)).encode(), b'')
        elif args[0] == 'bash':
            if self.action == 'boot-error':
                raise subprocess.CalledProcessError(1, args)
            if self.action == 'boot-lost':
                self.nodes = []
                raise subprocess.TimeoutExpired(args, 65)
        elif args[:4] == ('fastboot', '-s', SERIAL, 'getvar'):
            key = args[4]
            if self.reply:
                return self.reply(args)
            response = f'{key}: {VARS[key]}\nFinished. Total time: 0.001s\n'.encode()
            return subprocess.CompletedProcess(args, 0, b'', response)
        elif args == RETURN:
            if self.action == 'lost-ack':
                raise subprocess.TimeoutExpired(args, 10)
        else:
            self.fail(f'Unexpected action {args!r}')
        return subprocess.CompletedProcess(args, 0, b'', b'')

    def trial(self):
        live.trial(SERIAL, Path('mock_live.img'), mock.MagicMock(), boot=True)

    def test_recover_failed_transition_probe_and_boot_once(self):
        for action, reason in [('switch-timeout', ValueError), ('probe-timeout', subprocess.TimeoutExpired),
                               ('image', ValueError), ('boot-error', subprocess.CalledProcessError)]:
            with self.subTest(action=action):
                self.nodes, self.action, self.calls = [ANDROID], action, []
                self.wait.reset_mock()
                self.data.reset_mock()
                with self.assertRaises(reason):
                    self.trial()
                self.assertEqual(self.calls.count(RETURN), 1)
                self.assertEqual(self.calls[-1], RETURN)
                self.assertCountEqual([c[4] for c in self.calls if c[:1] == ('fastboot',) and c != RETURN], VARS)
                self.wait.assert_called_once_with(mock.ANY, SERIAL)
                self.assertEqual(self.wait.call_args.args[0].port, ANDROID['locationID'])
                self.assertEqual([c.args[-1] for c in self.data.call_args_list], ['before.json', 'after.json'])
                self.observe.assert_not_called()

    def test_reboot_ack_lost_is_never_retried(self):
        self.config.side_effect = [dict(image_sha256='abc'), ValueError('Image changed')]
        self.action = 'lost-ack'
        with self.assertRaisesRegex(ValueError, 'Image changed'):
            self.trial()
        self.assertEqual(self.calls.count(RETURN), 1)
        self.wait.assert_called_once_with(mock.ANY, SERIAL)

    def test_no_reboot_on_uncertain_preflight(self):
        for field in VARS:
            with self.subTest(field=field):
                self.nodes = [ANDROID]
                self.options['fastboot']['vars'] = {**VARS, field: None}
                with self.assertRaises(ValueError):
                    self.trial()
        self.options['fastboot']['vars'] = VARS.copy()
        for field, value in [('ok', False), ('serial', 'other'), ('slot', 'a')]:
            with self.subTest(field=field):
                self.nodes = [ANDROID]
                with mock.patch.dict(self.options['fastboot'], {field: value}), self.assertRaises(ValueError):
                    self.trial()
        self.nodes, self.action = [ANDROID], 'invalid-json'
        with self.assertRaises(ValueError):
            self.trial()
        self.assertNotIn(RETURN, self.calls)
        self.wait.assert_not_called()

    def test_recovery_rechecks_every_flag_and_rejects_ambiguous_responses(self):
        for key, bad in [('current-slot', 'a'), ('slot-successful:b', 'no'), ('slot-unbootable:b', 'yes'),
                         ('is-userspace', 'yes'), ('unlocked', 'no')]:
            with self.subTest(key=key):
                self.nodes = [ANDROID]
                self.reply = lambda a: subprocess.CompletedProcess(a, 0, b'',
                    f'{a[4]}: {bad if a[4] == key else VARS[a[4]]}\n'.encode())
                with self.assertRaises(ValueError):
                    self.trial()
        for response in (b'', b'is-userspace: no\nis-userspace: yes', b'is-userspace: no\nFAILED'):
            self.nodes = [ANDROID]
            self.reply = lambda a: subprocess.CompletedProcess(a, 0, response, b'')
            with self.assertRaises(ValueError):
                self.trial()
        self.nodes = [ANDROID]
        self.reply = mock.Mock(side_effect=subprocess.TimeoutExpired([], 5))
        with self.assertRaises(ValueError):
            self.trial()
        self.assertNotIn(RETURN, self.calls)
        self.wait.assert_not_called()

    def test_usb_identity_change_even_after_safe_flags_prevents_reboot(self):
        route = live.usb.Route(ANDROID, SERIAL)
        route.seen(BOOT)
        self.nodes = [BOOT]
        identity = live.bootloader_identity(route, SERIAL)
        self.assertIsNotNone(identity)
        for nodes in ([], [ANDROID], [BOOT, BOOT], [BOOT, {**BOOT, 'locationID': 14}],
                      [{**BOOT, 'locationID': 14}], [{**BOOT, 'USB Serial Number': 'different'}],
                      [{**BOOT, 'USB Address': 8}], [{**BOOT, 'sessionID': 5}],
                      [{**BOOT, 'kUSBSerialNumberString': 'different'}]):
            for step in (0, 1):
                with self.subTest(nodes=nodes, step=step):
                    self.records.side_effect = [[BOOT]] * step + [nodes]
                    self.assertFalse(live.return_if_safe(route, SERIAL, identity))
        self.assertNotIn(RETURN, self.calls)

    def test_no_recovery_after_target_disappears_or_ram_boot_succeeds(self):
        self.action = 'boot-lost'
        with self.assertRaises(subprocess.TimeoutExpired):
            self.trial()
        self.wait.assert_called_once_with(mock.ANY, SERIAL)
        self.nodes, self.action = [ANDROID], 'ok'
        self.observe.side_effect = ValueError('observation interrupted')
        with self.assertRaisesRegex(ValueError, 'observation interrupted'):
            self.trial()
        self.assertEqual(self.wait.call_count, 2)
        self.assertFalse(any(c[0] == 'fastboot' for c in self.calls))

    def test_failure_before_switch_and_normal_success(self):
        with mock.patch.object(live, 'check_data', side_effect=ValueError('unsafe baseline')):
            with self.assertRaisesRegex(ValueError, 'unsafe baseline'):
                self.trial()
        for targets in ([], [{**ANDROID, 'locationID': 19}], [ANDROID, {**ANDROID, 'locationID': 19}]):
            with mock.patch.object(live, 'records', side_effect=[[ANDROID], targets]):
                with self.assertRaisesRegex(ValueError, 'Android target changed'):
                    self.trial()
        self.commands.assert_not_called()
        self.action = 'ok'
        self.trial()
        self.assertEqual([c[0] for c in self.calls], ['adb', sys.executable, 'bash'])
        self.wait.assert_called_once_with(mock.ANY, SERIAL)
        self.assertIs(self.wait.call_args.args[0], self.observe.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
