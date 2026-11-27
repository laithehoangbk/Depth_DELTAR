# Tối ưu preprocessing và kiểm chứng G2D trên V851S

Đã triển khai trên board. Mặc định dịch vụ camera dùng **NEON**, giữ nguyên
model UINT8, input 320×320 letterbox, score person ≥ 0.25, NMS IoU 0.45.
Ảnh camera vẫn 640×480 NV21M, stride Y/VU 640/640.

## Kết quả đo

Đo riêng trên **cùng ảnh NV21 camera đã lưu**, camera service tạm dừng,
30 lần/backend/range sau 5 warmup, CLOCK_MONOTONIC. ToF vẫn phát dữ liệu.
Bản build dùng Cortex-A7, NEON-VFPv4, -O2; không thay ABI float của SDK.

| Backend | Full range, ms/ảnh | So với bản tham chiếu |
| --- | ---: | --- |
| Reference float/bilinear | 56.20 | Tham chiếu |
| Integer 2:1 | 22.36 | Giống từng byte |
| NEON 2:1 | 8.15 | Giống từng byte |
| G2D resize NV21 + NEON chuyển màu | 5.58 | MAE 0.762/255; max 40 |
| G2D resize và chuyển RGB trực tiếp | 5.91 | MAE 12.012/255; chưa đạt kiểm tra màu |

Log bản cuối: `logs/preprocess-g2d-color-validation.log`. Log kiểm tra
ảnh ngẫu nhiên: `logs/preprocess-backends-validation.log`; integer/NEON
đều max error = 0, cả full range và limited range. Với ảnh ngẫu nhiên,
G2D có sai khác lớn hơn nhiều do thứ tự lọc/clipping và chroma khác biệt;
không coi nó tương đương pixel với pipeline tham chiếu.

Đo **camera trực tiếp**: mỗi backend 125 ảnh, bỏ 5 warmup, lấy 120 mẫu.
Hai lượt quay ở thời điểm khác nhau, không phải cùng frame. Lượt này cảnh
không có box người vượt ngưỡng nên postprocessing nhẹ hơn lượt đo trước.

| Bước | NEON mean / P95 (ms) | G2D resize + NEON mean / P95 (ms) |
| --- | ---: | ---: |
| Preprocessing | 9.67 / 12.75 | 5.83 / 8.25 |
| NPU inference, gồm cache sync | 74.42 / 74.64 | 74.47 / 74.77 |
| Postprocessing | 0.50 / 0.63 | 0.50 / 0.59 |
| Tổng ba bước | 84.58 / 87.79 | 80.80 / 83.03 |

Preprocessing NEON giảm từ 63.03 ms đã đo trước đó xuống 9.67 ms,
khoảng **6.5 lần**. Phép đo cùng ảnh phía trên xác nhận lợi ích độc lập
với thay đổi cảnh. NPU hiện chiếm phần lớn thời gian xử lý.

Trạng thái encoder ở frame 100: NEON 9.826 FPS, CPU 18.6%, RSS 4500 KiB,
MemAvailable 2688 KiB; G2D 9.669 FPS, CPU 15.9%, RSS 3704 KiB,
MemAvailable 2100 KiB. Đây là snapshot, chưa phải thử nghiệm dài hạn hay
FPS nhận trên trình duyệt. Tổng ba bước chưa gồm capture/copy NV21/vẽ box,
encode, truyền mạng và hiển thị.

Log gốc và thống kê: `logs/preprocess-backends/benchmark-{neon,g2d}.jsonl`,
`status-{neon,g2d}.json`, `live-summary.json`.

## Thay đổi thuật toán

`yolo_core.cpp` có ba đường CPU, có thể chọn riêng để so sánh:

- `reference`: giữ nguyên thuật toán float/bilinear cũ.
- `integer`: nhánh riêng 640×480 → 320×240. Dùng chung thành phần U/V
  trong nhóm 2×2, clip từng RGB nguồn rồi lấy `(sum + 2) >> 2`.
- `neon`: cùng công thức integer, xử lý 8 pixel đầu ra mỗi lần bằng NEON,
  ghi trực tiếp ba plane RGB trong input NPU. Không tạo RGB trung gian
  640×480, không cấp phát bộ nhớ theo frame, không gọi lroundf theo pixel.

Các kích thước khác vẫn dùng đường generic tham chiếu. Letterbox giữ
padding 114, top/bottom 40 pixel trong luồng camera hiện tại.

`yolo_g2d.cpp` cấp một lần hai ION buffer: NV21 nguồn 450 KiB và NV21
đích 112.5 KiB. Mỗi frame copy theo stride, flush cache nguồn, gọi
G2D_CMD_BITBLT_H qua DMA-BUF fd, đồng bộ cache đích rồi NEON đổi ảnh
320×240 sang RGB NCHW. Thời gian đo **đã gồm copy, cache sync và packing**.
Chưa thực hiện import trực tiếp V4L2 DMA-BUF để bỏ copy nguồn.

G2D resize trên YUV rồi mới đổi màu, trong khi tham chiếu đổi màu/clip
trước rồi resize. Bộ lọc chroma của phần cứng cũng có thể khác. Vì vậy
G2D là lựa chọn thử nghiệm, không mặc định thay preprocessing đã kiểm định.

## Kiểm tra output và detection

- Sáu test PC pass: generic resize/stride/range/padding, integer so với
  reference từng byte, packing NV21 đã resize, DFL/NMS, đầu vào lỗi và
  vùng biên khi vẽ. Tám test web hồi quy pass.
- Kiểm tra packing NEON trên ARM với ảnh ngẫu nhiên, cả hai range,
  `PACK_CHECK ... exact_match=1`.
- Build ARM `-Wall -Wextra -Werror` pass.
- Trên cùng fixture busstop 640×480 NV21 full range, NPU với reference,
  integer và NEON cho **7 box người giống hệt tọa độ và score**.
- G2D resize + NEON cho 6 box vượt ngưỡng; box thấp gần score 0.253 của
  tham chiếu không còn vượt ngưỡng. Đây là thay đổi proposal trên một ảnh,
  chưa có ground truth để suy ra precision/recall hay số người bị bỏ sót.
- Cả G2D và NEON chạy đủ 125 frame camera và thoát 0. Sau đó đã cài
  binary và supervisor cho camera chạy liên tục bằng NEON.

`g2d-rgb` là đường chẩn đoán chuyển trực tiếp sang RGB theo format SDK.
Đã thử cả ảnh và các màu đồng nhất: xám full-range Y=128,U=128,V=128
cho RGB 112,112,112 thay vì 128,128,128. Các màu khác cũng lệch.
Không bật đường này làm mặc định; cần điều tra CSC/format của driver
trước khi sử dụng. Chưa sửa hoặc flash kernel. Log ban đầu trước khi
điều chỉnh format RGB được giữ riêng; dùng log `preprocess-g2d-color-validation.log`
cho kết quả đường RGB cuối cùng.

## Build và chọn backend

```bash
bash Camera/v851s-camera/build.sh
bash Camera/v851s-camera/build_npu.sh
python3 Camera/v851s-camera/test_yolo_core.py
```

`build_preprocess.sh` build core NEON, adapter G2D và
`build/npu-deploy/benchmark_preprocess`. Dùng headers/libion đã có trong
SDK; không thêm thư viện bên ngoài. Model không cần convert lại.

Trên board, chọn backend dịch vụ qua file cấu hình:

```sh
echo neon > /etc/camera-rtsp.preprocess
/etc/init.d/S99camerartsp restart
# Thử G2D: thay neon bằng g2d; đối chiếu detection trước khi giữ lâu dài.
```

Các giá trị: `reference`, `integer`, `neon`, `g2d`, `g2d-rgb`, `auto`.
`auto` chọn NEON ở kích thước camera hiện tại. Cũng có thể đặt
`NPU_PREPROCESS` khi chạy binary trực tiếp. Trạng thái JSON/web có trường
`detection.preprocessing` để biết backend đang chạy.

Để benchmark cùng fixture trên board (tạm dừng camera để tránh tranh chấp CPU):

```sh
/etc/init.d/S99camerartsp stop
/mnt/UDISK/npu/benchmark_preprocess
/etc/init.d/S99camerartsp start
```

`PROFILE_NV21` chọn file NV21 packed 640×480; `PROFILE_RANDOM=1` kiểm tra
ảnh ngẫu nhiên, `PROFILE_PACK_ONLY=1` chỉ kiểm tra packing và
`PROFILE_COLOR_ONLY=1` chạy color chart cho đường G2D RGB.

Trên board có `/usr/bin/camera_rtsp.pre-opt` là binary trước tối ưu;
`/usr/lib/camera-rtsp/supervise.pre-opt` là supervisor trước tối ưu.
Muốn đối chiếu tốc độ, chọn `reference` bằng cấu hình là đủ, không cần
thay binary. Các phép thử ngắn hạn không thay cho soak test và đánh giá
precision/recall trên tập validation nếu chọn G2D.

## Lưu ý cập nhật binary khi RAM thấp

Một lần cập nhật qua helper cũ đã tải executable 2.1 MiB vào `/tmp`
(tmpfs), làm OOM kill camera. Đã xóa file tạm, khởi động lại camera và
sửa `board_camera.update_stream` để staging trên UDISK, kiểm tra checksum,
đổi tên binary rồi dọn staging trong finally. Ba test failure/success
cho helper đã pass; cập nhật lại trên board qua UDISK đã thành công.
Không coi lần OOM này là phép thử ổn định đạt yêu cầu.

Log lỗi và phục hồi: `logs/preprocess-final-install.log`,
`logs/preprocess-update-recovery.log`; cập nhật thành công:
`logs/preprocess-final-install-udisk.log`. Binary cuối trên board có
MD5 `70f1d3b9d176fde8b38cb0cdee8cb3c8`. Chỉ khác bản chạy live benchmark
ở format của nhánh chẩn đoán `g2d-rgb`; đường NEON và G2D resize không đổi.

Kiểm tra sau cập nhật thành công: camera chạy liên tục 96 giây, 935 frame,
encoder 9.726 FPS, preprocessing trung bình 10.147 ms trên 930 ảnh sau
warmup; NPU 74.494 ms, post 0.973 ms. Web hiển thị khoảng 9.5 FPS và box
người đúng trên ảnh camera; ToF nhận khoảng 15.12 Hz. Ảnh giao diện tại
`output/playwright/npu-optimized.png` tính từ gốc dự án, trạng thái trong
`logs/preprocess-final-web-camera.json` và `preprocess-final-web-tof.json`.
Các số này cho thấy khác biệt giữa phép đo 120 ảnh và tải xem web thực tế;
chưa phải kết quả soak test dài hạn.
