# Detect biển báo trên V851S

Đã nạp và chạy `yolo8n_640_batch1_sign_uint8_v851s.nb` trên NPU thật ngày
12/11/2026. Model nằm tại `/mnt/UDISK/npu/yolo8n_sign.nb`; bản gốc nằm trong
`NPUWork/yolo8n_640_uint8_TrafficSign`.
SHA256: `65e4a7b359a4ea3595d724f769faab467e54328008e6b569c2ff41a7f1e7775c`.

## Chọn chế độ

Mở http://localhost:8515, chọn **Detect biển báo · YOLO 640×640**, bấm
**Áp dụng**. Có thể chuyển lại **Detect người · YOLO**; lựa chọn lane được
giữ nguyên. Board lưu chế độ ở `/etc/camera-rtsp.detector`, giá trị `sign`,
`person` hoặc `lane`. Chuyển chế độ sẽ khởi động lại tiến trình camera để
thu hồi heap VIPLite trước khi nạp model khác, nên hình tạm ngắt vài giây.

API dùng chung cơ chế UART độc quyền:

```bash
curl -X POST http://localhost:8515/api/camera/detection \
  -H 'Content-Type: application/json' -d '{"mode":"sign"}'
```

Kết quả POST chỉ xác nhận nhận yêu cầu. Đọc `/api/camera`, kiểm tra
`encoder.detection.mode == "sign"`, `enabled == true`, `phase == "running"`
và `error == ""` để xác nhận model đã chạy.

## Pipeline

- Camera NV21 640×480 → RGB UINT8 planar NCHW 1×3×640×640.
- Letterbox căn giữa, giữ tỉ lệ; camera hiện tại giữ nguyên 640×480,
  padding RGB `(114,114,114)` ở trên 80 pixel và dưới 80 pixel, trái/phải 0.
- NEON chuyển màu và ghi trực tiếp ba plane, không nội suy thừa khi ảnh đã
  có chiều rộng 640. Các kích thước khác dùng resize bilinear căn giữa.
- Chế độ G2D của model người cố định 320, nên profile sign dùng NEON khi
  cấu hình backend là G2D; trạng thái báo đúng backend thực tế.
- Một lớp `item` được hiển thị là `sign`; không phân biệt tên từng loại
  biển báo. DFL 16 bin, sigmoid class logits, score ≥0.25, NMS IoU 0.45.
- Đọc shape, scale, zero-point của sáu output trực tiếp từ runtime.
  Trừ padding/chia tỉ lệ trước khi vẽ box và nhãn `sign score` lên camera.
- VIPLite giữ heap khởi tạo 12 MiB theo cấu hình ổn định của board hiện tại.
  Không đổi kernel hoặc firmware driver.

## Kiểm chứng

`logs/sign-board/standalone.log`: chạy NBG 10 lượt với input RGB UINT8 từ
ảnh calibration 0000, infer riêng khoảng 121 ms/lượt. Sáu output tải về
qua UART và kiểm tra checksum, lưu tại `logs/sign-board/output*.bin`.

`logs/sign-board/validation.json`: input UINT8 giống chính xác input của
PC emulation. Cosine sáu output ≥0.99945; output phần cứng không giống
bit tuyệt đối với giả lập: max chênh lệch UINT8 lần lượt 3,6,3,8,4,5.
Cả hai bên phát hiện 2 biển báo; score giống nhau, IoU ghép lần lượt
0.99850 và 0.99388. C decoder khớp NumPy decoder trên output thực.
Ảnh minh họa: `logs/sign-board/hardware-reference-detections.jpg`.
Đây là kiểm tra một ảnh calibration trên chip, chưa phải đánh giá mAP.

Đã bấm chuyển sign → person → sign trên trình duyệt. Chế độ người tiếp
tục phát hiện người; sau đó sign chạy lại, không có lỗi nạp/infer. RTSP
640×480 đã giải mã được và WebRTC hiển thị khoảng 6.4 FPS tại lần chụp.
Ảnh: `../../output/playwright/sign-deploy.png`.
Cảnh camera kiểm tra chưa có biển báo, nên số box live bằng 0; không dùng
cảnh này để khẳng định recall thực tế.

Benchmark camera lấy đúng 120 ảnh sau 5 warmup; log gốc và thống kê ở
`logs/sign-board/benchmark.jsonl`, `benchmark-summary.json`:

| Bước | Trung bình (ms) | P95 (ms) |
|---|---:|---:|
| Preprocessing | 14.10 | 18.33 |
| NPU infer gồm cache | 122.98 | 123.16 |
| Riêng vip_run_network | 122.90 | 123.08 |
| Postprocessing | 1.88 | 2.24 |
| Copy NV21 | 0.78 | 0.93 |
| Vẽ (cảnh không có sign) | 0.004 | 0.005 |
| Encode H.264 | 4.01 | 4.27 |
| Publish RTSP | 1.53 | 4.46 |
| Pipeline | 145.31 | 151.33 |

Pipeline đo từ xử lý frame đến publish H.264, chưa gồm capture chờ ảnh,
truyền mạng và hiển thị trình duyệt. Số trên là phép đo ngắn hạn, không
phải nghiệm thu chạy lâu; giữ nguyên ghi nhận lỗi soak cũ trong README.

## Build và kiểm tra lại

```bash
bash Camera/v851s-camera/build.sh
bash Camera/v851s-camera/build_npu.sh
python3 -m unittest discover -s Camera/v851s-camera -p test_yolo_core.py
python3 -m unittest discover -s VL53L8CX_TOF/check_tof/gui -p test_controls.py
python3 Camera/v851s-camera/validate_sign_board.py
```

8 test core và 10 test controls đều đạt; 3 test updater cũ cũng đạt. Các
test mới kiểm tra 640 letterbox, giá trị padding, stride, RGB full/limited,
SIMD tail, vùng nhớ ngoài buffer, DFL một lớp và inverse letterbox.

`deploy_sign.py` dùng UART helper và thư mục HTTP `build/npu-deploy`,
`SIGN_HTTP_URL` mặc định `http://10.10.60.13:8521`. File staging đặt trên
UDISK để tránh chiếm RAM `/tmp`. Script kiểm MD5 trước khi cài, sao lưu
binary/supervisor `.pre-sign`, chạy kiểm tra NPU rồi bật camera ở sign.
Cần bàn giao UART từ container web khi chạy như các helper hiện có và
khởi động lại web sau khi xong. Server HTTP tạm của lần triển khai đã tắt.
