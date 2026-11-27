# YOLOv8s UINT8 trên camera V851S

Số đo bên dưới là baseline trước tối ưu preprocessing. Bản đang triển khai
đã dùng NEON; kết quả mới tại [PREPROCESS_OPTIMIZATION.md](PREPROCESS_OPTIMIZATION.md).

Đã nạp và chạy model thật trên NPU, camera RTSP có box người. Model:
`NPUWork/yolov8s_320_uint8/yolov8s_320_batch1_6outputs_uint8_v851s.nb`.
Trên board: `/mnt/UDISK/npu/yolov8s.nb`.
SHA256: `3f7ceff79609f1f5e0e3d99dd2dbacfc4742abd3c93cb58542e2fd48ee83d236`.

Camera NV21 640×480 → RGB UINT8 NCHW 320×320, letterbox giữ tỉ lệ,
ảnh 320×240 và padding 114 ở trên/dưới, mỗi phía 40 pixel.
Giải mã 6 output UINT8 bằng scale/zero point lấy trực tiếp từ VIPLite.
DFL 16 bins, sigmoid, chỉ lấy COCO person (class 0) khi class này có score
lớn nhất trong 80 class; score ≥ 0.25, NMS IoU 0.45. Box được đổi về
tọa độ camera rồi vẽ cùng score trên NV21 trước khi encode H.264.

## Số đo trên board

120 ảnh camera liên tiếp, bỏ 5 ảnh warmup, dịch vụ ToF đang chạy.
Thời gian dùng CLOCK_MONOTONIC. Đây là số đo ngắn hạn của cảnh thử,
không phải độ trễ từ sensor đến màn hình.

| Bước | Trung bình (ms/ảnh) | P95 (ms/ảnh) |
| --- | ---: | ---: |
| Preprocessing | 63.03 | 65.35 |
| NPU inference, gồm cache sync | 74.43 | 74.60 |
| Postprocessing | 1.01 | 1.21 |
| Tổng ba bước | 138.47 | 140.74 |

Riêng `vip_run_network` trung bình 74.34 ms, cache sync 0.09 ms.
Preprocessing bao gồm NV21 → RGB, resize bilinear, letterbox và ghi NCHW.
Postprocessing gồm dequantize phần cần dùng, sigmoid/DFL, lọc person,
NMS và đổi tọa độ; chưa gồm vẽ box. Tổng chưa gồm capture, copy NV21,
vẽ box, encode, truyền mạng hay decode trên trình duyệt.

Trạng thái sau 142.8 giây: encoder 6.504 FPS, CPU ứng dụng 44.4%,
RSS 4228 KiB, MemAvailable 2852 KiB. FPS encoder được đo độc lập với
tổng ba bước; không phải FPS nhận trên web. Bản trước khi compile core
bằng `-O2` đo preprocessing 76.17 ms; bản hiện tại 63.03 ms.

Log gốc: `logs/npu-board/benchmark.jsonl`, `camera-status.json`;
tổng hợp: `logs/npu-benchmark-summary.json`.
Ảnh RTSP có box: `captures/npu-camera.png`.

## Kiểm tra tính đúng và giới hạn

`test_yolo_core.py` kiểm tra preprocessing với OpenCV (sai khác ≤ 1 mức
UINT8), stride/padding, DFL/NMS, thứ tự tensor, cảnh không có người và
biên bộ nhớ khi vẽ. Bốn test đã pass. Tám test hồi quy web cũng pass.
Build ARM dùng `-Wall -Wextra -Werror` đã pass.

Sáu output thực từ NPU được lưu trong `logs/npu-board/output*.bin`.
Ảnh busstop tham chiếu cho 6 người sau giải mã, thêm 1 xe buýt và 1 xe đạp
khi giải mã toàn bộ class. Đối chiếu ONNX trong
`logs/npu-board/reference-validation.json`; cosine các output 0.9676–0.9993.
Đây là kiểm tra chức năng trên ảnh tham chiếu, chưa đo precision/recall
trên tập validation.

VIPLite cấp trước heap 12 MiB, vì NBInfo báo cần 10,213,888 byte video
memory. Khi dùng heap khởi tạo 1 MiB, đã gặp kernel Oops tại nhánh dynamic
ION allocation/mmap. Cấp trước 12 MiB đã chạy qua phép thử 125 ảnh và
phiên camera liên tục sau đó. Đây là cách tránh nhánh lỗi đã quan sát,
chưa phải bản sửa kernel hay chứng nhận độ ổn định dài hạn. RAM còn khoảng
3 MiB nên cần kiểm thử lâu hơn trước khi thêm workload.

## Build, chạy và tắt NPU

Tại thư mục gốc dự án:

```bash
bash Camera/v851s-camera/build.sh
bash Camera/v851s-camera/build_npu.sh
python3 Camera/v851s-camera/test_yolo_core.py
```

Binary camera hiện đã cài tại `/usr/bin/camera_rtsp`; bản trước NPU được
giữ ở `/usr/bin/camera_rtsp.pre-npu`. Dịch vụ hiện hữu tự chạy camera;
file `/etc/camera-rtsp.npu-enabled` bật NPU qua các lần khởi động.
Có thể dùng biến môi trường `NPU_MODEL` khi chạy binary trực tiếp.

Để tắt NPU trên board:

```sh
rm -f /etc/camera-rtsp.npu-enabled
/etc/init.d/S99camerartsp stop
/etc/init.d/S99camerartsp start
```

Xem video tại `http://localhost:8515` trên PC; RTSP của board tại thời
điểm đo: `rtsp://10.10.60.230:8554/camera`. IP có thể đổi theo DHCP.
Trạng thái `/run/camera-rtsp.json` và beacon web có trường `detection`
với số người, score threshold và thời gian từng bước. Log benchmark RAM
`/run/npu-benchmark.jsonl` chỉ ghi 125 ảnh đầu mỗi lần khởi động camera
để giới hạn dung lượng; xử lý camera vẫn tiếp tục sau đó.

Đã kiểm tra stop/start dịch vụ: NPU giải phóng heap rồi cấp lại 12 MiB,
camera tiếp tục phát hiện người (log `logs/npu-restart-verification.log`).
Sau restart, trình duyệt hiển thị khoảng 5.4 FPS tại thời điểm kiểm tra,
ToF vẫn nhận 15.14 Hz. Ảnh giao diện lưu tại
`output/playwright/npu-live.png` tính từ gốc dự án. Số đo FPS trình duyệt
chỉ là mẫu tức thời và phụ thuộc mạng/máy xem.
