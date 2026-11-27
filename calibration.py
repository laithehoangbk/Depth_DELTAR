"""Local calibration sessions, versioned results and range-to-plane fitting.
The rig model estimates effective zone rays in camera coordinates, not ToF
histograms or a pixel-accurate footprint. No nominal FoV is used as calibration.
"""
import json
import os
from pathlib import Path
import threading
import time
import uuid

import cv2
import numpy as np


def write_json(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
    os.replace(temporary, path)


def object_points(config):
    points = np.zeros((config['cols'] * config['rows'], 3), np.float32)
    points[:, :2] = np.mgrid[:config['cols'], :config['rows']].T.reshape(-1, 2)
    return points * (config['square_mm'] / 1000)


def detect_board(image, config):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    found, corners = cv2.findChessboardCornersSB(
        gray, (config['cols'], config['rows']), cv2.CALIB_CB_NORMALIZE_IMAGE)
    if not found:
        raise ValueError('Chưa thấy đầy đủ bảng checkerboard. Kiểm tra số góc trong, ánh sáng và độ nét.')
    if cv2.contourArea(cv2.convexHull(corners)) / gray.size < .025:
        raise ValueError('Bảng quá nhỏ trong ảnh; đưa bảng gần hơn.')
    return corners.reshape(-1, 2)


def solve_camera(samples, config, size):
    if len(samples) < 15:
        raise ValueError('Cần ít nhất 15 ảnh khác tư thế để tính camera.')
    centers = np.array([np.mean(s['corners'], axis=0) for s in samples]) / size
    if np.ptp(centers[:, 0]) < .2 or np.ptp(centers[:, 1]) < .15:
        raise ValueError('Thiếu độ phủ ảnh: di chuyển bảng sang trái/phải và trên/dưới.')
    obj = object_points(config)
    train = [s for i, s in enumerate(samples) if i % 5 != 0]
    check = [s for i, s in enumerate(samples) if i % 5 == 0]
    rms, k, dist, rotations, _ = cv2.calibrateCamera(
        [obj] * len(train), [np.float32(s['corners']) for s in train], tuple(size), None, None)
    normals = np.array([cv2.Rodrigues(r)[0][:, 2] for r in rotations])
    if np.linalg.svd(normals, compute_uv=False)[-1] < .15:
        raise ValueError('Thiếu góc nghiêng hai hướng; dịch bảng song song chưa đủ để tính intrinsics.')
    errors = []
    for sample in check:
        corners = np.float32(sample['corners'])
        ok, rotation, translation = cv2.solvePnP(obj, corners, k, dist)
        if not ok:
            raise ValueError('Không giải được tư thế bảng ở ảnh kiểm tra.')
        projected, _ = cv2.projectPoints(obj, rotation, translation, k, dist)
        errors.append(float(np.sqrt(np.mean(np.sum((projected.reshape(-1, 2)-corners)**2, axis=1)))))
    if not np.isfinite(k).all() or not np.isfinite(dist).all() or not (0 < k[0, 0] < size[0]*10 and 0 < k[1, 1] < size[1]*10):
        raise ValueError('Thông số camera không hợp lệ; cần thu lại các góc nghiêng đa dạng.')
    if rms > 1 or max(errors) > 1.5:
        raise ValueError(f'Sai số camera cao: train {rms:.2f}px, kiểm tra {max(errors):.2f}px. Thu thêm ảnh rõ nét.')
    return dict(kind='camera', image_size=list(size), camera_matrix=k.tolist(), distortion=dist.tolist(),
                train_rms_px=float(rms), check_rms_px=errors, units='m',
                note='Kiểm tra reprojection trên ảnh riêng; chưa xác nhận độ chính xác đo khoảng cách.')


def board_plane(sample, config, camera):
    ok, rotation, translation = cv2.solvePnP(object_points(config), np.float32(sample['corners']),
        np.array(camera['camera_matrix']), np.array(camera['distortion']))
    if not ok:
        raise ValueError('Không xác định được mặt phẳng bảng.')
    normal = cv2.Rodrigues(rotation)[0][:, 2]
    return normal, float(-normal @ translation.ravel())


def solve_rig(samples, config, camera):
    from scipy.optimize import least_squares
    if len(samples) < 25:
        raise ValueError('Cần ít nhất 25 tư thế mặt phẳng; thay đổi khoảng cách, nghiêng ngang và dọc.')
    planes = [board_plane(s, config, camera) for s in samples]
    normals = np.array([p[0] for p in planes])
    offsets = np.array([p[1] for p in planes])
    ranges = np.array([s['tof']['d'] for s in samples], dtype=float) / 1000
    check = np.arange(len(samples)) % 5 == 0
    train = ~check
    if np.linalg.svd(normals[train], compute_uv=False)[-1] < .25 or np.ptp(np.abs(offsets)) < .3:
        raise ValueError('Mặt phẳng thiếu độ nghiêng hoặc khoảng cách. Không thể xác định hình học tin cậy.')
    valid = (ranges > .05) & (ranges < 4)
    zone_mask = (valid[train].sum(axis=0) >= 10) & (valid[check].sum(axis=0) >= 3)
    zones = np.flatnonzero(zone_mask)
    if len(zones) < 16:
        raise ValueError('Cần ít nhất 16 vùng có đủ phép đo ở cả tập tính và tập kiểm tra.')
    # Solve joint origin + unit direction per zone. Parameters are in camera frame.
    # This relies on distance_mm being a radial range; the UI requires confirmation.
    initial = []
    for z in zones:
        use = train & valid[:, z]
        a = normals[use] * ranges[use, z, None]
        direction = np.linalg.lstsq(a, -offsets[use], rcond=None)[0]
        if direction[2] <= .05:
            raise ValueError('Tia ToF không hướng về camera; kiểm tra dữ liệu/mô hình range.')
        initial.extend(np.clip(direction[:2] / direction[2], -2, 2))
    ii, jj = np.where(valid[:, zones] & train[:, None])

    def unpack(parameters):
        rays = np.c_[parameters[3:].reshape(-1, 2), np.ones(len(zones))]
        return parameters[:3], rays / np.linalg.norm(rays, axis=1)[:, None]

    def residual(parameters):
        origin, rays = unpack(parameters)
        points = origin + ranges[ii, zones[jj], None] * rays[jj]
        return np.sum(normals[ii] * points, axis=1) + offsets[ii]

    fit = least_squares(residual, np.r_[np.zeros(3), initial],
        bounds=(np.r_[[-.3]*3, [-3.]*(2*len(zones))], np.r_[[.3]*3, [3.]*(2*len(zones))]),
        loss='soft_l1', f_scale=.01, max_nfev=300)
    if not fit.success or np.linalg.matrix_rank(fit.jac) < len(fit.x):
        raise ValueError('Bài toán chưa hội tụ hoặc suy biến. Cần tư thế mặt phẳng khác nhau.')
    origin, rays = unpack(fit.x)
    ci, cj = np.where(valid[:, zones] & check[:, None])
    points = origin + ranges[ci, zones[cj], None] * rays[cj]
    errors = np.sum(normals[ci] * points, axis=1) + offsets[ci]
    check_rms = float(np.sqrt(np.mean(errors**2))*1000)
    if check_rms > 30 or np.any(np.abs(origin) > .295):
        raise ValueError(f'Sai số kiểm tra {check_rms:.1f}mm hoặc nghiệm chạm biên. Chưa cho áp dụng.')
    ray_map = np.zeros((64, 3))
    ray_map[zones] = rays
    return dict(kind='rig', image_size=camera['image_size'], camera_version=camera['id'],
        origin_camera_m=origin.tolist(), rays_camera=ray_map.tolist(), valid_zones=zone_mask.tolist(),
        train_rms_mm=float(np.sqrt(np.mean(residual(fit.x)**2))*1000), check_rms_mm=check_rms,
        units='m', range_convention='radial',
        note='Mô hình tia hiệu dụng theo vùng từ mặt phẳng. Chưa xác nhận footprint/histogram cho DELTAR hoặc ground truth độc lập.')


class CalibrationStore:
    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.RLock()

    def read(self, name, default=None):
        path = self.root / name
        if not path.exists():
            return default
        return json.loads(path.read_text())

    def result(self, identity):
        if not isinstance(identity, str) or len(identity) != 32 or any(c not in '0123456789abcdef' for c in identity):
            raise ValueError('Mã phiên bản không hợp lệ.')
        data = self.read(f'{identity}.json')
        if not data or 'kind' not in data:
            raise ValueError('Không tìm thấy phiên bản.')
        return data

    def status(self, size=None, details=True):
        with self.lock:
            session = self.read('session.json') if details else None
            versions = []
            for path in (sorted(self.root.glob('*.json'), reverse=True) if details else []):
                if len(path.stem) == 32:
                    versions.append(json.loads(path.read_text()))
            versions.sort(key=lambda v: v['created_at'], reverse=True)
            active = self.read('active.json', {})
            camera = self.result(active['camera']) if active.get('camera') else None
            rig = self.result(active['rig']) if active.get('rig') else None
            compatible = bool(camera and size and list(size) == camera['image_size'])
            return dict(session=session, versions=versions, active=active, compatible=compatible,
                        rig_compatible=bool(compatible and rig and rig['camera_version'] == camera['id']),
                        current_image_size=size, calibrated=bool(compatible and rig),
                        distribution_available=False)

    def start(self, config, size):
        if not isinstance(config, dict) or config.get('kind') not in ('camera', 'rig'):
            raise ValueError('Chọn camera hoặc ToF–camera.')
        for key in ('cols', 'rows'):
            if type(config.get(key)) is not int or not 3 <= config[key] <= 15:
                raise ValueError('Số góc trong phải là số nguyên từ 3 đến 15.')
        square = config.get('square_mm')
        if type(square) not in (int, float) or not np.isfinite(square) or not 5 <= square <= 200:
            raise ValueError('Kích thước ô cần từ 5 đến 200 mm, đo trên bản in thật.')
        if config.get('geometry_confirmed') is not True:
            raise ValueError('Cần xác nhận đã đo ô vuông và giữ nguyên crop/ống kính.')
        with self.lock:
            active = self.read('active.json', {})
            camera_id = active.get('camera')
            if config['kind'] == 'rig':
                if not camera_id or self.result(camera_id)['image_size'] != list(size):
                    raise ValueError('Áp dụng hiệu chuẩn camera đúng độ phân giải trước.')
                if config.get('radial_confirmed') is not True:
                    raise ValueError('Cần xác minh distance_mm là range theo tia trước khi tính mô hình ToF.')
            self.root.mkdir(parents=True, exist_ok=True)
            session = dict(id=uuid.uuid4().hex, config=config, image_size=list(size),
                           camera_version=camera_id, samples=[], created_at=time.time())
            write_json(self.root / 'session.json', session)
            return session

    def add_sample(self, image, tof=None, sync=None, full_plane=False):
        with self.lock:
            session = self.read('session.json')
            if not session:
                raise ValueError('Tạo phiên thu mẫu trước.')
            if len(session['samples']) >= 80:
                raise ValueError('Phiên đạt giới hạn 80 mẫu. Tính kết quả hoặc tạo phiên mới.')
            size = [image.shape[1], image.shape[0]]
            if size != session['image_size']:
                raise ValueError('Độ phân giải đã đổi; tạo phiên hiệu chuẩn mới.')
            corners = detect_board(image, session['config'])
            for previous in session['samples']:
                old = np.array(previous['corners'])
                if np.sqrt(np.mean((corners-old)**2)) < 8:
                    raise ValueError('Tư thế gần trùng mẫu cũ; đổi vị trí/góc nghiêng bảng.')
            if session['config']['kind'] == 'rig':
                if not full_plane or not tof or len(tof.get('d', [])) != 64 or not sync:
                    raise ValueError('Cần cặp đồng bộ và xác nhận mặt phẳng phủ toàn bộ FoV ToF.')
                values = np.asarray(tof['d'], dtype=float)
                if not np.isfinite(values).all() or (values < 0).any():
                    raise ValueError('ToF không hợp lệ.')
            identity = uuid.uuid4().hex
            folder = self.root / session['id']
            folder.mkdir(exist_ok=True)
            path = folder / f'{identity}.png'
            if not cv2.imwrite(str(path), image):
                raise ValueError('Không lưu được ảnh mẫu.')
            sample = dict(id=identity, corners=corners.tolist(), image=f'{session["id"]}/{identity}.png',
                          tof=tof, sync=sync, captured_at=time.time())
            session['samples'].append(sample)
            write_json(self.root / 'session.json', session)
            return len(session['samples'])

    def solve(self):
        with self.lock:
            session = self.read('session.json')
            if not session:
                raise ValueError('Chưa có phiên thu mẫu.')
            if session['config']['kind'] == 'camera':
                result = solve_camera(session['samples'], session['config'], session['image_size'])
            else:
                result = solve_rig(session['samples'], session['config'], self.result(session['camera_version']))
            result.update(id=uuid.uuid4().hex, session=session['id'], created_at=time.time(),
                          sample_count=len(session['samples']), board=session['config'])
            write_json(self.root / f'{result["id"]}.json', result)
            return result

    def activate(self, identity, size):
        with self.lock:
            result = self.result(identity)
            if list(size) != result['image_size']:
                raise ValueError('Phiên bản khác độ phân giải hiện tại; không thể áp dụng.')
            active = self.read('active.json', {})
            if result['kind'] == 'camera':
                active = {'camera': identity}  # Rig is tied to the previous intrinsics.
            else:
                if active.get('camera') != result['camera_version']:
                    raise ValueError('Áp dụng đúng phiên bản camera gốc trước.')
                active['rig'] = identity
            write_json(self.root / 'active.json', active)
            return active

    def overlay(self, image, tof):
        with self.lock:
            status = self.status([image.shape[1], image.shape[0]])
            output = image.copy()
            session = status['session']
            if session:
                try:
                    corners = detect_board(image, session['config'])
                    cv2.drawChessboardCorners(output, (session['config']['cols'], session['config']['rows']),
                                              corners.reshape(-1, 1, 2), True)
                except ValueError:
                    pass
            if status['rig_compatible'] and tof:
                camera = self.result(status['active']['camera'])
                rig = self.result(status['active']['rig'])
                ranges = np.asarray(tof['d']) / 1000
                points = np.array(rig['origin_camera_m']) + ranges[:, None]*np.array(rig['rays_camera'])
                valid = np.array(rig['valid_zones']) & (ranges > 0) & (points[:, 2] > 0)
                for zone in np.flatnonzero(valid):
                    projected, _ = cv2.projectPoints(points[zone:zone+1], np.zeros(3), np.zeros(3),
                        np.array(camera['camera_matrix']), np.array(camera['distortion']))
                    x, y = np.rint(projected.ravel()).astype(int)
                    if 0 <= x < image.shape[1] and 0 <= y < image.shape[0]:
                        cv2.circle(output, (x, y), 5, (79, 220, 0), 2)
                        cv2.putText(output, str(zone), (x+5, y-5), cv2.FONT_HERSHEY_SIMPLEX, .4, (79, 220, 0), 1)
            return output
