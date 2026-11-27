"""Compare actual V851S output tensors with ACUITY UINT8 emulation."""
import ctypes as ct
import json
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT/'NPUDocs/examples'))
from convert_yolo8n_sign_v851s import detections
from validate_yolov8s_acuity import match_detections
from test_yolo_core import Tensor, Box, Letterbox, pointer

WORK = PROJECT/'NPUWork/yolo8n_640_uint8_TrafficSign'
BOARD = HERE/'logs/sign-board'


def main():
    metadata=json.loads((WORK/'deployment.json').read_text())
    metrics=[]; actual=[]; reference=[]; arrays=[]; tensors=[]
    for item in metadata['outputs']:
        i=item['index']; shape=item['shape_nchw']; scale=item['scale']; zero=item['zero_point']
        q=np.fromfile(BOARD/f'output{i}.bin',dtype=np.uint8).reshape(shape)
        arrays.append(q); actual.append((q.astype(np.float32)-zero)*scale)
        path=next((WORK/'validation_uint8').glob(f'iter_0_*out0_{i}_out0_*.tensor'))
        ref=np.loadtxt(path,dtype=np.float32).reshape(shape)
        rq=np.rint(ref/scale+zero).clip(0,255).astype(np.uint8)
        reference.append((rq.astype(np.float32)-zero)*scale)
        delta=np.abs(q.astype(int)-rq.astype(int))
        h=actual[-1].ravel().astype(np.float64); r=reference[-1].ravel().astype(np.float64)
        cosine=float(np.dot(h,r)/(np.linalg.norm(h)*np.linalg.norm(r)))
        metrics.append(dict(cosine_similarity=cosine,index=i,shape=list(shape),exact_fraction=float((delta==0).mean()),
                            max_uint8_delta=int(delta.max()),mean_uint8_delta=float(delta.mean())))
        tensors.append(Tensor(pointer(q),shape[1],shape[2],scale,zero))
    detected=detections(actual); expected=detections(reference)
    matched=match_detections(expected,detected)
    # Verify the embedded C decoder against the same real hardware tensors.
    lib=ct.CDLL(str(HERE/'build/libyolo_core.so'))
    lib.yolo_postprocess_model.argtypes=[ct.POINTER(Tensor),ct.POINTER(Letterbox),ct.POINTER(Box)]+[ct.c_int]*3
    boxes=(Box*100)(); lb=Letterbox(1,0,0,640,640)
    count=lib.yolo_postprocess_model((Tensor*6)(*tensors),ct.byref(lb),boxes,100,640,1)
    if count!=len(detected):
        raise RuntimeError('Embedded decoder count mismatch')
    embedded=[dict(class_id=0,score=b.score,xyxy_letterbox=[b.x1,b.y1,b.x2,b.y2]) for b in boxes[:count]]
    embedded_matches=match_detections(detected,embedded)
    input_reference=np.loadtxt(next((WORK/'validation_uint8').glob('iter_0_images*')),dtype=np.float32)
    expected_input=np.rint(input_reference.ravel()*255).clip(0,255).astype(np.uint8)
    input_exact=np.array_equal(expected_input,np.fromfile(HERE/'build/npu-deploy/sign_input.bin',dtype=np.uint8))
    report=dict(input_uint8_exact=input_exact,embedded_comparison=embedded_matches,outputs=metrics,hardware_detections=detected,reference_detections=expected,
                comparison=matched,embedded_decoder_count=count)
    (BOARD/'validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    # Hardware convolution rounding is not bit-exact with PC emulation. Record
    # all UINT8 deltas above, and check similarity plus final detection geometry.
    if not input_exact or any(item['cosine_similarity']<.99 for item in metrics):
        raise RuntimeError('Input mismatch or hardware output cosine below 0.99')
    if len(detected)!=len(expected) or len(matched)!=len(expected) or not expected:
        raise RuntimeError('Hardware/reference detection count mismatch')
    if any(m['iou']<.95 or abs(m['score_delta'])>.02 for m in matched):
        raise RuntimeError('Hardware/reference boxes or scores differ')
    if len(embedded_matches)!=count or any(m['iou']<.95 or abs(m['score_delta'])>1e-6 for m in embedded_matches):
        raise RuntimeError('Embedded decoder differs from NumPy decoder')


if __name__=='__main__':
    main()
