"""Run upstream DELTAR on calibrated RGB + per-zone distributions.
Edit constants or environment variables; no CLI parser is introduced.
"""
import os
import json
from pathlib import Path
import sys
import types
from types import SimpleNamespace

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent
INPUT_PATH = Path(os.environ.get('DELTAR_INPUT', ROOT / 'data/input.npz'))
WEIGHT_PATH = Path(os.environ.get('DELTAR_WEIGHTS', ROOT / 'deltar/nyu.pt'))
OUTPUT_DIR = Path(os.environ.get('DELTAR_OUTPUT', ROOT / 'outputs'))
DEVICE = os.environ.get('DELTAR_DEVICE', 'cuda:0')


def validate_input(data):
    rgb = data['rgb']
    hist = np.asarray(data['hist_data'], dtype=np.float32)
    rect = np.asarray(data['rect_data'], dtype=np.float32)
    mask = np.asarray(data['mask'], dtype=bool)
    if rgb.shape != (480, 640, 3) or rgb.dtype != np.uint8:
        raise ValueError('rgb phải là uint8 RGB [480,640,3]')
    if hist.shape != (64, 2) or rect.shape != (64, 4) or mask.shape != (64,):
        raise ValueError('Cần hist_data [64,2], rect_data [64,4], mask [64]')
    if not np.isfinite(hist).all() or not np.isfinite(rect).all():
        raise ValueError('Đầu vào chứa NaN/Inf')
    if not mask.any() or (hist[mask, 1] <= 0).any() or (hist[mask, 0] <= 0).any():
        raise ValueError('Vùng hợp lệ phải có mean và std dương, đơn vị mét')
    if (rect[:, 2:] <= rect[:, :2]).any() or (np.abs(rect) > 1280).any():
        raise ValueError('rect_data phải là [y0,x0,y1,x1], biên hữu hạn gần khung 480x640')
    return rgb, hist, rect, mask


def cuda_device(torch, requested=DEVICE):
    device = torch.device(requested)
    if device.type != 'cuda':
        raise RuntimeError('DELTAR được cấu hình bắt buộc dùng CUDA; đặt DELTAR_DEVICE=cuda:0.')
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA không khả dụng. Kiểm tra NVIDIA driver và PyTorch CUDA; không tự chuyển sang CPU.')
    index = device.index if device.index is not None else 0
    if not 0 <= index < torch.cuda.device_count():
        raise RuntimeError(f'GPU cuda:{index} không tồn tại.')
    torch.cuda.set_device(index)
    return torch.device('cuda', index)


def main():
    import torch
    device = cuda_device(torch)
    print(f'[INFO] DELTAR device: {device} / {torch.cuda.get_device_name(device)}')
    if not INPUT_PATH.exists():
        raise FileNotFoundError(f'Thiếu đầu vào đã hiệu chuẩn: {INPUT_PATH}. Xem README.md')
    if not WEIGHT_PATH.exists():
        raise FileNotFoundError(f'Thiếu pretrained weights: {WEIGHT_PATH}. Tải từ README upstream.')
    with np.load(INPUT_PATH, allow_pickle=False) as data:
        rgb, hist, rect, mask = validate_input(data)
    from torch.utils.data._utils.collate import default_collate
    # Upstream fusion imports a global argparse config. Supply exactly the fields
    # required by inference without executing its CLI parser or modifying vendor.
    config = SimpleNamespace(zone_sample_num=16, sample_uniform=False,
                             attention_layer=['hist2image', 'image', 'hist2image', 'image'])
    sys.path.insert(0, str(ROOT / 'vendor/deltar'))
    module = types.ModuleType('src.config')
    module.args = config
    sys.modules['src.config'] = module
    from src.models.deltar import Deltar
    from src.utils.dataloader import sample_point_from_hist_parallel, patch_info_from_rect_data
    model = Deltar(n_bins=256, min_val=1e-3, max_val=10, norm='linear', pretrained_encoder=False)
    weights = torch.load(WEIGHT_PATH, map_location='cpu', weights_only=True)
    model.load_state_dict(weights, strict=True)
    model.to(device).eval()
    rect_tensor = torch.from_numpy(rect)
    sample = sample_point_from_hist_parallel(torch.from_numpy(hist), torch.from_numpy(mask), config)
    image = torch.from_numpy(rgb.astype(np.float32) / 255).permute(2, 0, 1)
    mean = torch.tensor([.485, .456, .406])[:, None, None]
    std = torch.tensor([.229, .224, .225])[:, None, None]
    additional = {'hist_data': sample.unsqueeze(0).to(device),
                  'rect_data': rect_tensor.unsqueeze(0).to(device),
                  'mask': torch.from_numpy(mask).unsqueeze(0).to(device),
                  'patch_info': default_collate([patch_info_from_rect_data(rect_tensor)])}
    if next(model.parameters()).device != device:
        raise RuntimeError('Mô hình chưa được đưa lên GPU yêu cầu.')
    torch.cuda.reset_peak_memory_stats(device)
    started, finished = torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True)
    started.record()
    with torch.inference_mode():
        _, depth = model({'rgb': ((image - mean) / std).unsqueeze(0).to(device), 'additional': additional})
        depth = torch.nn.functional.interpolate(depth, (480, 640), mode='bilinear', align_corners=True)
    finished.record()
    torch.cuda.synchronize(device)
    runtime = dict(device=str(depth.device), gpu=torch.cuda.get_device_name(device),
                   cuda_build=torch.version.cuda, torch_version=torch.__version__,
                   inference_ms=started.elapsed_time(finished), warmup=False,
                   peak_allocated_mb=torch.cuda.max_memory_allocated(device)/1024**2,
                   input_path=str(INPUT_PATH.resolve()), weights=str(WEIGHT_PATH.resolve()))
    if depth.device != device:
        raise RuntimeError('Output DELTAR không nằm trên CUDA yêu cầu.')
    depth_m = depth.squeeze().cpu().numpy()
    if not np.isfinite(depth_m).all():
        raise ValueError('Mô hình trả depth không hữu hạn')
    depth_m = np.clip(depth_m, .001, 10)
    OUTPUT_DIR.mkdir(exist_ok=True)
    (OUTPUT_DIR / 'runtime.json').write_text(json.dumps(runtime, indent=2))
    print('[INFO] CUDA inference:', json.dumps(runtime))
    np.save(OUTPUT_DIR / 'depth_m.npy', depth_m)
    cv2.imwrite(str(OUTPUT_DIR / 'depth_mm.png'), (depth_m * 1000).round().astype('uint16'))
    color = cv2.applyColorMap((np.clip(depth_m / 4, 0, 1) * 255).astype('uint8'), cv2.COLORMAP_TURBO)
    cv2.imwrite(str(OUTPUT_DIR / 'depth_preview.png'), color)
    print(f'[INFO] DELTAR depth saved: {OUTPUT_DIR} (meters NPY / millimeters PNG)')


if __name__ == '__main__':
    main()
