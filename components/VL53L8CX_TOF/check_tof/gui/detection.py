"""Serialize detector selection through the existing UART owner."""
import queue
import hashlib
import logging
import threading
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIR = ROOT / 'check_tof/v851s/pinet-deploy'
HTTP_BASE = 'http://10.10.60.13:8521'


class DetectionControl:
    def __init__(self):
        self.jobs = queue.Queue(maxsize=1)
        self.lock = threading.Lock()
        self.state = {'state': 'idle', 'requested_mode': None, 'message': ''}

    def snapshot(self):
        with self.lock:
            return dict(self.state)

    def update(self, **values):
        with self.lock:
            self.state.update(values)

    def submit(self, payload):
        mode = payload.get('mode')
        if mode not in ('stream', 'person', 'lane', 'sign', 'trilitenet', 'pinet'):
            raise ValueError('Chế độ không được hỗ trợ')
        with self.lock:
            if self.state['state'] == 'sending':
                raise ValueError('Đang gửi yêu cầu, vui lòng chờ')
            try:
                self.jobs.put_nowait(mode)
            except queue.Full:
                raise ValueError('Đang gửi yêu cầu, vui lòng chờ') from None
            self.state.update(state='sending', requested_mode=mode, message='Đang gửi lựa chọn xuống V851S…')

    def service(self, exchange):
        try:
            mode = self.jobs.get_nowait()
        except queue.Empty:
            return False
        try:
            if mode == 'pinet':
                assets = {
                    'pinet_3h.nb': ('/mnt/UDISK/npu/pinet_3h.nb',),
                    'camera_rtsp': ('/usr/bin/camera_rtsp',),
                    'supervise': ('/usr/lib/camera-rtsp/supervise',),
                }
                pending = []
                for name, (target,) in assets.items():
                    source = DEPLOY_DIR / name
                    digest = hashlib.md5(source.read_bytes()).hexdigest()
                    installed = exchange(f"md5sum {target} 2>/dev/null | cut -d' ' -f1").strip()
                    if installed == digest:
                        continue
                    remote = target + '.pinet.new'
                    exchange(f"mkdir -p /mnt/UDISK/npu && wget -q -O {remote} {HTTP_BASE}/{name} && "
                             f"test \"$(md5sum {remote} | cut -d' ' -f1)\" = {digest}")
                    pending.append((name, target, remote))
                if pending:
                    exchange('test -e /usr/bin/camera_rtsp.pre-pinet || cp /usr/bin/camera_rtsp /usr/bin/camera_rtsp.pre-pinet; '
                             'test -e /usr/lib/camera-rtsp/supervise.pre-pinet || cp /usr/lib/camera-rtsp/supervise /usr/lib/camera-rtsp/supervise.pre-pinet; '
                             '/etc/init.d/S99camerartsp stop')
                    for _, target, remote in pending:
                        mode_bits = ' && chmod 755 ' + target if target.endswith(('camera_rtsp', 'supervise')) else ''
                        exchange(f'mv {remote} {target}{mode_bits}')
                    exchange("printf 'person\\n' > /etc/camera-rtsp.detector && "
                             'rm -f /run/camera-rtsp.pinet-error /run/camera-rtsp.trilitenet-error && sync && '
                             '/etc/init.d/S99camerartsp start')
            model = {'lane': 'clrnet.nb', 'person': 'yolov8s.nb', 'sign': 'yolo8n_sign.nb',
                     'trilitenet': 'trilitenet_base.nb', 'pinet': 'pinet_3h.nb'}.get(mode)
            # All shell arguments come from the fixed enum above.
            prerequisites = (f'test -s /mnt/UDISK/npu/{model} && touch /etc/camera-rtsp.npu-enabled && '
                             if model else '')
            exchange(prerequisites +
                     'rm -f /run/camera-rtsp.lane-error /run/camera-rtsp.sign-error /run/camera-rtsp.trilitenet-error /run/camera-rtsp.pinet-error && '
                     f"printf '%s\\n' {mode} > /etc/camera-rtsp.detector.new && "
                     'mv /etc/camera-rtsp.detector.new /etc/camera-rtsp.detector && sync')
            self.update(state='sent', message='Đã gửi; chờ trạng thái chế độ camera từ V851S')
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            logging.exception('Detector mode switch failed for %s', mode)
            self.update(state='error', message=f'Không chuyển được model: {error}')
        return True


DETECTION = DetectionControl()
