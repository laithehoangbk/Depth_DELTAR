import unittest
from unittest.mock import patch
import server
from encoding import DEFAULTS, EncodingControl, validate_settings


def camera(mode='stream', revision='default', settings=None):
    settings = settings or DEFAULTS
    return {'heartbeat_age_s': 0.1, 'encoder': {
        'width': settings['width'], 'height': settings['height'], 'target_fps': settings['fps'],
        'frames': 75, 'fps': 15, 'detection': {'mode': mode},
        'encoding': {**settings, 'revision': revision, 'rollback': False}}}


class EncodingTests(unittest.TestCase):
    def test_rejects_shell_payloads_and_out_of_range(self):
        for key, value in [('fps', True), ('bitrate_kbps', 999999), ('width', 1920),
                           ('profile', 'baseline;reboot'), ('qp_min', 40), ('gop', 0),
                           ('qp_init', float('nan')), ('fps', 15.0)]:
            s = dict(DEFAULTS); s[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate_settings(s)
        with self.assertRaises(ValueError):
            validate_settings({**DEFAULTS, 'shell': 'reboot'})

    def test_apply_serialized_atomic_persistent_and_no_tof_restart(self):
        c = EncodingControl(); settings = {**DEFAULTS, 'qp_max': 32}
        c.submit({'settings': settings}, camera())
        with self.assertRaises(ValueError):
            c.submit({'settings': settings}, camera())
        calls = []
        self.assertTrue(c.service(calls.append))
        text = '\n'.join(calls)
        self.assertIn('CAMERA_QP_MAX=32', text)
        self.assertIn('.previous', text)
        self.assertIn('.pending', text)
        self.assertIn('mv /etc/camera-rtsp.conf.new /etc/camera-rtsp.conf', text)
        self.assertTrue(calls[-1].endswith('&& sync'))
        self.assertNotIn('S99checktof', text)
        self.assertNotIn('reboot', text)
        self.assertEqual(c.snapshot(camera())['control']['state'], 'waiting')
        revision = c.state['revision']
        self.assertEqual(c.snapshot(camera(revision=revision, settings=settings))['control']['state'], 'applied')

    def test_rollback_and_failed_control_are_visible(self):
        c = EncodingControl(); c.submit({'settings': {**DEFAULTS, 'gop': 15}}, camera())
        c.service(lambda text: None)
        s = camera(); s['encoder']['encoding']['rollback'] = True
        self.assertEqual(c.snapshot(s)['control']['state'], 'error')
        c.submit({'settings': {**DEFAULTS, 'gop': 15}}, camera())
        def fail(text): raise TimeoutError('UART unavailable')
        c.service(fail)
        self.assertEqual(c.state['state'], 'error')

    def test_offline_and_ai_resolution_change_are_rejected(self):
        c = EncodingControl()
        with self.assertRaises(ValueError): c.submit({'settings': {**DEFAULTS, 'width': 1280, 'height': 720}}, camera('person'))
        s = camera(); s['heartbeat_age_s'] = 30
        with self.assertRaises(ValueError): c.submit({'settings': DEFAULTS}, s)

    def test_identical_settings_do_not_write_flash(self):
        c = EncodingControl(); c.submit({'settings': DEFAULTS}, camera())
        self.assertFalse(c.service(lambda text: self.fail('Unexpected write')))
        self.assertEqual(c.state['state'], 'applied')

    def test_rollback_can_be_cleared_by_reapplying_same_settings(self):
        c = EncodingControl()
        rolled_back = camera()
        rolled_back['encoder']['encoding']['rollback'] = True
        self.assertEqual(c.snapshot(rolled_back)['control']['state'], 'error')
        c.submit({'settings': DEFAULTS}, rolled_back)
        calls = []
        self.assertTrue(c.service(calls.append))
        self.assertIn('rm -f /run/camera-rtsp.encoding-error', calls[-1])

    def test_old_rollback_beacon_does_not_fail_new_apply(self):
        c = EncodingControl()
        old = camera()
        old['encoder']['encoding']['rollback'] = True
        old['encoder']['uptime_s'] = 60
        c.submit({'settings': DEFAULTS}, old)
        c.service(lambda text: None)
        self.assertEqual(c.snapshot(old)['control']['state'], 'waiting')
        current = camera(revision=c.state['revision'])
        self.assertEqual(c.snapshot(current)['control']['state'], 'applied')

    def test_readback_must_match_requested_values(self):
        c = EncodingControl()
        c.submit({'settings': {**DEFAULTS, 'fps': 20}}, camera())
        c.service(lambda text: None)
        different = camera(revision=c.state['revision'])
        self.assertEqual(c.snapshot(different)['control']['state'], 'error')

    def test_disconnected_camera_does_not_leave_apply_pending_forever(self):
        c = EncodingControl()
        c.submit({'settings': {**DEFAULTS, 'fps': 20}}, camera())
        c.service(lambda text: None)
        with patch('encoding.time.monotonic', return_value=c.sent_at + 46):
            self.assertEqual(c.snapshot({})['control']['state'], 'error')

    def test_busy_receive_does_not_bypass_transmit_pacing(self):
        w=server.SerialWorker(None);w.fd=123
        clock=[0.0];writes=[];incoming=[b'\n__WEB_CONTROL_1__=0\n']
        def monotonic():
            clock[0]+=.0001
            return clock[0]
        def select(read,write,error,timeout):
            # Receive-ready immediately throughout the write, as with a busy
            # ToF stream; no select timeout advances the fake clock.
            return ([123],[],[])
        def read(fd,n):return incoming.pop(0) if incoming else b'noise\n'
        def write(fd,data):writes.append(clock[0]);return len(data)
        with patch.object(server.time,'monotonic',side_effect=monotonic),patch.object(server.os,'write',side_effect=write),patch.object(server.os,'read',side_effect=read),patch.object(server.select,'select',side_effect=select),patch.object(w,'feed',return_value=False):
            w.exchange('echo '+ 'x'*180)
        self.assertGreater(len(writes),2)
        self.assertTrue(all(b-a>=.008 for a,b in zip(writes,writes[1:])))

    def test_short_uart_writes_keep_tof_and_early_reply(self):
        w = server.SerialWorker(None); w.fd = 123
        frame = ('F,1,' + ','.join(['1234']*64) + ',1000000,1\n').encode()
        incoming = [frame, b'\nOK\n__WEB_CONTROL_1__=0\n']
        writes = bytearray(); hub = server.Hub()
        def write(fd, data):
            n = min(7, len(data)); writes.extend(bytes(data[:n])); return n
        def select(read, write, error, timeout): return ([123] if incoming else [], [], [])
        with patch.object(server, 'HUB', hub), patch.object(server.os, 'write', side_effect=write), \
                patch.object(server.os, 'read', side_effect=lambda fd, n: incoming.pop(0)), \
                patch.object(server.select, 'select', side_effect=select):
            result = w.exchange('echo ' + 'x'*180)
        self.assertIn('OK', result)
        self.assertTrue(writes.endswith(b'\r'))
        self.assertEqual(hub.total_frames, 1)
