import unittest
from unittest.mock import patch
import torch
from run_deltar import cuda_device


class CudaDeviceTests(unittest.TestCase):
    def test_cpu_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, 'bắt buộc'):
            cuda_device(torch, 'cpu')

    def test_missing_cuda_never_falls_back(self):
        with patch.object(torch.cuda, 'is_available', return_value=False):
            with self.assertRaisesRegex(RuntimeError, 'không khả dụng'):
                cuda_device(torch, 'cuda:0')

    def test_invalid_gpu_is_rejected(self):
        with patch.object(torch.cuda, 'is_available', return_value=True), patch.object(torch.cuda, 'device_count', return_value=1):
            with self.assertRaisesRegex(RuntimeError, 'không tồn tại'):
                cuda_device(torch, 'cuda:1')

    def test_selected_gpu_is_explicit(self):
        with patch.object(torch.cuda, 'is_available', return_value=True), patch.object(torch.cuda, 'device_count', return_value=2), patch.object(torch.cuda, 'set_device') as select:
            self.assertEqual(cuda_device(torch, 'cuda:1'), torch.device('cuda:1'))
            select.assert_called_once_with(1)


if __name__ == '__main__':
    unittest.main()
