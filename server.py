"""PC-side viewer. Reuses the existing ToF bridge without owning the UART."""
import base64
import io
import json
import os
from pathlib import Path
import threading
import time
import urllib.request
import urllib.error
import zipfile

# Limit RTSP demux buffering; the reader below always publishes the latest frame.
# Explicit environment overrides remain available for troubleshooting.
os.environ.setdefault('OPENCV_FFMPEG_CAPTURE_OPTIONS',
    'rtsp_transport;tcp|fflags;nobuffer|flags;low_delay|probesize;32768|analyzeduration;0|max_delay;0|reorder_queue_size;0')

import av
import cv2
import numpy as np
from flask import Flask, Response, jsonify, send_from_directory, request, redirect

from calibration import CalibrationStore, detect_board
from synchronizer import Synchronizer, frame_metadata
from system_monitor import MONITOR, BRIDGE

ROOT = Path(__file__).resolve().parent
TOF_URL = os.environ.get('TOF_URL', 'http://127.0.0.1:8515/api/status')
RTSP_URL = os.environ.get('RTSP_URL', 'rtsp://127.0.0.1:8555/camera')
CAMERA_CONFIG_URL = os.environ.get('CAMERA_CONFIG_URL', 'http://127.0.0.1:8515/api/camera/encoding')
PORT = int(os.environ.get('DEPTH_PORT', '8525'))
SYNC_MAX_SKEW_MS = float(os.environ.get("SYNC_MAX_SKEW_MS", "35"))
synchronizer = Synchronizer(SYNC_MAX_SKEW_MS,
    int(os.environ.get("SYNC_CAMERA_OFFSET_US", "0")), int(os.environ.get("SYNC_TOF_OFFSET_US", "0")))
STALE_S = 1.0
app = Flask(__name__, static_folder='static')
CALIBRATION = CalibrationStore(ROOT / 'calibration_data')
lock = threading.Lock()
state = {'tof': None, 'tof_at': 0., 'rgb': None, 'rgb_at': 0., 'fps': 0.,
         'error': '', 'error_detail': '', 'tof_error': '', 'seq': 0, 'tof_hz': 0.}


def valid_distances(values):
    a = np.asarray(values, dtype=np.float32)
    if a.shape != (64,) or not np.isfinite(a).all() or (a < 0).any():
        raise ValueError('ToF phải có 64 khoảng cách hữu hạn, không âm (mm).')
    return a.reshape(8, 8)


def tof_worker():
    last_n = None
    while True:
        try:
            with urllib.request.urlopen(TOF_URL, timeout=2) as response:
                data = json.load(response)
            frame = data.get('frame')
            if frame and data.get('frame_age_s') is not None and data['frame_age_s'] < STALE_S:
                valid_distances(frame['d'])
                identity = (frame['n'], frame['t_us'])
                if identity != last_n:
                    with lock:
                        state.update(tof=frame, tof_at=time.monotonic() - data['frame_age_s'],
                                     tof_hz=data.get('delivery_hz', 0), tof_error='')
                    last_n = identity
            else:
                with lock:
                    state['tof_error'] = 'ToF chưa có dữ liệu mới'
        except (OSError, ValueError, KeyError, TypeError) as exc:
            with lock:
                state['tof_error'] = str(exc)
        time.sleep(1 / 30)


def camera_worker():
    while True:
        synchronizer.reset()
        count, started = 0, time.monotonic()
        try:
            with av.open(RTSP_URL, options={'rtsp_transport': 'tcp', 'fflags': 'nobuffer',
                         'flags': 'low_delay', 'probesize': '32768', 'analyzeduration': '0',
                         'max_delay': '0', 'reorder_queue_size': '0'}, timeout=(3, 3)) as source:
                for frame in source.decode(video=0):
                    image = frame.to_ndarray(format='bgr24')
                    now = time.monotonic()
                    synchronizer.add(image, frame_metadata(frame), now)
                    count += 1
                    with lock:
                        state.update(rgb=image, rgb_at=now, error='', error_detail='', seq=state['seq'] + 1)
                        if now - started >= 1:
                            state['fps'] = count / (now - started)
                            count, started = 0, now
        except (av.FFmpegError, OSError, ValueError) as exc:
            with lock:
                state['error'] = ('Relay chưa nhận được nguồn camera; đang tự kết nối lại.'
                                  if isinstance(exc, av.HTTPNotFoundError) else
                                  'Luồng camera tạm gián đoạn; đang tự kết nối lại.')
                state['error_detail'] = str(exc)[:200]
        time.sleep(2)


def snapshot():
    with lock:
        result = dict(state)
    now = time.monotonic()
    result['rgb_age_s'] = now - result['rgb_at']
    result['tof_age_s'] = now - result['tof_at']
    pair, sync_status = synchronizer.snapshot()
    result['synchronization'] = sync_status
    result['pair_skew_ms'] = pair['sync']['skew_ms'] if pair else None
    result['pair_ready'] = bool(pair and now - pair['received_at'] < STALE_S)
    return result


def preview_depth(distances):
    """Normalized interpolation; zeros remain unsupported. Not DELTAR."""
    grid = valid_distances(distances)
    mask = (grid > 0).astype(np.float32)
    numerator = cv2.resize(grid, (640, 480), interpolation=cv2.INTER_LINEAR)
    denominator = cv2.resize(mask, (640, 480), interpolation=cv2.INTER_LINEAR)
    depth = np.divide(numerator, denominator, out=np.zeros_like(numerator), where=denominator > .5)
    color = cv2.applyColorMap((np.clip(depth / 4000, 0, 1) * 255).astype('uint8'), cv2.COLORMAP_TURBO)
    color[denominator <= .5] = (32, 35, 34)
    return depth, color


@app.get('/')
def index():
    return send_from_directory(ROOT / 'static', 'index.html')


@app.get('/system')
def system_page():
    return send_from_directory(ROOT / 'static', 'system.html')


@app.get('/api/system')
def system_state():
    return jsonify(MONITOR.snapshot())


@app.route('/api/system/wifi', methods=['GET', 'POST'])
def system_wifi():
    body = None
    if request.method == 'POST':
        if request.headers.get('Origin') not in (None, f'http://localhost:{PORT}', f'http://127.0.0.1:{PORT}'):
            return jsonify(error='Nguồn yêu cầu không hợp lệ.'), 403
        if not request.is_json or not request.content_length or request.content_length > 2048:
            return jsonify(error='Cần JSON hợp lệ, tối đa 2048 byte.'), 400
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error='Yêu cầu không hợp lệ.'), 400
        body = json.dumps(payload).encode()
    upstream = urllib.request.Request(BRIDGE+'/api/wifi', data=body,
               headers={'Content-Type':'application/json'}, method=request.method)
    try:
        with urllib.request.urlopen(upstream,timeout=4) as r:
            return jsonify(json.load(r)), r.status
    except urllib.error.HTTPError as error:
        try: message=json.load(error).get('error','Cầu Wi-Fi từ chối yêu cầu')
        except (ValueError,OSError): message='Cầu Wi-Fi từ chối yêu cầu'
        return jsonify(error=message),error.code
    except (OSError,ValueError):
        return jsonify(error='Không kết nối được cầu Wi-Fi qua USB/UART.'),503


@app.get('/camera')
def camera_settings_page():
    return send_from_directory(ROOT / 'static', 'camera.html')


@app.route('/api/camera/config', methods=['GET', 'POST'])
def camera_config():
    data = None
    if request.method == 'POST':
        if request.headers.get('Origin') not in (None, f'http://localhost:{PORT}', f'http://127.0.0.1:{PORT}'):
            return jsonify(error='Nguồn yêu cầu không hợp lệ.'), 403
        if not request.is_json or not request.content_length or request.content_length > 2048:
            return jsonify(error='Cần gửi cấu hình JSON hợp lệ, tối đa 2048 byte.'), 400
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error='Dữ liệu cấu hình không hợp lệ.'), 400
        data = json.dumps(payload).encode()
    upstream = urllib.request.Request(CAMERA_CONFIG_URL, data=data,
                                      headers={'Content-Type': 'application/json'}, method=request.method)
    try:
        with urllib.request.urlopen(upstream, timeout=4) as response:
            return jsonify(json.load(response)), response.status
    except urllib.error.HTTPError as error:
        try:
            message = json.load(error).get('error', 'Cầu dữ liệu từ chối cấu hình.')
        except (ValueError, OSError):
            message = 'Cầu dữ liệu từ chối cấu hình.'
        return jsonify(error=message), error.code
    except (OSError, ValueError):
        return jsonify(error='Không kết nối được cầu cấu hình camera. ToF và RTSP dùng cầu dữ liệu cổng 8515.'), 503


@app.get('/api/camera/snapshot.png')
def camera_snapshot():
    s = snapshot()
    if s['rgb'] is None or s['rgb_age_s'] >= STALE_S:
        return jsonify(error='Camera chưa có ảnh mới.'), 503
    ok, image = cv2.imencode('.png', s['rgb'])
    if not ok:
        return jsonify(error='Không xuất được ảnh PNG.'), 500
    return Response(image.tobytes(), mimetype='image/png', headers={
        'Content-Disposition': 'attachment; filename=v851s-camera.png', 'Cache-Control': 'no-store'})


@app.get('/calibration')
def calibration_page():
    return redirect('/#calibration', code=302)


def calibration_size():
    s = snapshot()
    if s['rgb'] is None or s['rgb_age_s'] >= STALE_S:
        raise ValueError('Camera chưa có ảnh mới. Kiểm tra kết nối trước.')
    return [s['rgb'].shape[1], s['rgb'].shape[0]]


@app.get('/api/calibration/status')
def calibration_status():
    s = snapshot()
    size = [s['rgb'].shape[1], s['rgb'].shape[0]] if s['rgb'] is not None and s['rgb_age_s'] < STALE_S else None
    return jsonify(CALIBRATION.status(size))


@app.get('/api/calibration/export/<identity>')
def calibration_export(identity):
    try:
        return jsonify(CALIBRATION.result(identity)), 200, {
            'Content-Disposition': f'attachment; filename=calibration-{identity}.json'}
    except ValueError as exc:
        return jsonify(error=str(exc)), 400


@app.get('/api/calibration/preview.jpg')
def calibration_preview():
    pair, _ = synchronizer.snapshot()
    s = snapshot()
    if pair and time.monotonic()-pair['received_at'] < STALE_S:
        image, tof = pair['rgb'], pair['tof']
    elif s['rgb'] is not None and s['rgb_age_s'] < STALE_S:
        image, tof = s['rgb'], None
    else:
        return jsonify(error='Camera chưa có ảnh mới'), 503
    output = CALIBRATION.overlay(image, tof)
    ok, encoded = cv2.imencode('.jpg', output)
    if not ok:
        return jsonify(error='Không mã hóa được ảnh'), 500
    return Response(encoded.tobytes(), mimetype='image/jpeg', headers={'Cache-Control': 'no-store'})


@app.post('/api/calibration/<action>')
def calibration_action(action):
    if request.headers.get('Origin') not in (None, f'http://localhost:{PORT}', f'http://127.0.0.1:{PORT}'):
        return jsonify(error='Nguồn yêu cầu không hợp lệ.'), 403
    if not request.is_json or not request.content_length or request.content_length > 4096:
        return jsonify(error='Cần JSON hợp lệ, tối đa 4096 byte.'), 400
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error='Nội dung phải là đối tượng JSON.'), 400
    try:
        if action == 'start':
            return jsonify(session=CALIBRATION.start(payload, calibration_size()))
        if action == 'capture':
            session = CALIBRATION.read('session.json')
            if not session:
                raise ValueError('Tạo phiên trước khi thu mẫu.')
            if session['config']['kind'] == 'rig':
                pair, _ = synchronizer.snapshot()
                if not pair or time.monotonic()-pair['received_at'] >= STALE_S:
                    raise ValueError('Chưa có cặp RGB–ToF đồng bộ mới.')
                count = CALIBRATION.add_sample(pair['rgb'], pair['tof'], pair['sync'], payload.get('full_plane') is True)
            else:
                calibration_size()
                s = snapshot()
                count = CALIBRATION.add_sample(s['rgb'])
            return jsonify(sample_count=count)
        if action == 'solve':
            return jsonify(result=CALIBRATION.solve())
        if action == 'activate':
            return jsonify(active=CALIBRATION.activate(payload.get('id'), calibration_size()))
        return jsonify(error='Thao tác không tồn tại.'), 404
    except (ValueError, KeyError, TypeError, cv2.error) as exc:
        return jsonify(error=str(exc)), 400
    except OSError:
        return jsonify(error='Không đọc/ghi được dữ liệu hiệu chuẩn trên PC.'), 500


@app.get('/api/state')
def api_state():
    s = snapshot()
    image = s.pop('rgb')
    calibration = CALIBRATION.status([image.shape[1], image.shape[0]] if image is not None and s['rgb_age_s'] < STALE_S else None, details=False)
    s['calibration'] = {k: calibration[k] for k in ('active', 'compatible', 'rig_compatible', 'distribution_available')}
    weights_available = Path(os.environ.get('DELTAR_WEIGHTS', ROOT / 'deltar/nyu.pt')).is_file()
    s['deltar'] = {'ready': False, 'weights_available': weights_available,
                   'message': ('Đã có trọng số nyu.pt. Cần phân bố ToF và hiệu chuẩn.'
                               if weights_available else 'Cần trọng số nyu.pt, phân bố ToF và hiệu chuẩn. Xem README.')}
    return jsonify(s)


@app.get('/api/sync/status')
def sync_status():
    pair, status = synchronizer.snapshot()
    return jsonify(status=status, pair=pair['sync'] if pair else None,
                   age_s=time.monotonic()-pair['received_at'] if pair else None)


@app.get('/api/sync/pair')
def sync_pair():
    pair, status = synchronizer.snapshot()
    if not pair or time.monotonic()-pair['received_at'] >= STALE_S:
        return jsonify(error='Chờ cặp RGB–ToF theo timestamp trên mạch.', synchronization=status), 503
    s = snapshot(); s.pop('rgb')
    age = time.monotonic()-pair['received_at']
    ok, encoded = cv2.imencode('.jpg', pair['rgb'], [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        return jsonify(error='Không mã hóa được cặp ảnh'), 500
    s.update(tof=pair['tof'], sync=pair['sync'], pair_ready=True,
             rgb_age_s=age, tof_age_s=age, rgb_at=pair['received_at'], tof_at=pair['received_at'],
             pair_skew_ms=pair['sync']['skew_ms'],
             seq=pair['sync']['camera_frame'], rgb_jpeg=base64.b64encode(encoded).decode())
    if request.args.get('depth') == '1':
        _, depth_image = preview_depth(pair['tof']['d'])
        ok, depth_encoded = cv2.imencode('.jpg', depth_image, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if ok:
            s['depth_jpeg'] = base64.b64encode(depth_encoded).decode()
    return jsonify(s), 200, {'Cache-Control': 'no-store'}


@app.get('/stream/<kind>')
def stream(kind):
    if kind not in ('rgb', 'depth'):
        return jsonify(error='Unknown stream'), 404

    def frames():
        previous = None
        while True:
            s = snapshot()
            identity = s['seq'] if kind == 'rgb' else (s['tof'] or {}).get('t_us')
            image = None
            if identity != previous:
                if kind == 'rgb' and s['rgb_age_s'] < STALE_S:
                    image = s['rgb']
                elif kind == 'depth' and s['tof'] and s['tof_age_s'] < STALE_S:
                    _, image = preview_depth(s['tof']['d'])
            if image is not None:
                ok, encoded = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 85])
                if ok:
                    yield b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + encoded.tobytes() + b'\r\n'
                    previous = identity
            time.sleep(1 / 15)
    return Response(frames(), mimetype='multipart/x-mixed-replace; boundary=frame', headers={'Cache-Control': 'no-store'})


@app.post('/api/capture')
def capture():
    pair, sync_status = synchronizer.snapshot()
    if not pair or time.monotonic() - pair['received_at'] >= STALE_S:
        return jsonify(error='Chưa có cặp mới trong ngưỡng đồng bộ timestamp trên mạch.', synchronization=sync_status), 409
    metadata = dict(tof=pair['tof'], synchronization=pair['sync'], timestamp_unix=time.time(),
                    pair_receive_age_s=time.monotonic()-pair['received_at'],
                    units='mm', calibrated=False, distribution_available=False,
                    valid_mask=[v > 0 for v in pair['tof']['d']])
    calibration = CALIBRATION.status([pair['rgb'].shape[1], pair['rgb'].shape[0]])
    metadata['calibration_versions'] = calibration['active']
    metadata['geometry_compatible'] = calibration['rig_compatible']
    metadata['calibration_note'] = 'Effective zone rays only; DELTAR footprints and distributions still required.'
    ok, rgb = cv2.imencode('.png', pair['rgb'])
    if not ok:
        return jsonify(error='Không mã hóa được ảnh'), 500
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('rgb.png', rgb.tobytes())
        archive.writestr('tof.json', json.dumps(metadata, ensure_ascii=False, indent=2))
        for kind, identity in calibration['active'].items():
            archive.writestr(f'calibration-{kind}.json', json.dumps(CALIBRATION.result(identity), ensure_ascii=False, indent=2))
    return Response(buffer.getvalue(), mimetype='application/zip',
                    headers={'Content-Disposition': 'attachment; filename=lumi-depth-pair.zip'})


if __name__ == '__main__':
    MONITOR.start()
    threading.Thread(target=tof_worker, daemon=True).start()
    threading.Thread(target=camera_worker, daemon=True).start()
    app.run(host='127.0.0.1', port=PORT, threaded=True, use_reloader=False)
