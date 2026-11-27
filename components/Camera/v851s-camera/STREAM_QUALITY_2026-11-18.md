# Kiểm tra chất lượng stream camera - 18/11/2026

Theo yêu cầu, đã dừng `v851s-tof-web` (localhost:8515) và
`v851s-camera-bridge` để đo trực tiếp RTSP từ V851S. Hai container này được
để ở trạng thái dừng sau kiểm tra. Camera trên mạch và ToF tiếp tục chạy.
Không đổi cấu hình encoder hoặc nạp binary trong lượt kiểm tra này.

## Kết luận

Luồng có nhịp hình khoảng 15 FPS và giải mã được, nhưng chất lượng chi tiết
chỉ phù hợp xem tổng quan ở VGA. Ảnh có các mảng/khối nén trên trần và nền,
cạnh đồ vật bị mềm. Bitrate video thực trong clip khoảng 102 kbit/s và QP
macroblock trong mẫu cao (40–48). Đây là bằng chứng ảnh đang bị nén mạnh;
chưa đủ dữ liệu để quy toàn bộ độ mềm ảnh cho nén, ống kính hay ISP.

## Số đo

| Chỉ số | Kết quả |
| --- | --- |
| Nguồn | RTSP trực tiếp từ mạch, TCP; không qua web/WebRTC/MediaMTX |
| Địa chỉ tại lúc đo | rtsp://10.10.60.38:8554/camera |
| Codec | H.264 Baseline, level 3.0, không B-frame |
| Độ phân giải | 640×480, YUV420 8-bit, full range |
| Màu trong bitstream | bt470bg; cần chart để kiểm tra độ chính xác màu |
| FPS do mạch báo | 14,999–15,000 trong 13 mẫu beacon |
| Clip lưu | 90 giây, 1.351 frame giải mã; có một khoảng PTS bằng 0 lúc đầu |
| Bitrate video payload | 101,84 kbit/s |
| Bitrate file gồm overhead | 103,22 kbit/s; file 1.161.174 byte |
| Cấu hình trong source | 800 kbit/s, CBR, QP frame min 20/max 45 |
| QP mẫu log decoder | 37.200 macroblock, min 40, mean 41,12, P95 45, max 48 |
| Khoảng keyframe | Trung vị 8 frame, tối đa 8, khoảng 0,53 giây ở 15 FPS |
| PTS file sau bắt đầu | Chủ yếu 66–67 ms/frame; không có khoảng >100 ms |
| Giải mã lại file | FFmpeg -xerror exit 0; log warning/error rỗng |
| Đo trực tiếp bổ sung | 450 frame / 30 giây video, exit 0; dup/drop phía FFmpeg đều 0 |
| CPU camera | Trung bình khoảng 11,65% trong mẫu beacon |
| MemAvailable nhỏ nhất trong beacon | 14.612 KiB |
| Theo dõi mạch | 100,31 giây, boot ID không đổi, ToF nhận 1.518 frame |

Bitrate trong source là mức cấu hình, không phải phép đo lưu lượng đã phát.
Không kết luận link mạng bị giới hạn 102 kbit/s. QP ở đây là dữ liệu macroblock
mà decoder ghi lại, không phải giá trị QP trung bình do API encoder báo.
Mức QP macroblock có thể khác giới hạn QP frame trong cấu hình.

## Đánh giá ảnh mẫu

Đã lấy frame ở giây 5, 45 và 85. Phần dưới contact sheet là crop 320×240,
phóng nearest-neighbor 2× để nhìn các khối ảnh, không làm nét hoặc dùng AI.

- Trần/nền ít texture có mảng màu và ô nén dễ nhận ra; cạnh cửa gió và vật
  ở xa thiếu chi tiết. QP cao là một yếu tố có thể làm tình trạng này nặng hơn.
- Ánh sáng trong phòng đủ nhìn bố cục; một số đèn sáng và vùng dưới bàn tối.
  Chưa có chart phơi sáng/màu nên không chấm điểm chính xác WB/dynamic range.
- Có người chuyển động trong clip nhưng chưa thử chuyển động nhanh, rung,
  thiếu sáng hoặc cảnh nhiều texture. Chưa đánh giá motion blur đầy đủ.
- VGA 640×480 vốn giới hạn khả năng đọc chữ và chi tiết nhỏ/xa. Không suy
  ra độ chính xác detector hoặc nhận dạng khuôn mặt từ các ảnh mẫu này.

[Contact sheet và crop](captures/stream-quality-2026-11-18/quality-contact.png)

[Ảnh gốc giây 45](captures/stream-quality-2026-11-18/frame-045.png)

[Clip RTSP 90 giây](captures/stream-quality-2026-11-18/direct-rtsp-90s.mkv)

## Nhịp hình và độ trễ

PTS đều không đồng nghĩa độ trễ từ sensor đến màn hình thấp. Khi web dừng,
không có phép đo trình duyệt. Chưa đặt đồng hồ/đèn marker trong cảnh hoặc đồng
bộ timestamp sensor với PC nên chưa đo được end-to-end latency.

Log timestamp đầu ra decoder trên PC có các đợt frame dồn cụm. Bộ thu log
chi tiết đầu tiên kết thúc với mã 143, chỉ lưu đủ khoảng 76 giây log decoder;
không dùng log đó để khẳng định toàn bộ 90 giây nhận liên tục, không có mất gói,
hay quy nguyên nhân trễ cho Wi-Fi. Clip đã lưu được kiểm tra riêng đủ 90 giây
và giải mã đủ 1.351 frame. Phép đo trực tiếp bổ sung một đầu ra 30 giây kết
thúc sạch, trả 450 frame và exit 0. Một lần thu timing chi tiết khác cũng bị
dừng mã 143 nên chưa có thống kê jitter hoàn chỉnh đủ tin cậy để công bố.

Lệnh `iw` không có trên firmware hiện tại, vì vậy lượt này không thu được RSSI/
Wi-Fi link rate qua lệnh đó. Không thay driver hay cấu hình mạng để lấy số đo.

## Hướng cải thiện đề xuất, chưa áp dụng

1. Ưu tiên A/B chất lượng nén trên cùng cảnh: thử giới hạn QP thấp hơn,
   ví dụ max 32–36; kiểm tra tác dụng thực bằng log QP và ảnh giải mã.
   Giữ bitrate ban đầu để phân biệt tác dụng của QP với thay đổi bandwidth;
   nếu cần thêm ngân sách, mới thử 1–1,5 Mbit/s và đo lại.
2. Đối chiếu một frame YUV trước encode với frame H.264 cùng thời điểm để
   tách lỗi ISP/ống kính khỏi nén. Hiện không có reference cùng frame nên
   không đưa PSNR/SSIM hoặc điểm chất lượng giả định.
3. Nếu cần chi tiết xa, thử 720p/1080p sau khi xác nhận sensor/ISP/driver.
   `camera_capture.c` hiện giới hạn môi trường tối đa 640×480; tăng số trên
   giao diện không đủ để tăng độ phân giải thực.
4. Với nhu cầu điều khiển robot độ trễ thấp, đo marker end-to-end, sau đó
   kiểm tra queue, decoder và TCP/network thay vì chỉ nhìn FPS trung bình.

## Bằng chứng

- [Tổng hợp số đo](logs/stream-quality-2026-11-18/summary.json)
- [Metadata codec](logs/stream-quality-2026-11-18/codec-metadata.json)
- [Packet/frame timestamps](logs/stream-quality-2026-11-18/packets-frames.json)
- [Live check 30 giây](logs/stream-quality-2026-11-18/live-30s-result.json)
- [Progress live check](logs/stream-quality-2026-11-18/live-30s-progress.txt)
- [Theo dõi boot ID/ToF](logs/stream-quality-2026-11-18/board-monitor.json)
- Log QP, decoder và UART nằm cùng thư mục log.

Đây là phép kiểm tra ngắn trong một cảnh văn phòng, không phải chứng nhận
ổn định dài hạn hay đánh giá chất lượng camera bằng test chart.
