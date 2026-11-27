import io
import json
import time
import unittest
import zipfile
from unittest.mock import patch
import numpy as np
from synchronizer import Synchronizer
import server

BOOT = '11111111-1111-1111-1111-111111111111'


def sample(t, n=1):
    return dict(n=n, stream=n, poll_start_us=t-300, ready_us=t, read_done_us=t+13000, d=[1234]*64)


def meta(t=1000000, frame=1, samples=None, boot=BOOT, epoch=100):
    return dict(v=1, boot_id=boot, camera_epoch_us=epoch, frame=frame, camera_us=t,
                dequeue_us=t+10000, clock_ok=True, v4l2_flags=8193,
                tof=dict(boot_id=boot, epoch_us=10, samples=samples or []))


class SyncTests(unittest.TestCase):
    def test_await_future_sample_then_choose_nearest_not_latest_arrival(self):
        s=Synchronizer(); image=object()
        s.add(image, meta(samples=[sample(960000)]))
        self.assertIsNone(s.snapshot()[0])
        s.add(object(), meta(1066667,2,[sample(960000),sample(1020000,2)]))
        pair,status=s.snapshot()
        self.assertIs(pair['rgb'],image)
        self.assertEqual(pair['tof']['n'],2)
        self.assertEqual(pair['sync']['signed_skew_ms'],20)
        self.assertFalse(pair['sync']['hardware_synchronized'])

    def test_reject_over_threshold_and_missing_tof(self):
        s=Synchronizer()
        s.add(object(),meta(samples=[sample(1060000)]))
        self.assertIsNone(s.snapshot()[0]);self.assertEqual(s.counts['rejected'],1)
        s.add(object(),meta(1200000,2),received_at=time.monotonic()-1)
        self.assertIsNone(s.snapshot()[0])

    def test_network_delay_does_not_change_pair_skew(self):
        for delay in (0,.5):
            s=Synchronizer()
            s.add(object(),meta(samples=[sample(1007000)]),time.monotonic()-delay)
            self.assertEqual(s.snapshot()[0]['sync']['skew_ms'],7)

    def test_boot_and_camera_restart_clear_old_samples(self):
        s=Synchronizer();s.add(object(),meta(samples=[sample(1007000)]))
        self.assertIsNotNone(s.snapshot()[0])
        s.add(object(),meta(2000000,1,epoch=1500000))
        self.assertIsNone(s.snapshot()[0])
        s.add(object(),meta(3000000,1,boot='22222222-2222-2222-2222-222222222222',epoch=2500000))
        self.assertFalse(s.samples)

    def test_invalid_clock_and_bad_data_are_not_paired(self):
        s=Synchronizer()
        m=meta(samples=[sample(1007000)]);m['clock_ok']=False;s.add(None,m)
        self.assertEqual(s.counts['invalid_clock'],1)
        m=meta();m['tof']['samples']='invalid';s.add(None,m)
        self.assertIsNone(s.snapshot()[0])
        m=meta(frame=2,samples=[sample(1007000)]);m['tof']['samples'][0]['d']=[float('nan')]*64
        s.add(None,m);self.assertFalse(s.samples)
        s.add(None,None);self.assertEqual(s.counts['missing_metadata'],1)

    def test_bound_buffers_and_drop_out_of_order(self):
        s=Synchronizer()
        for i in range(100):s.add(None,meta(1000000+i*1000,i+1))
        self.assertLessEqual(len(s.pending),16)
        s.add(None,meta(1000000,1,[sample(1007000)]))
        self.assertEqual(s.counts['invalid_metadata'],1)

    def test_threshold_boundary_and_stale_pair_rejection(self):
        for delta,accepted in ((35000,True),(35001,False)):
            s=Synchronizer();s.add(np.zeros((2,2,3),np.uint8),meta(samples=[sample(1000000+delta)]))
            self.assertEqual(s.snapshot()[0] is not None,accepted)
        s=Synchronizer();s.add(np.zeros((2,2,3),np.uint8),meta(samples=[sample(1007000)]),time.monotonic()-2)
        with patch.object(server,'synchronizer',s),server.app.test_client() as client:
            self.assertEqual(client.post('/api/capture').status_code,409)
            self.assertEqual(client.get('/api/sync/pair').status_code,503)
        unknown=meta(samples=[sample(1007000)]);unknown['v4l2_flags']=0
        fresh=Synchronizer();fresh.add(None,unknown)
        self.assertIsNone(fresh.snapshot()[0])

    def test_offsets_and_configuration_bounds(self):
        s=Synchronizer(tof_offset_us=-10000)
        s.add(None,meta(samples=[sample(1010000)]))
        self.assertEqual(s.snapshot()[0]['sync']['skew_ms'],0)
        for value in (float('nan'),0,101):
            with self.assertRaises(ValueError):Synchronizer(value)

    def test_capture_and_preview_use_same_paired_payload_without_live_uart(self):
        s=Synchronizer();image=np.full((4,5,3),17,np.uint8)
        s.add(image,meta(samples=[sample(1007000)]))
        with patch.object(server,'synchronizer',s),server.app.test_client() as client:
            r=client.post('/api/capture');self.assertEqual(r.status_code,200)
            with zipfile.ZipFile(io.BytesIO(r.data)) as archive:
                data=json.loads(archive.read('tof.json'))
                self.assertEqual(data['tof']['d'],[1234]*64)
                self.assertEqual(data['synchronization']['skew_ms'],7)
                self.assertTrue(archive.read('rgb.png').startswith(b'\x89PNG'))
            r=client.get('/api/sync/pair?depth=1');self.assertEqual(r.status_code,200)
            self.assertEqual(r.json['sync']['camera_frame'],1)
            self.assertEqual(r.json['tof']['n'],1)
            self.assertIn('depth_jpeg',r.json)
        with patch.object(server,'synchronizer',Synchronizer()),server.app.test_client() as client:
            self.assertEqual(client.post('/api/capture').status_code,409)
            self.assertEqual(client.get('/api/sync/pair').status_code,503)


if __name__ == '__main__':unittest.main()
