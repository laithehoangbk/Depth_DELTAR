import io
import unittest
from unittest.mock import patch
import urllib.error
import numpy as np
import server


class Upstream(io.BytesIO):
    status = 202


class CameraSettingsTests(unittest.TestCase):
    def test_page_and_config_proxy_do_not_own_serial(self):
        with server.app.test_client() as client:
            with client.get('/camera') as r:
                self.assertEqual(r.status_code, 200)
                self.assertIn(b'camera-settings.js', r.data)
            with patch.object(server.urllib.request, 'urlopen', return_value=Upstream(b'{"ok":true}')) as call:
                r = client.post('/api/camera/config', json={'settings': {}})
            self.assertEqual(r.status_code, 202)
            self.assertEqual(call.call_args.args[0].full_url, server.CAMERA_CONFIG_URL)

    def test_post_rejects_foreign_origin_form_and_large_request(self):
        with server.app.test_client() as client, patch.object(server.urllib.request, 'urlopen') as call:
            self.assertEqual(client.post('/api/camera/config', json={}, headers={'Origin': 'https://foreign.invalid'}).status_code, 403)
            self.assertEqual(client.post('/api/camera/config', data='settings=1').status_code, 400)
            self.assertEqual(client.post('/api/camera/config', json={'settings': 'x'*3000}).status_code, 400)
            call.assert_not_called()

    def test_upstream_failure_is_explained(self):
        with server.app.test_client() as client:
            with patch.object(server.urllib.request, 'urlopen', side_effect=OSError('offline')):
                self.assertEqual(client.get('/api/camera/config').status_code, 503)
            error = urllib.error.HTTPError('http://local', 400, 'Bad config', {}, io.BytesIO(b'{"error":"bad QP"}'))
            with patch.object(server.urllib.request, 'urlopen', side_effect=error):
                r = client.post('/api/camera/config', json={'settings': {}})
                self.assertEqual(r.status_code, 400)
                self.assertEqual(r.json['error'], 'bad QP')

    def test_snapshot_uses_fresh_camera_without_tof(self):
        with server.app.test_client() as client:
            with patch.object(server, 'snapshot', return_value={'rgb': None, 'rgb_age_s': 50}):
                self.assertEqual(client.get('/api/camera/snapshot.png').status_code, 503)
            with patch.object(server, 'snapshot', return_value={'rgb': np.zeros((480,640,3), np.uint8), 'rgb_age_s': 0.01}):
                r = client.get('/api/camera/snapshot.png')
                self.assertEqual(r.status_code, 200)
                self.assertTrue(r.data.startswith(b'\x89PNG'))


if __name__ == '__main__':
    unittest.main()
