import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from calibration import CalibrationStore, object_points, solve_camera, solve_rig, detect_board
import server

CONFIG = dict(kind='camera', cols=9, rows=6, square_mm=25, geometry_confirmed=True)
K = np.array([[600., 0, 320], [0, 610., 240], [0, 0, 1]])
CAMERA = dict(id='a'*32, kind='camera', image_size=[640, 480], camera_matrix=K.tolist(), distortion=np.zeros((1,5)).tolist())


def synthetic_samples(count=30, plane=False):
    rng = np.random.default_rng(12)
    samples = []
    origin = np.array([.025, -.01, .005])
    rays = np.c_[np.linspace(-.3,.3,16), np.tile(np.linspace(-.2,.2,4),4), np.ones(16)]
    rays /= np.linalg.norm(rays,axis=1)[:,None]
    for i in range(count):
        rotation = rng.uniform(-.5,.5,3)
        translation = np.array([rng.uniform(-.28,.15), rng.uniform(-.23,.1), rng.uniform(.6,1.7)])
        corners, _ = cv2.projectPoints(object_points(CONFIG), rotation, translation, K, np.zeros(5))
        sample = dict(corners=corners.reshape(-1,2).tolist())
        if plane:
            normal = cv2.Rodrigues(rotation)[0][:,2]
            offset = -normal @ translation
            ranges = -(normal @ origin + offset)/(rays @ normal)
            sample['tof'] = {'d': np.r_[ranges*1000, np.zeros(48)].tolist()}
        samples.append(sample)
    return samples, origin, rays


class CalibrationTests(unittest.TestCase):
    def test_no_board_is_not_a_calibration(self):
        with self.assertRaises(ValueError):
            detect_board(np.zeros((480,640,3),np.uint8), CONFIG)
        with self.assertRaises(ValueError):
            solve_camera([], CONFIG, [640,480])

    def test_camera_recovers_known_intrinsics_and_checks_separate_views(self):
        samples, _, _ = synthetic_samples()
        result = solve_camera(samples, CONFIG, [640,480])
        np.testing.assert_allclose(result['camera_matrix'], K, atol=.05)
        self.assertLess(max(result['check_rms_px']), .01)

    def test_rig_recovers_projection_without_assumed_fov(self):
        samples, origin, rays = synthetic_samples(35, True)
        result = solve_rig(samples, CONFIG, CAMERA)
        self.assertEqual(sum(result['valid_zones']),16)
        self.assertLess(result['check_rms_mm'],.1)
        np.testing.assert_allclose(result['origin_camera_m'], origin, atol=.001)
        np.testing.assert_allclose(np.array(result['rays_camera'])[:16], rays, atol=.001)
        with self.assertRaises(ValueError):
            solve_rig(samples[:4],CONFIG,CAMERA)

    def test_versions_restore_and_size_change_invalidates(self):
        with tempfile.TemporaryDirectory() as folder:
            store=CalibrationStore(folder)
            store.start(CONFIG,[640,480])
            from calibration import write_json
            write_json(Path(folder)/('a'*32+'.json'),dict(CAMERA,created_at=1))
            store.activate('a'*32,[640,480])
            self.assertTrue(store.status([640,480])['compatible'])
            self.assertFalse(store.status([1280,720])['compatible'])
            with self.assertRaises(ValueError): store.activate('a'*32,[1280,720])
            with self.assertRaises(ValueError): store.result('../active')
            store2=CalibrationStore(folder)
            self.assertEqual(store2.status([640,480])['active']['camera'],'a'*32)

    def test_session_rejects_unconfirmed_measurements(self):
        with tempfile.TemporaryDirectory() as folder:
            store=CalibrationStore(folder)
            with self.assertRaises(ValueError): store.start(dict(CONFIG,geometry_confirmed=False),[640,480])
            with self.assertRaises(ValueError): store.start(dict(CONFIG,square_mm=float('nan')),[640,480])
            with self.assertRaises(ValueError): store.start(dict(CONFIG,kind='rig'),[640,480])

    def test_capture_persists_sample_and_rejects_duplicate_or_resolution_change(self):
        with tempfile.TemporaryDirectory() as folder:
            store = CalibrationStore(folder)
            store.start(CONFIG, [640,480])
            sample = synthetic_samples()[0][0]
            image = np.zeros((480,640,3), np.uint8)
            with patch('calibration.detect_board', return_value=np.array(sample['corners'])):
                self.assertEqual(store.add_sample(image), 1)
                with self.assertRaises(ValueError): store.add_sample(image)
                with self.assertRaises(ValueError): store.add_sample(np.zeros((720,1280,3),np.uint8))
            saved = store.status([640,480])['session']['samples'][0]
            self.assertTrue((Path(folder)/saved['image']).is_file())

    def test_api_rejects_foreign_requests_and_empty_capture(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(server,'CALIBRATION',CalibrationStore(folder)):
            with server.app.test_client() as client:
                with client.get('/calibration') as r:
                    self.assertEqual(r.status_code,302)
                    self.assertEqual(r.headers['Location'],'/#calibration')
                self.assertEqual(client.get('/api/calibration/status').status_code,200)
                self.assertEqual(client.post('/api/calibration/solve',json={}).status_code,400)
                self.assertEqual(client.post('/api/calibration/start',json={},headers={'Origin':'https://foreign.invalid'}).status_code,403)
                self.assertEqual(client.post('/api/calibration/start',data='text').status_code,400)
                self.assertEqual(client.post('/api/calibration/start',json=[]).status_code,400)
                self.assertEqual(client.post('/api/calibration/capture',json={}).status_code,400)


if __name__ == '__main__':
    unittest.main()
