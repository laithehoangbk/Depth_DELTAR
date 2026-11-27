"""Regression checks for interleaved UART data and management input."""
import unittest
import json
from unittest.mock import patch
import server
import camera
from wifi import WifiControl
from detection import DetectionControl


class ControlsTest(unittest.TestCase):
    def test_pausing_old_viewer_keeps_shared_tof_api(self):
        handler = object.__new__(server.Handler)
        handler.path = '/'
        with patch.object(server.os.path, 'isfile', return_value=True), \
                patch.object(handler, '_send') as send:
            handler.do_GET()
        self.assertEqual(send.call_args.args[0], 503)
        self.assertIn(b'8525', send.call_args.args[1])
        handler.path = '/api/status'
        with patch.object(server.os.path, 'isfile', return_value=True), \
                patch.object(handler, '_send') as send:
            handler.do_GET()
        self.assertEqual(send.call_args.args[0], 200)
        self.assertIn('state', json.loads(send.call_args.args[1]))

    def test_stream_selection_needs_no_model_and_preserves_tof(self):
        control = DetectionControl()
        control.submit({'mode': 'stream'})
        commands = []
        self.assertTrue(control.service(commands.append))
        self.assertEqual(len(commands), 1)
        command = commands[0]
        self.assertNotIn('/mnt/UDISK/npu/', command)
        self.assertNotIn('wget', command)
        self.assertNotIn('S99checktof', command)
        self.assertNotIn('reboot', command)
        self.assertIn('stream > /etc/camera-rtsp.detector.new', command)
        self.assertTrue(command.endswith('&& sync'))
        self.assertEqual(control.snapshot()['requested_mode'], 'stream')
        self.assertEqual(control.snapshot()['state'], 'sent')
        # Stream-only also works when the NPU enable flag was absent. Selecting
        # an AI mode afterward must enable startup before changing selection.
        control.submit({'mode': 'person'})
        control.service(commands.append)
        self.assertIn('touch /etc/camera-rtsp.npu-enabled', commands[-1])

    def test_camera_accepts_loading_beacon_without_frames(self):
        record = {'codec': 'h264', 'width': 320, 'height': 240, 'target_fps': 15,
                  'frames': 0, 'detection': {'phase': 'loading', 'mode': 'lane'}}
        with patch.object(camera, 'remember') as remember:
            camera.receive_beacon(json.dumps(record).encode(), ('10.0.0.20', 8516))
        remember.assert_called_once_with('10.0.0.20', record)

    def test_detector_selection_and_failure(self):
        control = DetectionControl()
        for mode in ('', 'lane; reboot', None, 1):
            with self.assertRaises(ValueError):
                control.submit({'mode': mode})
        control.submit({'mode': 'lane'})
        with self.assertRaises(ValueError):
            control.submit({'mode': 'person'})
        commands = []
        self.assertTrue(control.service(commands.append))
        self.assertIn('test -s /mnt/UDISK/npu/clrnet.nb', commands[0])
        self.assertNotIn('restart', commands[0])
        self.assertEqual(control.snapshot()['state'], 'sent')
        control.submit({'mode': 'sign'})
        control.service(commands.append)
        self.assertIn('test -s /mnt/UDISK/npu/yolo8n_sign.nb', commands[-1])
        self.assertIn('sign > /etc/camera-rtsp.detector.new', commands[-1])
        control.submit({'mode': 'trilitenet'})
        control.service(commands.append)
        self.assertIn('test -s /mnt/UDISK/npu/trilitenet_base.nb', commands[-1])
        self.assertIn('trilitenet > /etc/camera-rtsp.detector.new', commands[-1])
        control.submit({'mode': 'person'})
        def fail(command):
            raise TimeoutError('disconnected')
        control.service(fail)
        self.assertEqual(control.snapshot()['state'], 'error')

    def test_camera_works_without_tof_uart(self):
        source = {'ip': '', 'encoder': {}, 'last_seen': 0.0}
        encoder = {'codec': 'h264', 'width': 640, 'height': 480, 'target_fps': 15, 'frames': 75}
        def api(path, payload=None):
            if 'config/paths/get' in path:
                return {'source': 'rtsp://10.0.0.20:8554/camera'}
            return {'ready': True, 'tracks': ['H264']}
        with patch.object(camera, 'SOURCE', source), patch.object(camera, 'SOURCE_FILE', '/nonexistent/camera.json'), patch.object(camera, 'api', api):
            camera.receive_beacon(json.dumps(encoder).encode(), ('10.0.0.20', 12345))
            result = camera.status({})
            self.assertTrue(result['ready'])
            self.assertEqual(result['ip'], '10.0.0.20')
            self.assertEqual(result['encoder']['frames'], 75)
            # Stale UART information must not replace fresh Wi-Fi discovery.
            self.assertEqual(camera.status({'ip': '10.0.0.19'})['ip'], '10.0.0.20')

    def test_camera_failure_does_not_stop_tof(self):
        worker = server.SerialWorker(None)
        hub = server.Hub()
        frame = ('F,1,' + ','.join(['1000'] * 64) + ',1000000,1\n').encode()
        with patch.object(server, 'HUB', hub), patch.object(camera, 'api', side_effect=OSError('bridge down')):
            self.assertFalse(camera.status({})['ready'])
            self.assertTrue(worker.feed(frame))
            self.assertEqual(hub.total_frames, 1)

    def test_invalid_camera_beacon_is_rejected(self):
        for data in [b'{}', b'[]', b'{', b'{"codec":"h264","width":-1}']:
            with self.subTest(data=data), self.assertRaises(ValueError):
                camera.receive_beacon(data, ('10.0.0.20', 12345))

    def test_wifi_failure_keeps_receiving_tof(self):
        worker = server.SerialWorker(None)
        hub = server.Hub()
        frame = ('F,1,' + ','.join(['1234'] * 64) + ',1000000,1\n').encode()
        def exchange(command):
            worker.feed(frame, control=True)
            raise TimeoutError('Wi-Fi unavailable')
        with patch.object(server, 'HUB', hub):
            WifiControl().service(exchange)
        self.assertEqual(hub.total_frames, 1)

    def test_partial_tof_survives_wifi_exchange(self):
        worker = server.SerialWorker(None)
        frame = ('F,1,' + ','.join(['1234'] * 64) + ',1000000,1\r\n').encode()
        hub = server.Hub()
        with patch.object(server, 'HUB', hub):
            worker.feed(frame[:71])
            worker.feed(frame[71:] + b'WF_PSK=secret\r\n', control=True)
            worker.feed(b'root@board:/# ' + frame.replace(b'F,1,', b'F,2,').replace(b'1000000', b'1066667'))
        self.assertEqual(hub.total_frames, 2)
        self.assertEqual(hub.transport_gaps, 0)
        self.assertEqual(hub.frame['d'], [1234] * 64)
        self.assertEqual(hub.logs, [])

    def test_uart_loss_does_not_count_as_slow_sensor(self):
        hub = server.Hub()
        hub.add_frame(1, [1000] * 64, 1000000, 1)
        hub.add_frame(3, [1000] * 64, 1133334, 2)
        self.assertEqual(hub.transport_gaps, 1)
        self.assertEqual(hub.acquisition_gaps, 0)
        hub.add_frame(4, [1000] * 64, 1266668, 3)
        self.assertEqual(hub.acquisition_gaps, 1)

    def test_wifi_rejects_invalid_inputs(self):
        for ssid, password in [('', '12345678'), ('x' * 33, '12345678'), ('x', ''), ('x', 'x' * 64), ('x', '\n12345678')]:
            with self.subTest(ssid=ssid, password_length=len(password)):
                with self.assertRaises(ValueError):
                    WifiControl().submit({'action': 'connect', 'ssid': ssid, 'password': password})

    def test_wifi_quotes_are_encoded_not_executed(self):
        control = WifiControl()
        ssid = "room'; $(id)"
        password = 'test-only-password'
        control.submit({'action': 'connect', 'ssid': ssid, 'password': password})
        job = control.jobs.get_nowait()
        self.assertEqual(bytes.fromhex(job['ssid_hex']).decode(), ssid)
        self.assertRegex(job['psk'], r'^[a-f0-9]{64}$')
        self.assertNotIn(password, repr(job))
        self.assertNotIn(password, repr(control.snapshot()))


if __name__ == '__main__':
    unittest.main()

class CameraIPFreshnessTests(unittest.TestCase):
    def check_source(self,wifi,expected):
        source={'ip':'10.0.0.20','encoder':{},'last_seen':80.0}
        updates=[]
        def api(path,payload=None):
            if 'config/paths/get' in path:return {'source':'rtsp://10.0.0.20:8554/camera'}
            if payload is not None:updates.append(payload)
            return {'ready':True,'tracks':['H264']}
        with patch.object(camera,'SOURCE',source),patch.object(camera,'SOURCE_FILE','/nonexistent-test/source.json'),patch.object(camera,'api',side_effect=api),patch.object(camera.time,'monotonic',return_value=100.0):
            result=camera.status(wifi)
        self.assertEqual(result['ip'],expected)
        return updates

    def test_failed_wifi_poll_cannot_restore_old_dhcp_address(self):
        self.assertFalse(self.check_source({'ip':'10.0.0.19','state':'error','age_s':1},'10.0.0.20'))

    def test_older_wifi_sample_cannot_override_newer_camera_beacon(self):
        self.assertFalse(self.check_source({'ip':'10.0.0.19','state':'connected','age_s':40},'10.0.0.20'))

    def test_newer_uart_poll_can_retarget_relay_after_dhcp_change(self):
        updates=self.check_source({'ip':'10.0.0.21','state':'connected','age_s':1},'10.0.0.21')
        self.assertEqual(updates,[{'source':'rtsp://10.0.0.21:8554/camera'}])
