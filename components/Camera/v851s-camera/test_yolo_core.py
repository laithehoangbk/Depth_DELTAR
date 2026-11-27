"""Check embedded preprocessing/postprocessing against independent PC references."""
import ctypes as ct
import json
from pathlib import Path
import subprocess
import sys
import unittest

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "NPUDocs/examples"))
from yolov8s_reference import decode, nms


class Box(ct.Structure):
    _fields_ = [(name, ct.c_float) for name in ("x1", "y1", "x2", "y2", "score")]


class Letterbox(ct.Structure):
    _fields_ = [("ratio", ct.c_float)] + [(name, ct.c_int) for name in ("left", "top", "width", "height")]


class Tensor(ct.Structure):
    _fields_ = [("data", ct.POINTER(ct.c_uint8)), ("channels", ct.c_int), ("grid", ct.c_int),
                ("scale", ct.c_float), ("zero", ct.c_int)]


def pointer(array):
    return array.ctypes.data_as(ct.POINTER(ct.c_uint8))


class YoloCoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run(["g++", "-std=c++11", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                        str(HERE / "yolo_core.cpp"), "-o", str(HERE / "build/libyolo_core.so")], check=True)
        cls.lib = ct.CDLL(str(HERE / "build/libyolo_core.so"))
        cls.lib.yolo_preprocess.argtypes = [ct.c_void_p, ct.c_void_p] + [ct.c_int] * 5 + [ct.c_void_p, ct.POINTER(Letterbox)]
        cls.lib.yolo_preprocess_mode.argtypes = cls.lib.yolo_preprocess.argtypes + [ct.c_int]
        cls.lib.yolo_preprocess_sized.argtypes = cls.lib.yolo_preprocess.argtypes + [ct.c_int, ct.c_int]
        cls.lib.yolo_postprocess_model.argtypes = [ct.POINTER(Tensor), ct.POINTER(Letterbox), ct.POINTER(Box)] + [ct.c_int]*3
        cls.lib.yolo_pack_nv21_320.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_int, ct.c_void_p]
        cls.lib.yolo_postprocess.argtypes = [ct.POINTER(Tensor), ct.POINTER(Letterbox), ct.POINTER(Box), ct.c_int]
        cls.lib.yolo_draw_nv21.argtypes = [ct.c_void_p, ct.c_void_p] + [ct.c_int] * 3 + [ct.POINTER(Box), ct.c_int]

    def test_letterbox_stride_rgb_range_padding(self):
        rng = np.random.default_rng(19)
        for w, h in ((640, 480), (640, 360), (100, 222)):
            for full in (0, 1):
                with self.subTest(size=(w, h), full=full):
                    y = rng.integers(0, 256, (h, w + 16), dtype=np.uint8)
                    vu = rng.integers(0, 256, (h // 2, w + 32), dtype=np.uint8)
                    c = np.maximum(y[:, :w].astype(np.int32) - (0 if full else 16), 0)
                    v = (vu[:, :w:2].astype(np.int32) - 128).repeat(2, 0).repeat(2, 1)
                    u = (vu[:, 1:w:2].astype(np.int32) - 128).repeat(2, 0).repeat(2, 1)
                    if full:
                        rgb = np.stack(((256*c+359*v+128)>>8, (256*c-88*u-183*v+128)>>8,
                                        (256*c+454*u+128)>>8), -1)
                    else:
                        rgb = np.stack(((298*c+409*v+128)>>8, (298*c-100*u-208*v+128)>>8,
                                        (298*c+516*u+128)>>8), -1)
                    rgb = rgb.clip(0, 255).astype(np.uint8)
                    ratio = min(320/w, 320/h); rw, rh = round(w*ratio), round(h*ratio)
                    left, top = (320-rw)//2, (320-rh)//2
                    expected = np.full((320, 320, 3), 114, dtype=np.uint8)
                    expected[top:top+rh, left:left+rw] = cv2.resize(rgb, (rw, rh), interpolation=cv2.INTER_LINEAR)
                    out = np.full(307200+16, 0xAB, dtype=np.uint8); lb = Letterbox()
                    self.assertEqual(self.lib.yolo_preprocess(pointer(y), pointer(vu), w, h, w+16, w+32,
                                                              full, pointer(out), ct.byref(lb)), 0)
                    self.assertLessEqual(np.abs(out[:307200].reshape(3, 320, 320).astype(int) -
                                               expected.transpose(2, 0, 1).astype(int)).max(), 1)
                    self.assertTrue((out[307200:] == 0xAB).all())
                    self.assertEqual((lb.left, lb.top), (left, top))

    def test_sign_640_centered_letterbox(self):
        rng = np.random.default_rng(197)
        # Include padded strides, horizontal padding and a SIMD tail (width 638).
        for w, h in ((640, 480), (480, 640), (638, 480), (1280, 720)):
            for full in (0, 1):
                y = rng.integers(0, 256, (h, w+16), dtype=np.uint8)
                vu = rng.integers(0, 256, (h//2, w+32), dtype=np.uint8)
                c = np.maximum(y[:, :w].astype(np.int32)-(0 if full else 16), 0)
                v = (vu[:, :w:2].astype(np.int32)-128).repeat(2,0).repeat(2,1)
                u = (vu[:, 1:w:2].astype(np.int32)-128).repeat(2,0).repeat(2,1)
                rgb = np.stack(((256*c+359*v+128)>>8, (256*c-88*u-183*v+128)>>8,
                                (256*c+454*u+128)>>8),-1) if full else np.stack(
                    ((298*c+409*v+128)>>8,(298*c-100*u-208*v+128)>>8,(298*c+516*u+128)>>8),-1)
                ratio = min(640/w,640/h); rw,rh=round(w*ratio),round(h*ratio)
                left,top=(640-rw)//2,(640-rh)//2
                expected=np.full((640,640,3),114,dtype=np.uint8)
                expected[top:top+rh,left:left+rw]=cv2.resize(rgb.clip(0,255).astype(np.uint8),(rw,rh))
                out=np.full(3*640*640+16,0xAB,dtype=np.uint8); lb=Letterbox()
                self.assertEqual(self.lib.yolo_preprocess_sized(pointer(y),pointer(vu),w,h,w+16,w+32,
                    full,pointer(out),ct.byref(lb),640,3),0)
                self.assertEqual((lb.left,lb.top),(left,top))
                self.assertTrue((out[3*640*640:]==0xAB).all())
                np.testing.assert_allclose(out[:3*640*640].reshape(3,640,640),expected.transpose(2,0,1),atol=1)

    def test_sign_dfl_and_inverse_letterbox(self):
        # Independent NumPy DFL/NMS decoder from the conversion validation.
        from convert_yolo8n_sign_v851s import detections
        work=PROJECT/'NPUWork/yolo8n_640_uint8_TrafficSign'
        meta=json.loads((work/'deployment.json').read_text())
        arrays=[]; floats=[]; tensors=[]
        for item in meta['outputs']:
            i=item['index']; shape=item['shape_nchw']
            path=next((work/'validation_uint8').glob(f'iter_0_*out0_{i}_out0_*.tensor'))
            value=np.loadtxt(path,dtype=np.float32).reshape(shape)
            q=np.rint(value/item['scale']+item['zero_point']).clip(0,255).astype(np.uint8)
            arrays.append(q); floats.append((q.astype(np.float32)-item['zero_point'])*item['scale'])
            tensors.append(Tensor(pointer(q),shape[1],shape[2],item['scale'],item['zero_point']))
        expected=detections(floats); self.assertGreater(len(expected),0)
        boxes=(Box*100)(); lb=Letterbox(1,0,80,640,480)
        count=self.lib.yolo_postprocess_model((Tensor*6)(*tensors),ct.byref(lb),boxes,100,640,1)
        expected=sorted(expected,key=lambda b:-b['score'])
        self.assertEqual(count,len(expected))
        for box,ref in zip(boxes[:count],expected):
            coords=np.array(ref['xyxy_letterbox'])-np.array([0,80,0,80])
            coords=np.clip(coords,0,[640,480,640,480])
            np.testing.assert_allclose([box.x1,box.y1,box.x2,box.y2],coords,atol=0.5)  # Equal UINT8 scores can select adjacent NMS anchors.
            self.assertAlmostEqual(box.score,ref['score'],places=6)

    def test_integer_half_matches_reference_exactly(self):
        rng = np.random.default_rng(71)
        for full in (0, 1):
            y = rng.integers(0, 256, (480, 672), dtype=np.uint8)
            vu = rng.integers(0, 256, (240, 656), dtype=np.uint8)
            outputs = []
            for mode in (1, 2):
                out = np.full(307200+16, 0xAB, dtype=np.uint8); lb = Letterbox()
                self.assertEqual(self.lib.yolo_preprocess_mode(pointer(y), pointer(vu), 640, 480,
                    672, 656, full, pointer(out), ct.byref(lb), mode), 0)
                self.assertTrue((out[307200:] == 0xAB).all())
                outputs.append(out[:307200])
            np.testing.assert_array_equal(*outputs)

    def test_pack_resized_nv21_matches_reference(self):
        rng = np.random.default_rng(83)
        y = rng.integers(0, 256, (240, 320), dtype=np.uint8)
        vu = rng.integers(0, 256, (120, 320), dtype=np.uint8)
        for full in (0, 1):
            expected = np.zeros(307200, dtype=np.uint8)
            out = np.full(307200+16, 0xAB, dtype=np.uint8); lb = Letterbox()
            self.assertEqual(self.lib.yolo_preprocess_mode(pointer(y), pointer(vu), 320, 240,
                320, 320, full, pointer(expected), ct.byref(lb), 1), 0)
            self.assertEqual(self.lib.yolo_pack_nv21_320(pointer(y), pointer(vu), full, pointer(out)), 0)
            np.testing.assert_array_equal(out[:307200], expected)
            self.assertTrue((out[307200:] == 0xAB).all())

    def tensors(self):
        work = PROJECT / "NPUWork/yolov8s_320_uint8"
        meta = json.loads((work / "deployment.json").read_text())
        arrays, tensors, floats = [], [], []
        for item in meta["outputs"]:
            index = item["index"]
            file = next((work / "validation_uint8").glob(f"*Conv_out0_{index}_out0_*.tensor"))
            f = np.loadtxt(file, dtype=np.float32).reshape(item["shape_nchw"])
            q = np.rint(f/item["scale"] + item["zero_point"]).clip(0, 255).astype(np.uint8)
            arrays.append(q)
            tensors.append(Tensor(pointer(q), q.shape[1], q.shape[2], item["scale"], item["zero_point"]))
            floats.append((q.astype(np.float32)-item["zero_point"])*item["scale"])
        return arrays, tensors, floats

    def test_person_dfl_nms_shuffled_outputs(self):
        arrays, tensors, floats = self.tensors()
        b, s, c = decode([a.copy() for a in floats]); keep = [i for i in nms(b, s, c) if c[i] == 0]
        lb = Letterbox(0.5, 0, 40, 640, 480)
        result = (Box*100)()
        shuffled = (Tensor*6)(*(tensors[i] for i in (5, 0, 2, 1, 4, 3)))
        count = self.lib.yolo_postprocess(shuffled, ct.byref(lb), result, 100)
        self.assertEqual(count, len(keep)); self.assertEqual(count, 6)
        for actual, index in zip(result, keep):
            expected = (b[index] - [0, 40, 0, 40]) / 0.5
            expected = np.clip(expected, [0, 0, 0, 0], [640, 480, 640, 480])
            np.testing.assert_allclose([actual.x1, actual.y1, actual.x2, actual.y2], expected, atol=0.002)
            self.assertAlmostEqual(actual.score, float(s[index]), places=5)

    def test_no_person_and_invalid_input(self):
        arrays, tensors, _ = self.tensors()
        for q in arrays[1::2]: q.fill(0)
        result = (Box*100)(); lb = Letterbox(1, 0, 0, 320, 320)
        self.assertEqual(self.lib.yolo_postprocess((Tensor*6)(*tensors), ct.byref(lb), result, 100), 0)
        self.assertEqual(self.lib.yolo_postprocess((Tensor*6)(*tensors), ct.byref(lb), result, 0), -1)
        self.assertEqual(self.lib.yolo_preprocess(None, None, 640, 480, 640, 640, 1, None, ct.byref(lb)), -1)

    def test_draw_clips_without_overflow(self):
        y = np.full(64*48+16, 0xAB, dtype=np.uint8)
        vu = np.full(64*24+16, 0xAB, dtype=np.uint8)
        boxes = (Box*2)(Box(-20, -20, 100, 100, 0.9), Box(0, 0, 1, 1, 0.25))
        self.lib.yolo_draw_nv21(pointer(y), pointer(vu), 64, 48, 64, boxes, 2)
        self.assertTrue((y[-16:] == 0xAB).all()); self.assertTrue((vu[-16:] == 0xAB).all())


if __name__ == "__main__":
    unittest.main()
