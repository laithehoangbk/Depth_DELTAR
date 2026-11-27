# Chế độ chỉ stream - kiểm tra trên V851S ngày 18/11/2026

Đã build, nạp binary camera mới lên Yuzukilizard và thêm lựa chọn trên web
`http://localhost:8515/`: **Chế độ camera V851S → Chỉ xem camera · không chạy AI → Áp dụng**.
Mạch được để ở chế độ `stream` sau khi kiểm tra.

## Thay đổi

- `camera_rtsp.cpp`: nhận mode stream, không mở model/VIPLite, bỏ nhánh inference
  và vẽ kết quả; trạng thái AI là disabled/none, input AI bằng 0. Vẫn nhận thay
  đổi chế độ để có thể bật AI trở lại. Supervisor hiện có restart camera qua cleanup.
- `gui/detection.py`: cho chọn stream mà không yêu cầu file model; ghi lựa chọn
  atomic và sync. Khi chọn AI, kiểm tra model và bật flag npu-enabled trước.
- `gui/index.html`: lựa chọn mới, trạng thái AI đã tắt, xóa timing AI trên web.
- Đồng bộ binary và supervisor trong pinet-deploy để chọn PiNet không nạp lại
  executable cũ thiếu mode stream.
- Bản camera trước nằm ở `/usr/bin/camera_rtsp.pre-stream` trên mạch.

Binary đã nạp MD5: `8e780be90dc3a53896a9db1d788e4d99`.

## Độ phân giải thực

Ba cách kiểm tra độc lập đều cho **640×480**:

1. FFprobe đọc H.264 RTSP, SPS báo width 640, height 480, r_frame_rate 15/1.
2. Giải mã một frame thành PNG, Pillow đọc đúng 640×480 RGB.
3. Trình duyệt báo videoWidth=640, videoHeight=480 và khoảng 15 FPS hiển thị.

Đây là kích thước của luồng video hiện cấu hình, không phải phép đo giới hạn
độ phân giải tối đa của sensor. Lần thay đổi này không tăng độ phân giải camera.

Ảnh: [frame giải mã](captures/stream-only-640x480.png),
[giao diện](../../output/playwright/v851s-stream-only.png).

## Chuyển chế độ và reboot

- Đã chuyển stream → YOLO person → stream. YOLO có inference thực, khoảng
  9,6 FPS trong mẫu; stream có bộ đếm inference bằng 0 và khoảng 15 FPS.
- Reboot phần mềm làm boot ID đổi từ
  `cd907b19-9025-4113-9c68-69e475bfa324` sang
  `3ba7bee8-ee98-40e4-8732-bba4e928654e`.
- Sau boot, file cấu hình vẫn là stream, camera tự chạy; không có handle
  `/dev/vipcore` trong tiến trình camera. model_load_ms=0, enabled=false,
  phase=disabled. Web tự kết nối lại.

## Lượt đo cuối 60 giây

31 mẫu API cách nhau khoảng 2 giây, tổng 60,17 giây:

| Chỉ số | Kết quả |
| --- | --- |
| Camera encoder FPS | 14,933–15,000; trung bình 14,976 |
| CPU camera trung bình | 12,15% |
| MemAvailable nhỏ nhất | 6.268 KiB; đây là snapshot, không phải peak bộ nhớ toàn hệ thống |
| Frame inference | 0 |
| RTSP ready | 31/31 mẫu |
| ToF live | 31/31 mẫu, khoảng 15,108–15,126 Hz |
| Bộ đếm frame ToF | 1.977 → 2.887, không reset |
| Frame serial thiếu tăng thêm | 0 |
| Khoảng lấy mẫu ToF >100 ms tăng thêm | 2 |
| FFmpeg giải mã | 900 frame / 60 giây video, khoảng 58,85 giây thực, exit 0 |

Các mẫu trạng thái không chứng minh mọi frame đều có độ trễ thấp. Số đo trên
không phải độ trễ từ cảnh thật tới màn hình.

## Sự cố ghi nhận và giới hạn

Trước bước nạp binary mới, boot ID đã đổi ngoài kế hoạch và ToF báo I2C2 START
không gửi được/timeout. Sau reboot phần mềm, ToF phục hồi. Trong một lượt đổi
mode sau đó, mạch lại boot ngoài kế hoạch và API điều khiển timeout; retry
stream → person → stream thành công. Không có đủ bằng chứng xác định nguyên
nhân lần reset ngoài kế hoạch, không coi đây là lỗi đã sửa bởi chế độ stream.

Lượt đo cuối chạy được camera + ToF, nhưng chưa phải kiểm tra ổn định dài hạn.
Không khẳng định hệ thống đã hết lỗi I2C/kernel/Wi-Fi từng gặp trước đây.

## Kiểm thử mã và bằng chứng

- Build ARM với -Wall -Wextra -Werror thành công.
- 11 tests điều khiển web pass, gồm stream không cần model và chọn lại AI
  khi flag trước đó chưa có.
- 15 tests camera/core/queue pass; bài thử queue NAL cũng pass.
- [Tổng hợp 60 giây](logs/stream-mode/summary.json)
- [Mẫu API đầy đủ](logs/stream-mode/final-monitor.json)
- [Reboot](logs/stream-mode/reboot.json)
- [FFprobe](logs/stream-mode/stream-ffprobe.json)
- [Log decoder](logs/stream-mode/final-decode.log)
- UART triển khai/kiểm tra trong `logs/stream-mode/*uart.txt`.
