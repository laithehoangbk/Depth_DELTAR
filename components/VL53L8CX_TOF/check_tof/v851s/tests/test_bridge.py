"""Check the serial protocol, sensor wrap, restart and error handling."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch
import json
import os
import pty
import tempfile
import time

SOURCE = Path(__file__).resolve().parents[2] / 'gui/server.py'
spec = importlib.util.spec_from_file_location('bridge', SOURCE)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


def frame(n, timestamp, stream):
    return ','.join(['F', str(n)] + ['500'] * 64 + [str(timestamp), str(stream)])


class BridgeTests(unittest.TestCase):
    def setUp(self):
        bridge.HUB = bridge.Hub()
        self.worker = bridge.SerialWorker('/dev/unused')

    def test_frames_with_sensor_subframe_counter(self):
        for n, stream in enumerate([253, 254, 0, 1], 1):
            self.assertTrue(self.worker.handle_line(frame(n, n * 66667, stream)))
        status = bridge.HUB.snapshot()
        self.assertEqual(status['acquisition_gaps'], 0)
        self.assertEqual(status['transport_gaps'], 0)
        self.assertEqual(len(status['frame']['d']), 64)
        self.assertAlmostEqual(status['acquisition_hz'], 15.0, places=2)

    def test_bad_frames_are_rejected(self):
        for line in ['F,1,2', frame(1, 1, 255), frame(1, 1, 0).replace('500', '-1', 1),
                     frame(1, 1, 0).replace('500', 'nan', 1)]:
            self.assertFalse(self.worker.handle_line(line))
        self.assertEqual(bridge.HUB.total_frames, 0)

    def test_missing_frames_and_reader_restart(self):
        self.worker.handle_line(frame(1, 100000, 1))
        self.worker.handle_line(frame(3, 300000, 4))
        self.assertEqual(bridge.HUB.snapshot()['transport_gaps'], 1)
        self.assertEqual(bridge.HUB.snapshot()['acquisition_gaps'], 1)
        self.worker.handle_line(frame(1, 400000, 0))
        self.assertEqual(bridge.HUB.snapshot()['measured_frames'], 1)


class PortTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.patches = [patch.object(bridge, 'DEVICE_ROOT', str(self.root)),
                        patch.object(bridge, 'SERIAL_PORT', str(self.root / 'serial/by-id/board')),
                        patch.object(bridge, 'PORT_CONFIG', str(self.root / 'selection.json')),
                        patch.object(bridge, 'LOG_PATH', str(self.root / 'board.log'))]
        for item in self.patches:
            item.start()
        bridge.HUB = bridge.Hub()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_prefer_usb_identity_and_keep_manual_choice(self):
        (self.root / 'ttyACM0').touch()
        (self.root / 'ttyACM1').touch()
        aliases = self.root / 'serial/by-id'
        aliases.mkdir(parents=True)
        (aliases / 'board').symlink_to('../../ttyACM1')
        self.assertEqual(bridge.port_candidates(None)[0], str(self.root / 'ttyACM1'))
        worker = bridge.SerialWorker(None)
        worker.select_port('/dev/ttyACM0')
        self.assertEqual(json.loads((self.root / 'selection.json').read_text())['port'], '/dev/ttyACM0')
        (self.root / 'ttyACM0').unlink()
        self.assertEqual(bridge.port_candidates(worker.wanted), [])
        self.assertTrue(bridge.port_candidates(None))
        worker.select_port(None)
        self.assertIsNone(worker.wanted)
        for invalid in ['/etc/passwd', '/dev/ttyACM9', '$(reboot)']:
            with self.assertRaises(ValueError):
                worker.select_port(invalid)

    def test_reconnect_after_tty_number_changes(self):
        master0, slave0 = pty.openpty()
        master1, slave1 = pty.openpty()
        (self.root / 'ttyACM0').symlink_to(os.ttyname(slave0))
        worker = bridge.SerialWorker(None)
        worker.start()

        def receive(master, n):
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                os.write(master, (frame(n, n * 66667, n % 254) + '\n').encode())
                time.sleep(0.04)
                current = bridge.HUB.snapshot()['frame']
                if current and current['n'] == n:
                    return
            self.fail('Worker did not receive frames after port change')

        try:
            receive(master0, 1)
            (self.root / 'ttyACM0').unlink()
            (self.root / 'ttyACM1').symlink_to(os.ttyname(slave1))
            receive(master1, 100)
            self.assertEqual(worker.port_status()['active_port'], '/dev/ttyACM1')
            self.assertEqual(bridge.HUB.snapshot()['transport_gaps'], 0)
        finally:
            worker.stop_req.set()
            worker.join(timeout=3)
            for fd in [master0, slave0, master1, slave1]:
                os.close(fd)
        self.assertFalse(worker.is_alive())


if __name__ == '__main__':
    unittest.main()
