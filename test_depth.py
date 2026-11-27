import unittest
import numpy as np
from server import app, preview_depth, valid_distances, state, lock
from run_deltar import validate_input


class DepthTests(unittest.TestCase):
    def test_tof_validation(self):
        for data in ([], [0]*63, [float('nan')]*64, [-1]*64):
            with self.assertRaises(ValueError):
                valid_distances(data)

    def test_empty_depth_not_hallucinated(self):
        depth, _ = preview_depth([0]*64)
        self.assertTrue((depth == 0).all())

    def test_constant_plane(self):
        depth, _ = preview_depth([1500]*64)
        np.testing.assert_allclose(depth, 1500)

    def test_capture_without_sources(self):
        with app.test_client() as client:
            self.assertEqual(client.post('/api/capture').status_code, 409)
            self.assertEqual(client.get('/stream/bad').status_code, 404)
            with client.get('/') as response:
                self.assertEqual(response.status_code, 200)

    def test_deltar_requires_real_distribution(self):
        data = dict(rgb=np.zeros((480,640,3), np.uint8), hist_data=np.ones((64,2)),
                    rect_data=np.tile([0,0,56,56],(64,1)), mask=np.ones(64,bool))
        validate_input(data)
        data['hist_data'][:,1] = 0
        with self.assertRaises(ValueError):
            validate_input(data)


if __name__ == '__main__':
    unittest.main()
