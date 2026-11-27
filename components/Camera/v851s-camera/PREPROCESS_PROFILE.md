# Phân tích preprocessing trên V851S

Đây là phân tích bản baseline. Nhánh số nguyên/NEON và thử nghiệm G2D
đã được triển khai sau đó; xem [PREPROCESS_OPTIMIZATION.md](PREPROCESS_OPTIMIZATION.md).

Camera trả `/dev/video0`, 640×480, NV21M hai plane, stride Y/VU 640/640.
Log driver: `logs/npu-camera-smoke.log`. Colorspace trả về 7 (JPEG/full
range), nên chuyển màu dùng nhánh full range. Dữ liệu ảnh hữu ích 460800
byte/frame: Y 307200 byte + VU 153600 byte. Kích thước MMAP cấp phát có
thể lớn hơn dữ liệu ảnh do alignment.

Model nhận RGB UINT8 planar/NCHW 320×320, 307200 byte. Ảnh nội dung được
resize còn 320×240, thêm padding 114 ở trên/dưới, mỗi phía 40 pixel.

Đường hiện tại chạy CPU trong `yolo_core.cpp:yolo_preprocess`, không dùng
bộ resize/đổi màu phần cứng. Với một ảnh:

- 76800 pixel đầu ra có nội dung.
- Mỗi pixel gọi `rgb` bốn lần: tổng 307200 lần chuyển NV21 → RGB.
- Mỗi pixel nội suy ba kênh rồi gọi `lroundf`: 230400 lần làm tròn.
- Tọa độ x được tính lại trong từng hàng, có phép chia số thực trong vòng lặp.
- Padding là một lần memset toàn bộ tensor 300 KiB.

## Đo tách trên board

Diagnostic `profile_preprocess.cpp` đọc ảnh camera đã lưu
`captures/camera-frame.nv21`. Giữ camera NPU đang chạy, không thay binary
camera hay thuật toán production. Chạy 12 lần, bỏ 2 lần đầu. Dùng
CLOCK_THREAD_CPUTIME_ID để không tính thời gian process chờ CPU; đo wall
time riêng để thể hiện ảnh hưởng tranh chấp CPU.

Phiên chẩn đoán tách mỗi hàng thành ba vòng lặp: tính tọa độ, đổi màu bốn
mẫu, nội suy/làm tròn/ghi NCHW. Output so với hàm gốc giống hoàn toàn,
max difference = 0 trên fixture. Việc tách vòng lặp tạo thêm truy cập bộ
nhớ và overhead đồng hồ, nên số đo này giúp định vị chi phí; không phải
phân rã chính xác 63.03 ms của pipeline trước đó.

| Phần chẩn đoán | CPU time trung bình, ms/ảnh |
| --- | ---: |
| Padding/memset | 0.22 |
| Tính tọa độ nội suy | 5.66 |
| NV21 → RGB, bốn mẫu/pixel | 24.47 |
| Bilinear + lroundf + ghi ba plane RGB | 27.44 |

Hàm gốc trên cùng ảnh: CPU time 53.74 ms, wall time 91.61 ms khi chạy
cạnh tranh với camera. Bản tách đo CPU time toàn hàm 59.07 ms. Không dùng
91.61 ms làm số đo camera production; preprocessing trước đó đo 63.03 ms
trong pipeline và trạng thái gần phép thử có trung bình khoảng 64.6 ms.
Không quy toàn bộ 27.44 ms cho riêng lroundf vì nhóm này còn gồm nội suy
và ghi output.

Kết luận: chi phí chính là chuyển màu lặp bốn mẫu và nội suy/làm tròn số
thực. Padding không phải nút thắt. CPU có VFP/NEON theo `/proc/cpuinfo`;
object hiện tại cho thấy code scalar VFP, có gọi rgb, lroundf và phép chia
float, không phải toàn bộ phép toán float được mô phỏng bằng phần mềm.

Hướng tối ưu nhỏ trước tiên: thêm nhánh chính xác cho 640×480 → 320×240
(tỉ lệ 2:1), dùng phép trung bình số nguyên bốn RGB đã clip, giữ thứ tự
chuyển màu rồi resize để bảo toàn kết quả. Có thể bỏ tính tọa độ float
trong vòng lặp và các lroundf ở nhánh này. Sau đó mới xem xét NEON hoặc
resize phần cứng nếu đo lại còn cần. Chưa thay production trong lần chẩn đoán.

Log đầy đủ `logs/preprocess-profile-cpu.log`, tổng hợp
`logs/preprocess-profile-summary.json`. `npu_profile_board.sh` tải diagnostic
và fixture qua HTTP tạm ở PC rồi chạy trên board; cần sửa IP/port nếu mạng
thay đổi. Diagnostic chứa bản đo tách vòng lặp, không được link vào camera.
