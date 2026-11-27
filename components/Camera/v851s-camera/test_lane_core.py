import ctypes as ct
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]


class Point(ct.Structure):
    _fields_ = [('x', ct.c_float), ('y', ct.c_float)]


class Lane(ct.Structure):
    _fields_ = [('score', ct.c_float), ('prior', ct.c_int), ('count', ct.c_int), ('points', Point * 72)]


class LaneCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        lib = Path(cls.temporary.name) / 'lane.so'
        subprocess.run(['g++', '-std=c++11', '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC',
                        str(HERE / 'lane_core.cpp'), '-o', str(lib)], check=True)
        cls.lib = ct.CDLL(str(lib))
        u8 = np.ctypeslib.ndpointer(dtype=np.uint8, flags='C_CONTIGUOUS')
        f32 = np.ctypeslib.ndpointer(dtype=np.float32, flags='C_CONTIGUOUS')
        cls.lib.lane_preprocess.argtypes = [u8, u8] + [ct.c_int] * 5 + [u8]
        cls.lib.lane_decode.argtypes = [f32, ct.c_int, ct.c_int, ct.POINTER(Lane), ct.c_int]
        cls.lib.lane_draw_nv21.argtypes = [u8, u8] + [ct.c_int] * 3 + [ct.POINTER(Lane), ct.c_int]
        spec = importlib.util.spec_from_file_location('decoder', PROJECT / 'NPUDocs/examples/clrnet_postprocess.py')
        cls.decoder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.decoder)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_decoder_matches_original_and_uint8_emulation(self):
        work = PROJECT / 'NPUWork/clrnet_tusimple_uint8'
        files = list((work / 'calibration').glob('*_reference.npy')) + list((work / 'validation_uint8').glob('*/predictions.npy'))
        self.assertEqual(len(files), 4)
        for path in files:
            raw = np.load(path).astype(np.float32)
            lanes = (Lane * 5)()
            count = self.lib.lane_decode(raw, 2704, 2028, lanes, 5)
            expected = self.decoder.postprocess(raw, 2704, 2028)
            self.assertEqual(count, len(expected), str(path))
            for actual, reference in zip(lanes[:count], expected):
                self.assertEqual(actual.prior, reference['prior_index'])
                self.assertAlmostEqual(actual.score, reference['score'], places=6)
                points = [[p.x, p.y] for p in actual.points[:actual.count]]
                np.testing.assert_allclose(points, reference['points'], atol=.001)

    def test_nv21_crop_resize_bgr_and_stride(self):
        rng = np.random.default_rng(11)
        w, h, stride = 64, 48, 80
        y = rng.integers(16, 236, (h, stride), dtype=np.uint8)
        vu = rng.integers(16, 241, (h // 2, stride), dtype=np.uint8)
        for full in (0, 1):
            output = np.full((3, 320, 800), 123, np.uint8)
            self.assertEqual(self.lib.lane_preprocess(y, vu, w, h, stride, stride, full, output), 0)
            v = np.repeat(np.repeat(vu[:, :w:2].astype(int) - 128, 2, 0), 2, 1)
            u = np.repeat(np.repeat(vu[:, 1:w:2].astype(int) - 128, 2, 0), 2, 1)
            c = np.maximum(0, y[:, :w].astype(int) - (0 if full else 16)) * (256 if full else 298)
            channels = [c + (454 if full else 516)*u, c - (88 if full else 100)*u - (183 if full else 208)*v, c + (359 if full else 409)*v]
            bgr = np.stack([np.clip((ch+128) >> 8, 0, 255) for ch in channels], axis=2).astype(np.uint8)
            reference = cv2.resize(bgr[round(h*160/720):], (800, 320)).transpose(2, 0, 1)
            self.assertLessEqual(np.abs(output.astype(int)-reference).max(), 1)
        self.assertEqual(self.lib.lane_preprocess(y, vu, w, h, w-1, stride, 0, output), -1)

    def test_invalid_and_empty_predictions(self):
        raw = np.zeros((1, 192, 78), np.float32)
        raw[..., 0] = 10
        lanes = (Lane * 5)()
        self.assertEqual(self.lib.lane_decode(raw, 640, 480, lanes, 5), 0)
        raw[:] = np.nan
        self.assertEqual(self.lib.lane_decode(raw, 640, 480, lanes, 5), 0)

    def test_nv21_overlay_respects_edges_and_padding(self):
        w, h, stride = 32, 24, 40
        y = np.full((h, stride), 16, np.uint8)
        vu = np.full((h // 2, stride), 128, np.uint8)
        lanes = (Lane * 1)()
        lanes[0].count = 2
        lanes[0].points[0] = Point(0, 0)
        lanes[0].points[1] = Point(w-1, h-1)
        self.lib.lane_draw_nv21(y, vu, w, h, stride, lanes, 1)
        self.assertEqual(y[0, 0], 150)
        self.assertEqual(y[-1, w-1], 150)
        self.assertTrue(np.all(y[:, w:] == 16))
        self.assertTrue(np.all(vu[:, w:] == 128))
        self.assertEqual(tuple(vu[0, :2]), (21, 44))


if __name__ == '__main__':
    unittest.main()
