"""Bounded RGB/ToF pairing on the board clock, never on PC arrival time."""
from collections import deque
import math
import statistics
import threading
import time

UUID = b'LUMI_TOF_SYNC_V1'


def frame_metadata(frame):
    import json
    for side in frame.side_data:
        if side.type.name != 'SEI_UNREGISTERED':
            continue
        raw = bytes(side)
        if raw.startswith(UUID):
            try:
                data = json.loads(raw[16:])
                if isinstance(data, dict) and data.get('v') == 1:
                    return data
            except (ValueError, UnicodeError):
                pass
    return None


def integer(value):
    return type(value) is int and 0 <= value < 2**63


class Synchronizer:
    def __init__(self, max_skew_ms=35, camera_offset_us=0, tof_offset_us=0):
        if not math.isfinite(max_skew_ms) or not 1 <= max_skew_ms <= 100:
            raise ValueError('SYNC_MAX_SKEW_MS must be between 1 and 100')
        if any(type(v) is not int or abs(v) > 200000 for v in (camera_offset_us, tof_offset_us)):
            raise ValueError('Timestamp offsets must be integers within ±200000 us')
        self.lock = threading.Lock()
        self.max_skew_us = max_skew_ms * 1000
        self.camera_offset_us = camera_offset_us
        self.tof_offset_us = tof_offset_us
        self.pending = deque(maxlen=16)
        self.samples = {}
        self.epoch = None
        self.latest = None
        self.skews = deque(maxlen=300)
        self.counts = dict(accepted=0, rejected=0, missing_metadata=0, invalid_metadata=0, invalid_clock=0, resets=0)
        self.last_reason = 'Chờ metadata timestamp từ mạch'
        self.last_frame = -1

    def reset(self, reason='Đang kết nối lại RTSP'):
        with self.lock:
            self.pending.clear(); self.samples.clear(); self.latest = None
            self.epoch = None; self.last_frame = -1
            self.last_reason = reason

    def add(self, image, metadata, received_at=None):
        at = time.monotonic() if received_at is None else received_at
        with self.lock:
            if not metadata:
                self.counts['missing_metadata'] += 1
                self.last_reason = 'Frame không có metadata đồng bộ'
                return
            if not self._valid_camera(metadata):
                self.counts['invalid_metadata'] += 1
                self.last_reason = 'Metadata camera không hợp lệ'
                return
            if metadata.get('clock_ok') is not True or (metadata['v4l2_flags'] & 0xe000) != 0x2000:
                self.counts['invalid_clock'] += 1
                self.last_reason = 'Chưa xác minh timestamp camera thuộc CLOCK_MONOTONIC'
                return
            epoch = (metadata['boot_id'], metadata['camera_epoch_us'])
            if epoch != self.epoch:
                self.pending.clear(); self.samples.clear(); self.latest = None
                self.epoch = epoch; self.last_frame = -1; self.counts['resets'] += 1
            if metadata['frame'] <= self.last_frame:
                self.counts['invalid_metadata'] += 1
                return
            self.last_frame = metadata['frame']
            tof = metadata.get('tof')
            if isinstance(tof, dict) and tof.get('boot_id') == metadata['boot_id'] and integer(tof.get('epoch_us')):
                raw_samples = tof.get('samples')
                for sample in (raw_samples[:3] if isinstance(raw_samples, list) else []):
                    if self._valid_tof(sample) and abs(sample['ready_us']-metadata['camera_us']) < 500000:
                        self.samples[(tof['epoch_us'], sample['n'])] = {**sample, 'epoch_us': tof['epoch_us']}
            cutoff = metadata['camera_us'] - 1000000
            self.samples = {k: s for k, s in self.samples.items() if s['ready_us'] >= cutoff}
            if len(self.pending) == self.pending.maxlen:
                self.pending.popleft(); self.counts['rejected'] += 1
            self.pending.append((image, metadata, at))
            self._finish(at)

    @staticmethod
    def _valid_camera(m):
        return (isinstance(m, dict) and m.get('v') == 1 and isinstance(m.get('boot_id'), str)
                and len(m['boot_id']) == 36 and all(integer(m.get(k)) for k in
                ('camera_us', 'camera_epoch_us', 'frame', 'dequeue_us', 'v4l2_flags'))
                and 0 < m['camera_epoch_us'] <= m['camera_us'] <= m['dequeue_us']
                and m['dequeue_us']-m['camera_us'] < 1000000)

    @staticmethod
    def _valid_tof(s):
        if not isinstance(s, dict) or not all(integer(s.get(k)) for k in ('n', 'ready_us', 'poll_start_us', 'read_done_us', 'stream')):
            return False
        d = s.get('d')
        return (s['poll_start_us'] <= s['ready_us'] <= s['read_done_us'] and
                s['read_done_us']-s['poll_start_us'] < 200000 and
                isinstance(d, list) and len(d) == 64 and all(type(v) is int and 0 <= v <= 32767 for v in d))

    def _finish(self, now):
        while self.pending:
            image, m, at = self.pending[0]
            target = m['camera_us'] + self.camera_offset_us
            future = any(s['ready_us'] + self.tof_offset_us >= target for s in self.samples.values())
            if not future and now-at < .2:
                break
            self.pending.popleft()
            sample = min(self.samples.values(), key=lambda s: abs(s['ready_us']+self.tof_offset_us-target), default=None)
            if sample is None:
                self.counts['rejected'] += 1; self.last_reason = 'Chưa có mẫu ToF cùng lần boot'; continue
            signed_us = sample['ready_us'] + self.tof_offset_us - target
            if abs(signed_us) > self.max_skew_us:
                self.counts['rejected'] += 1; self.last_reason = 'Cặp vượt ngưỡng lệch timestamp'; continue
            sync = dict(basis='board_monotonic_proxy', hardware_synchronized=False,
                        camera_us=m['camera_us'], tof_us=sample['ready_us'],
                        camera_frame=m['frame'], camera_epoch_us=m['camera_epoch_us'],
                        boot_id=m['boot_id'], sensor_epoch_us=sample['epoch_us'],
                        signed_skew_ms=signed_us/1000, skew_ms=abs(signed_us)/1000,
                        threshold_ms=self.max_skew_us/1000,
                        camera_offset_us=self.camera_offset_us, tof_offset_us=self.tof_offset_us,
                        camera_timestamp_source='SOE' if m['v4l2_flags'] & 0x10000 else 'EOF_or_driver_default',
                        tof_timestamp_source='data_ready_poll_completed',
                        tof_poll_ms=(sample['ready_us']-sample['poll_start_us'])/1000,
                        tof_read_ms=(sample['read_done_us']-sample['ready_us'])/1000,
                        exposure_and_integration_offset_calibrated=False)
            self.latest = dict(rgb=image, tof=dict(d=sample['d'], n=sample['n'], stream=sample['stream'], t_us=sample['ready_us']),
                               sync=sync, received_at=at, paired_at=now)
            self.counts['accepted'] += 1; self.skews.append(abs(signed_us)/1000)
            self.last_reason = 'Đã ghép theo timestamp trên mạch; chưa đồng bộ phơi sáng phần cứng'

    def snapshot(self):
        with self.lock:
            self._finish(time.monotonic())
            pair = dict(self.latest) if self.latest else None
            skews = sorted(self.skews)
            status = dict(self.counts, message=self.last_reason, pending=len(self.pending),
                          threshold_ms=self.max_skew_us/1000, basis='board_monotonic_proxy',
                          mean_skew_ms=statistics.mean(skews) if skews else None,
                          p95_skew_ms=skews[min(len(skews)-1, math.ceil(.95*len(skews))-1)] if skews else None)
            return pair, status
