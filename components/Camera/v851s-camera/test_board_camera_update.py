"""Update failures must preserve the camera and avoid tmpfs staging on 64 MiB boards."""
import contextlib
import hashlib
import io
import unittest
from unittest.mock import patch

import board_camera as board


class UpdateTest(unittest.TestCase):
    def run_update(self, failure=None):
        calls = []
        digest = hashlib.md5((board.HERE / 'build/camera_rtsp').read_bytes()).hexdigest().encode()

        def command(fd, text, **kwargs):
            calls.append(text)
            if failure == 'checksum' and text.startswith('md5sum /mnt/'):
                return b'wrong checksum'
            if failure == 'install' and text.startswith('mv '):
                raise RuntimeError('injected rename failure')
            return digest

        with patch.object(board, 'command', side_effect=command), contextlib.redirect_stdout(io.StringIO()):
            try:
                board.update_stream(0)
            except RuntimeError:
                if failure is None:
                    raise
            else:
                self.assertIsNone(failure)
        self.assertIn('/mnt/UDISK/', calls[0])
        self.assertFalse(any('/tmp/' in line for line in calls))
        self.assertEqual(calls[-1], 'rm -f /mnt/UDISK/camera_rtsp.update')
        return calls

    def test_success_uses_flash_and_cleans_stage(self):
        calls = self.run_update()
        self.assertLess(calls.index('/etc/init.d/S99camerartsp stop'),
                        calls.index('/etc/init.d/S99camerartsp start'))

    def test_checksum_failure_preserves_running_service(self):
        calls = self.run_update('checksum')
        self.assertFalse(any('S99camerartsp stop' in line for line in calls))
        self.assertFalse(any(line.startswith(('cp ', 'mv ')) for line in calls))

    def test_install_failure_starts_service_and_cleans_stage(self):
        calls = self.run_update('install')
        self.assertIn('/etc/init.d/S99camerartsp start', calls)


if __name__ == '__main__':
    unittest.main()
