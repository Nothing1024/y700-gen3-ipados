# SPDX-License-Identifier: BSD-2-Clause-Patent
"""An incomplete bootloader appearance is terminal. Retain only diagnostic categories."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
try:
    import tb321fu_ipados27_live as live
finally:
    del sys.path[0]


class Enumeration(unittest.TestCase):
    def test_serial_fields_are_never_echoed(self):
        fields = live._enumeration_fields
        for value, label in ((None, 'null'), (8, 'type'), ('', 'empty'), (' ', 'blank'),
                             ('z' * 97, 'long'), ('private-value', 'present')):
            with self.subTest(category=label):
                self.assertEqual(fields({'USB Serial Number': value}),
                                 f'fields={label}/absent pair=unknown config=absent')
        for config, label in ((None, 'invalid'), (True, 'invalid'), (256, 'invalid'), (0, 'zero'), (2, 'set')):
            for second, pair in (('private-value', 'same'), ('second-value', 'conflict')):
                self.assertEqual(fields({'USB Serial Number': 'private-value', 'kUSBSerialNumberString': second,
                                         'bConfigurationValue': config}),
                                 f'fields=present/present pair={pair} config={label}')

    def test_no_followup_on_uncertain_observation(self):
        serial = live.usb.SERIAL
        android = dict(locationID=11, idVendor=0x17ef, kUSBSerialNumberString=serial)
        vid, pid = live.usb.BOOTLOADER
        loader = dict(locationID=11, idVendor=vid, idProduct=pid, bConfigurationValue=0)
        for node in (loader, loader | {'USB Serial Number': 'other-value', 'kUSBSerialNumberString': serial},
                     loader | {'USB Serial Number': '', 'kUSBSerialNumberString': ''},
                     loader | {'locationID': 12, 'kUSBSerialNumberString': serial}):
            route = live.usb.Route(android, serial)
            clock = Mock(monotonic=Mock(side_effect=[0.0, .125, .75]))
            log = StringIO()
            with (patch.object(live, 'route_matches', side_effect=[[android], [], [node]]) as snapshots,
                  patch.object(live, 'command', return_value=Mock(returncode=0)) as command,
                  patch.object(live, 'time', clock), redirect_stdout(log),
                  self.assertRaisesRegex(ValueError, 'Unexpected USB target')):
                live.enter_bootloader(route, serial)
            command.assert_called_once_with('adb', '-s', serial, 'reboot', 'bootloader', check=False)
            self.assertEqual(snapshots.call_count, 3)
            clock.sleep.assert_called_once_with(.5)
            self.assertEqual(route.phase, -1)
            self.assertIn('Enumeration stopped:', log.getvalue())
            self.assertIn('polls=2 empty_polls=1 poll_start_ms=750', log.getvalue())
            for value in (serial, 'other-value'):
                self.assertNotIn(value, log.getvalue())


if __name__ == '__main__':
    unittest.main()
