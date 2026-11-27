# Kiểm thử cấu hình encoder V851S — 18/11/2026

## Phạm vi

GC2053 CSI → ISP → encoder H.264 phần cứng → RTSP Wi-Fi → MediaMTX →
Depth_DELTAR tại localhost:8525. Trang cấu hình: `/camera`.
Cấu hình đang lưu: stream không AI, 1280×720, 15 FPS, Baseline level 3.1,
VBR tối đa 1600 kbit/s, GOP 15, QP min/max/init 18/32/26, chất lượng VBR 18.

## Kết quả đã đo

- 22 unit test bridge và 9 test Depth backend đạt. Test C++ cấu hình với ASan/UBSan đạt;
  bản ARM biên dịch `-Wall -Wextra -Werror`; kiểm tra cú pháp JS và shell đạt.
- Trên board: VBR Baseline 720p15 đạt khoảng 14.99 FPS; FIXQP High 720p10 khoảng
  9.94 FPS; CBR Main VGA20 khoảng 19.88 FPS. SPS trong clip xác nhận profile/level.
  Đây là phép thử chức năng ngắn, không phải chứng nhận mọi tổ hợp tham số.
- VBR 720p15: bitrate khoảng 0.9–1.2 Mb/s tùy cảnh, CPU camera khoảng 15–16%.
- Khi áp dụng cấu hình, ToF vẫn nhận; 61 mẫu trạng thái trong 30 giây, tuổi frame tối đa
  khoảng 0.094 giây, bộ đếm không reset (`logs/encoding-config/tof-during-apply.json`).
- Cố ý tạo FPS=99 ngoài giới hạn: camera từ chối, supervisor khôi phục cấu hình trước.
  Boot ID giữ nguyên; 217 frame ToF trong 14.38 giây thử nghiệm.
  Bằng chứng: `logs/encoding-config/rollback-result.json`, `rollback-uart.txt`.
- Reboot bằng phần mềm: boot ID đổi, cấu hình 1280×720 VBR tồn tại và pending đã xóa.
  Bằng chứng: `logs/encoding-config/reboot.json`, `after-reboot-uart.txt`.
- Chất lượng VGA detail: QP macroblock trung bình 27.73, so với mẫu cũ 41.12.
  Hai lần chụp khác thời điểm/cảnh nên không dùng để kết luận PSNR hay mức cải thiện định lượng.

- Theo dõi cuối 30 giây: hai nguồn đều mới, không reset bộ đếm ToF; tuổi ảnh tối đa
  0.171 giây, tuổi ToF tối đa 0.094 giây. Encoder cuối kỳ 15.001 FPS, 1009.5 kbit/s,
  CPU 16.1%. FPS decode trên PC có thời điểm xuống 13.10; không coi là mất frame encoder.
  Dữ liệu: `logs/encoding-config/final-soak.json`.
- Giao diện đã kiểm tra desktop 1440 px và điện thoại 390 px, không tràn ngang;
  preview giải mã xác nhận 1280×720. Ảnh: `../../output/playwright/depth-camera-config.png`.

## Giới hạn và theo dõi

H.264; chưa triển khai H.265, ONVIF, WDR hoặc điều khiển ISP/phơi sáng.
Thay đổi độ phân giải cần hiệu chuẩn lại camera–ToF trước khi chạy DELTAR.
Bitrate VBR là mức tối đa yêu cầu; FIXQP không áp trần bitrate.
Ảnh web qua giải mã RTSP rồi MJPEG trên PC, không phải truyền H.264 trực tiếp đến browser.

Trong kiểm tra cuối sau reboot, mạch xuất hiện thêm một lần tự khởi động lại khoảng
10:27 UTC; log tiếp theo có lỗi I2C2 tại địa chỉ 0x29 rồi nạp lại firmware cảm biến.
Chưa xác định nguyên nhân reboot từ log hiện có. Đây là vấn đề độ ổn định hệ thống cần
điều tra riêng; không kết luận cấu hình encoder đã khắc phục các lần mất kết nối trước.
