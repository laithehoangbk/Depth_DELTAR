"""Validated encoder settings, serialized through the existing UART reader."""
import hashlib
import json
import queue
import shlex
import threading
import time

DEFAULTS = dict(width=640, height=480, fps=15, bitrate_kbps=800, gop=8,
                profile='baseline', rc_mode='cbr', qp_min=20, qp_max=45,
                qp_init=28, vbr_quality=15)
LIMITS = dict(fps=(5, 30), bitrate_kbps=(200, 4000), gop=(1, 150),
              qp_min=(10, 45), qp_max=(10, 45), qp_init=(10, 45), vbr_quality=(1, 20))
RESOLUTIONS = [(320, 240), (640, 480), (1280, 720)]
ENV_KEYS = {key: 'CAMERA_' + key.upper() for key in DEFAULTS}
ENV_KEYS['rc_mode'] = 'CAMERA_RC_MODE'
CONFIG = '/etc/camera-rtsp.conf'


def validate_settings(settings):
    if not isinstance(settings, dict) or set(settings) != set(DEFAULTS):
        raise ValueError('Cần gửi đầy đủ các trường cấu hình camera được hỗ trợ.')
    result = dict(settings)
    for key, (low, high) in LIMITS.items():
        if type(result[key]) is not int or not low <= result[key] <= high:
            raise ValueError(f'{key} phải là số nguyên từ {low} đến {high}.')
    if type(result['width']) is not int or type(result['height']) is not int or (result['width'], result['height']) not in RESOLUTIONS:
        raise ValueError('Độ phân giải chưa được hỗ trợ.')
    if result['profile'] not in ('baseline', 'main', 'high') or result['rc_mode'] not in ('cbr', 'vbr', 'fixqp'):
        raise ValueError('Profile hoặc chế độ bitrate không hợp lệ.')
    if not result['qp_min'] <= result['qp_init'] <= result['qp_max']:
        raise ValueError('QP phải thỏa mãn: thấp nhất ≤ khởi tạo/cố định ≤ cao nhất.')
    return result


def active_settings(camera):
    encoder = camera.get('encoder') or {}
    config = encoder.get('encoding')
    fresh = camera.get('heartbeat_age_s') is not None and camera['heartbeat_age_s'] < 15
    if not isinstance(config, dict):
        return None
    settings = {key: config.get(key) for key in DEFAULTS}
    settings.update(width=encoder.get('width'), height=encoder.get('height'), fps=encoder.get('target_fps'))
    # Estimate process start on the PC clock from beacon arrival/age. A stale
    # rollback flag from the previous process must not fail a new request.
    process_started_at = None
    if fresh and isinstance(encoder.get('uptime_s'), (int, float)):
        process_started_at = time.monotonic() - camera['heartbeat_age_s'] - encoder['uptime_s']
    return dict(settings=settings, revision=config.get('revision'), fresh=fresh,
                process_started_at=process_started_at,
                frames=encoder.get('frames', 0), rollback=config.get('rollback', False),
                mode=(encoder.get('detection') or {}).get('mode'),
                fps=encoder.get('fps'), kbps=encoder.get('kbps'), cpu_percent=encoder.get('cpu_percent'))


class EncodingControl:
    def __init__(self):
        self.lock = threading.Lock()
        self.jobs = queue.Queue(maxsize=1)
        self.state = dict(state='idle', message='', revision=None, requested=None)
        self.sent_at = 0.

    def snapshot(self, camera):
        active = active_settings(camera)
        with self.lock:
            if self.state['state'] == 'waiting' and active and active['fresh']:
                new_process = active['process_started_at'] is None or active['process_started_at'] > self.sent_at
                if active['rollback'] and new_process:
                    self.state.update(state='error', message='Camera không phát được cấu hình mới; mạch đã khôi phục cấu hình trước.')
                elif not active['rollback'] and active['revision'] == self.state['revision'] and active['frames'] > 0:
                    if active['settings'] == self.state['requested']:
                        self.state.update(state='applied', message='Mạch đã phát video với cấu hình mới.')
                    else:
                        self.state.update(state='error', message='Thông số mạch đang chạy khác yêu cầu. Hãy đọc lại cấu hình và chế độ AI.')
                elif time.monotonic() - self.sent_at > 45:
                    self.state.update(state='error', message='Chưa xác nhận được cấu hình mới trên mạch. Hãy kiểm tra kết nối.')
            elif self.state['state'] == 'waiting' and time.monotonic() - self.sent_at > 45:
                self.state.update(state='error', message='Chưa xác nhận được cấu hình mới trên mạch. Hãy kiểm tra kết nối.')
            elif active and active['fresh'] and active['rollback'] and self.state['state'] in ('idle', 'applied'):
                self.state.update(state='error', message='Mạch đã khôi phục cấu hình camera trước sau một lần áp dụng không thành công.')
            control = dict(self.state)
        return dict(active=active, control=control, defaults=DEFAULTS,
                    capabilities=dict(codec='h264', resolutions=RESOLUTIONS, limits=LIMITS,
                                      profiles=['baseline', 'main', 'high'], rc_modes=['cbr', 'vbr', 'fixqp']))

    def submit(self, payload, camera):
        if not isinstance(payload, dict) or set(payload) != {'settings'}:
            raise ValueError('Dữ liệu cấu hình không hợp lệ.')
        settings = validate_settings(payload['settings'])
        active = active_settings(camera)
        if not active or not active['fresh'] or not active['frames']:
            raise ValueError('Chưa nhận được trạng thái encoder mới từ mạch.')
        if active['mode'] != 'stream' and (settings['width'], settings['height']) != (active['settings']['width'], active['settings']['height']):
            raise ValueError('Chỉ đổi độ phân giải khi camera đang ở chế độ không chạy AI.')
        with self.lock:
            if self.state['state'] in ('queued', 'applying', 'waiting'):
                raise ValueError('Đang áp dụng cấu hình trước, vui lòng chờ.')
            if settings == active['settings'] and not active['rollback']:
                self.state.update(state='applied', message='Mạch đã dùng cấu hình này.', requested=settings, revision=active['revision'])
                return
            revision = hashlib.sha256((json.dumps(settings, sort_keys=True) + str(time.time_ns())).encode()).hexdigest()[:16]
            self.jobs.put_nowait((revision, settings))
            self.state.update(state='queued', message='Đang gửi cấu hình xuống V851S…', revision=revision, requested=settings)

    def service(self, exchange):
        try:
            revision, settings = self.jobs.get_nowait()
        except queue.Empty:
            return False
        with self.lock:
            self.state.update(state='applying')
        try:
            exchange(f'test ! -e {CONFIG}.pending')
            exchange(f'if test -f {CONFIG}; then cp {CONFIG} {CONFIG}.previous; else : > {CONFIG}.previous; fi')
            lines = [f'{ENV_KEYS[key]}={value}' for key, value in settings.items()]
            lines.append('CAMERA_CONFIG_ID=' + revision)
            exchange("printf '%s\\n' " + ' '.join(shlex.quote(line) for line in lines) + f' > {CONFIG}.new')
            exchange('rm -f /run/camera-rtsp.encoding-error && touch /run/camera-rtsp.apply-live && '
                     f"printf '%s\\n' {revision} > {CONFIG}.pending && "
                     f'(mv {CONFIG}.new {CONFIG} || {{ rm -f {CONFIG}.pending /run/camera-rtsp.apply-live; false; }}) && sync')
            with self.lock:
                self.sent_at = time.monotonic()
                self.state.update(state='waiting', message='Đã lưu; camera đang khởi động lại. ToF tiếp tục hoạt động.')
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            with self.lock:
                self.state.update(state='error', message=f'Không áp dụng được cấu hình: {error}')
        return True


ENCODING = EncodingControl()
