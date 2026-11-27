# Lumi Depth Studio

Web chạy trên PC, giữ ToF 8×8 và ảnh camera cùng hàng cả trên điện thoại. Dùng logo gốc, màu lấy từ pixel logo `#008C4F`. Trang cấu hình encoder gửi yêu cầu qua cầu nối UART hiện có.

## Khởi chạy

Cầu nối camera/ToF hiện có cần hoạt động trước (API tại `http://127.0.0.1:8515`,
RTSP relay tại `rtsp://127.0.0.1:8555/camera`). Trong thư mục này:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python server.py
```

Mở **http://localhost:8525**. Có thể đổi `RTSP_URL`, `TOF_URL`, `DEPTH_PORT` bằng biến môi trường. Camera mặc định đọc MediaMTX `rtsp://127.0.0.1:8555/camera`. Web không giữ UART trực tiếp; trang cấu hình gửi yêu cầu tới cầu nối tại cổng 8515. Server bind localhost; dùng cho máy PC tại chỗ. Flask server phục vụ thử nghiệm tại máy, chưa đóng gói production.

Xem mặc định: Camera → RTSP TCP → MediaMTX → WebRTC H.264 → trình duyệt. Lựa chọn MJPEG dự phòng: RTSP → PyAV trên PC → MJPEG (tối đa 15 FPS). ToF → cầu nối có sẵn → `/api/status` → web. WebRTC không nén lại JPEG; MJPEG dùng JPEG giải mã trên PC, cần đo CPU/băng thông nếu mở nhiều trình duyệt. WebRTC hiển thị FPS trình duyệt qua requestVideoFrameCallback; MJPEG hiển thị FPS decode nguồn. Vòng đọc giữ ảnh mới nhất, không xếp hàng suy luận.

Nút **Lưu cặp dữ liệu** tải ZIP gồm RGB PNG và JSON ToF với thời gian nhận, timestamp board, mask suy ra từ giá trị 0, timestamp trên mạch và độ lệch ghép cặp. Chỉ cho lưu cặp theo timestamp trên mạch có tuổi nhận dưới 1 giây và lệch không quá 35 ms. Metadata ghi rõ đây là timestamp phần mềm, chưa đồng bộ thời điểm phơi sáng/đo bằng phần cứng.

**Xem nội suy ToF** chỉ phóng lớn khoảng cách bằng nội suy có trọng số hợp lệ, không dùng RGB, không phải DELTAR và không phải kết quả depth đã hiệu chuẩn. Khoảng cách bằng 0 là không hợp lệ, không phải vật ở sát cảm biến.

## DELTAR thật

Mã gốc: https://github.com/zju3dv/deltar (bản clone trong `vendor/deltar`, giữ LICENSE).
Bài báo: https://arxiv.org/pdf/2209.13362.
Hiệu chuẩn tác giả: https://github.com/eugenelyj/Calib_DELTAR.

DELTAR lấy 16 mẫu giả thuyết từ phân bố Gaussian (mean/std) ở mỗi vùng ToF, mã hóa bằng PointNet. Nhánh RGB dùng EfficientNetV2-B3. Cross-attention hợp nhất đặc trưng ToF với vùng RGB đã căn chỉnh, self-attention truyền thông tin sang phần ngoài FoV ToF. Decoder dự đoán các depth bin thích nghi và tổng có trọng số xác suất để tạo depth dày đặc theo mét.

Luồng UART hiện tại chỉ có `d[64]`, không có std/phân bố và ánh xạ vùng sang camera. Không thể phục hồi độ rộng phân bố thật từ một giá trị khoảng cách; không tự gán sigma hoặc giả định hai FoV trùng nhau. Trọng số NYU không nằm trong GitHub. Vì vậy hiện chưa thể xuất **DELTAR live đã kiểm chứng** chỉ từ các dữ liệu sẵn có.

### Đầu vào và chạy mô hình

1. Đã nhận trọng số tại `deltar/nyu.pt`; runner sử dụng đường dẫn này mặc định. Có thể đổi bằng `DELTAR_WEIGHTS`.
2. Cài PyTorch/torchvision có CUDA tương thích GPU NVIDIA trên PC, `timm`, `einops`, `tqdm`. Tham khảo phiên bản upstream trong `vendor/deltar/requirements.txt`; đây là nghiên cứu năm 2022, không cài mù toàn bộ file conda vào môi trường hiện tại. Runner không tải pretrained encoder riêng vì nyu.pt đã chứa toàn bộ trọng số. Hai constructor upstream thêm tùy chọn pretrained_encoder/pretrained, giữ mặc định cũ; runner đặt False rồi nạp checkpoint strict.
3. Hiệu chuẩn camera (intrinsics/distortion), extrinsics và thứ tự/hướng 64 vùng. Thu mean/std thật từ cảm biến hoặc fit histogram theo phương pháp tác giả; xác minh đơn vị và ý nghĩa sigma từ driver trước khi sử dụng. Cần bổ sung giao thức board để gửi phân bố hoặc thống kê tương ứng, không thể chỉ sửa web.
4. Tạo `data/input.npz` bằng `numpy.savez` với các khóa:

| Khóa | Shape / kiểu | Nội dung |
|---|---|---|
| `rgb` | 480×640×3 uint8 | RGB, không BGR, cùng hình học đã hiệu chuẩn |
| `hist_data` | 64×2 float32 | mean/std theo **mét**, std > 0 ở vùng hợp lệ |
| `rect_data` | 64×4 float32 | y0,x0,y1,x1 của vùng ToF trên ảnh 480×640 |
| `mask` | 64 bool | vùng có phân bố hợp lệ |

```bash
python3 run_deltar.py
# Mặc định bắt buộc CUDA; chọn GPU khác bằng DELTAR_DEVICE=cuda:1
```

Đổi đường dẫn bằng `DELTAR_INPUT`, `DELTAR_WEIGHTS`. Script gọi kiến trúc gốc, normalize ImageNet giống dataloader, n_bins=256, min_depth=.001, max_depth=10, sample 16 hypotheses. Không sửa vendor config argparse; adapter cấp cấu hình inference tối thiểu. Đầu ra `outputs/depth_mm.png` là PNG uint16 mm, `depth_m.npy` là float mét, `depth_preview.png` là ảnh màu thang 0–4 m. Đây là runner cho cặp đã chuẩn bị, chưa phải vòng suy luận live trên web.

## Kiểm tra

```bash
python3 -m unittest test_depth.py -v
curl http://localhost:8525/api/state
```

Cần kiểm tra tiếp trên dữ liệu ground truth: mặt phẳng gần/xa, vật nhỏ, rìa vật, vùng thiếu ToF, che khuất, ánh sáng yếu và cảnh chuyển động. Đo RMSE/AbsRel, tỉ lệ vùng hợp lệ, latency decode/sync/inference và FPS browser riêng. Chưa có cơ sở cam kết DELTAR 15 FPS trên V851S; thiết kế hiện tại dành suy luận cho PC.

### Tạm dừng giao diện cũ, giữ nguồn cho Depth Studio

Depth Studio phụ thuộc hai service `v851s-tof-web` (ToF API) và
`v851s-camera-bridge` (RTSP relay). Dừng container sẽ làm mất nguồn dữ liệu.
Nếu chỉ muốn dừng giao diện cũ cổng 8515, tạo file
`../VL53L8CX_TOF/check_tof/v851s/logs/ui-paused`. Khi có file này,
trang `/` và `/index.html` ở 8515 trả HTTP 503 kèm địa chỉ Depth Studio;
API ToF và cầu RTSP vẫn hoạt động. Xóa file để mở lại giao diện cũ.
File được kiểm tra theo từng request, không cần restart để đổi trạng thái.

```bash
docker start v851s-camera-bridge v851s-tof-web
touch ../VL53L8CX_TOF/check_tof/v851s/logs/ui-paused
# Khi cần mở lại giao diện cũ:
# rm ../VL53L8CX_TOF/check_tof/v851s/logs/ui-paused
```

Các đường dẫn tương đối trên được chạy từ thư mục `Depth_DELTAR`.


## Cấu hình camera RTSP

Mở **http://localhost:8525/camera** hoặc chọn **Cấu hình camera** trên trang chính.
Có preview, ảnh PNG, preset tiết kiệm/cân bằng/rõ chi tiết và các tham số H.264:
độ phân giải 320×240, 640×480, 1280×720; FPS 5–30; bitrate 200–4000 kbit/s;
CBR/VBR/QP cố định; Baseline/Main/High; GOP; QP; chất lượng VBR.
Độ phân giải chỉ đổi trong chế độ stream không AI. Các giá trị FPS là yêu cầu encoder,
không bảo đảm mọi tổ hợp đều đạt tốc độ tối đa trên phần cứng.

Bấm **Lưu & áp dụng** để ghi xuống mạch. Camera khởi động lại riêng trong vài giây;
ToF không bị restart. Chỉ báo thành công khi nhận lại revision và thông số đang chạy.
Cấu hình lưu `/etc/camera-rtsp.conf`, tồn tại sau reboot. Nếu camera không phát frame
trong thời gian kiểm tra 20 giây, supervisor khôi phục cấu hình trước; giao diện có báo lỗi.
Bridge cần quyền truy cập serial để áp dụng; xem ảnh không cần chiếm thêm UART.
API nội bộ: `/api/camera/config` GET/POST, proxy tới `CAMERA_CONFIG_URL`
(mặc định `http://127.0.0.1:8515/api/camera/encoding`).

Đã thử trên GC2053/V851S: 720p15, VBR 1600 kbit/s, GOP 15, QP 18/32/26,
chất lượng VBR 18 (preset Rõ chi tiết). Bitrate thực phụ thuộc cảnh; FIXQP không có
trần bitrate. Đổi độ phân giải cần hiệu chuẩn lại RGB–ToF trước khi chạy DELTAR.
Chưa cung cấp H.265, ONVIF hay chỉnh ISP/phơi sáng theo giao diện camera thương mại.
Xem báo cáo: `../Camera/v851s-camera/ENCODING_CONFIG_TEST_2026-11-18.md`.


## Xem với độ trễ thấp

Ở trang chính và `/camera`, chọn **WebRTC · độ trễ thấp** (mặc định).
Tái sử dụng MediaMTX và reader đang có; H.264 được chuyển tới trình duyệt qua
`http://localhost:8889/camera/whep` (ICE UDP/TCP localhost:8189). MediaMTX cho phép
origin localhost/127.0.0.1:8525. Không mở thêm kết nối RTSP xuống board.
Bộ đệm WebRTC yêu cầu 0 ms nhưng browser vẫn tự điều chỉnh theo mạng; số “đệm”
và “giải mã” là thống kê trình duyệt, **không phải độ trễ sensor–màn hình**.
Nếu không có frame sau 20 giây thì chuyển sang MJPEG; có thể chọn lại WebRTC.
Khi mất hình trên 10 giây sau khi đã phát, trình xem tự kết nối lại.

PyAV phục vụ snapshot/dataset chạy riêng với các tùy chọn FFmpeg ít đệm:
`rtsp_transport=tcp, fflags=nobuffer, flags=low_delay, probesize=32768,
analyzeduration=0, max_delay=0, reorder_queue_size=0`.
Tùy chọn decoder nằm ở `camera_worker()`; OpenCV chỉ xử lý/mã hóa ảnh, không mở luồng RTSP.
Không thay encoder, chất lượng ảnh hoặc bộ thu ToF trong thay đổi này.
Để hoàn nguyên cách xem, chọn MJPEG; lựa chọn thủ công được lưu trong trình duyệt.


## Ghép RGB–ToF theo timestamp trên V851S

Trang chính: chọn **RGB–ToF · cặp đồng bộ** tại ô camera. Ảnh và 64 giá trị ToF
được trả trong cùng một response `/api/sync/pair`; giao diện cập nhật từ cùng bản ghi.
Nội suy ToF trong chế độ này cũng lấy từ cùng cặp. Các lựa chọn WebRTC/MJPEG tiếp tục xem live độc lập. Nút **Lưu cặp dữ liệu** luôn
xuất cặp đã ghép trên clock mạch, kể cả đang xem WebRTC; ảnh PNG được lưu có thể khác
frame live vừa thấy. ZIP gồm `rgb.png` và `tof.json` với dữ liệu ToF và `synchronization`.

Luồng dữ liệu:

```
ToF → ready poll / đọc I2C → /run/tof-sync.json (3 mẫu gần nhất, ghi atomic trên RAM)
                                    ↓ camera chỉ đọc, không gọi I2C/ToF
Camera V4L2 → timestamp monotonic → H.264 + SEI user data → RTSP → PyAV
                                                               ↓
                                                 ghép nearest timestamp → cặp RGB/ToF
```

H.264 SEI UUID `LUMI_TOF_SYNC_V1` mang boot ID, camera epoch/frame ID, timestamp V4L2,
PTS encoder và các mẫu ToF. PyAV đọc metadata gắn với frame đã giải mã. Không ghép theo
thứ tự gói UDP hoặc thời gian nhận PC. Đã quan sát cờ timestamp MONOTONIC trên V851S;
chỉ ghép khi cờ hợp lệ và timestamp nằm trong 1 giây trước thời điểm dequeue.

Bộ ghép chờ mẫu ToF ở phía sau timestamp ảnh (tối đa 200 ms nhận trên PC), rồi lấy mẫu
gần nhất. Buffer giới hạn 16 ảnh; ToF giữ tối đa 1 giây lịch sử timestamp. Cặp lệch quá
ngưỡng bị loại; mất metadata/ToF không được thay bằng dữ liệu UART mới nhất.
RTSP reconnect/camera restart/reboot xóa lịch sử để không ghép chéo lần chạy.
Camera không có ToF vẫn phát RTSP; ToF không có camera vẫn phát UART.

Mặc định `SYNC_MAX_SKEW_MS=35` (giới hạn 1–100). Có thể đặt
`SYNC_CAMERA_OFFSET_US` và `SYNC_TOF_OFFSET_US` sau khi đo hiệu chỉnh thời gian,
giới hạn ±200000 us; mặc định 0. Không tự điều chỉnh offset để làm đẹp số lệch.
Xem số cặp đạt/loại, P95 và trạng thái tại `/api/sync/status`.

**Giới hạn:** camera hiện báo EOF/driver default; ToF dùng thời điểm hoàn tất poll
báo data-ready, kèm thời gian poll và đọc I2C. Chưa có timestamp chính xác giữa cửa sổ
phơi sáng camera và tích phân ToF; `hardware_synchronized=false`,
`exposure_and_integration_offset_calibrated=false` luôn được ghi vào dữ liệu.
35 ms là ngưỡng chấp nhận giữa các timestamp này, không phải cam kết hai cảm biến
đo cùng thời điểm trong 35 ms. Cần thử vật chuyển động để hiệu chỉnh; cần hiệu chuẩn
intrinsics/extrinsics/FoV riêng trước khi dùng DELTAR. SEI tăng băng thông RTSP một ít.


## Wi-Fi & theo dõi hệ thống

Mở **http://localhost:8525/system** (liên kết ở thanh điều hướng và trên trang chính).

- Lưu Wi-Fi WPA2 2,4 GHz, quét mạng, chọn SSID, kết nối lại mạng đã lưu, đọc lại trạng thái.
  Cần USB serial để gửi lệnh. Mật khẩu 8–63 ký tự ASCII; SSID tối đa 32 byte UTF-8.
  Cấu hình lưu trên mạch và sync trước khi kết nối. Mật khẩu không được trả qua API/log;
  frontend xóa ô mật khẩu sau khi gửi. Chưa hỗ trợ mạng mở hoặc WPA Enterprise.
- CPU tổng mạch (delta `/proc/stat`), RAM total/available/used, load average, nhiệt độ,
  CPU clock, uptime/boot ID, UDISK, RX/TX, lỗi/drop giao diện và tín hiệu Wi-Fi.
  CPU/RAM tiến trình camera hiển thị riêng; không nhầm với CPU/RAM toàn mạch.
- Ping PC→mạch và PC→gateway bằng ICMP. Loss/min/avg/max/jitter dùng tối đa 60 mẫu
  ping mạch gần nhất; cửa sổ reset khi IP đổi. Không phải tỷ lệ mất frame RTSP.
- Camera đọc qua UART ngay cả khi Wi-Fi hỏng; RTSP relay, decoder trên PC, ToF/UART
  và bộ ghép timestamp được hiển thị riêng. Các giá trị không hỗ trợ để “—”; mẫu cũ
  được đánh dấu. History giữ tối đa 120 mẫu; events giữ giới hạn trong RAM.
- Tải JSON chẩn đoán chứa mẫu hiện tại, biểu đồ gần đây và cảnh báo. Ngoài ra dịch vụ
  ghi summary mỗi khoảng 15 giây / khi trạng thái đổi vào
  `outputs/system-diagnostics.jsonl`, xoay vòng tối đa 4 file × 2 MiB.
  Không ghi mật khẩu hoặc PSK vào file này.

Nguồn telemetry là `gui/telemetry.py` trong bridge ToF, gọi tuần tự qua UART worker
hiện có, khoảng 5 giây/mẫu. Lệnh console chia ngắn để phù hợp shell mạch; tạm tắt
line echo trong nhóm đọc và khôi phục khi xong để giảm trộn echo với frame ToF.
Khi mở cổng, bridge ép đổi baud rồi đặt lại 115200 để khôi phục line coding của cầu USB nếu bị lỗi cache; chỉ thực hiện lúc mở cổng. Không mở thêm UART reader. Ping và cache diagnostics (`system_monitor.py`) chạy trên
PC, độc lập camera/ToF; khoảng 3 giây/mẫu, không tạo thêm reader RTSP.
Quét Wi-Fi có thể gây gián đoạn ngắn và trả kết quả sau khoảng 3 giây mà không sleep
trong worker UART. Không tự reboot hoặc tự thay Wi-Fi theo cảnh báo.

API: `/api/system` GET cache; `/api/system/wifi` GET/POST proxy đến bridge `/api/wifi`.
Bridge thêm `/api/telemetry` GET; USB/port theo API có sẵn `/api/ports`.
Mất USB vẫn xem được ping PC và trạng thái RTSP; telemetry UART sẽ hết hạn sau 15 giây.
History RAM reset khi restart web; file summary xoay vòng được giữ trên PC.


### UART command pacing correction (19/11/2026)

The bridge now waits a full 8 ms between 32-byte command chunks while continuing to
receive ToF. A select timeout alone was insufficient: receive-ready data could return
immediately and bypass the intended delay. This could overrun board console input
and leave configuration commands without their completion marker. A regression test
simulates continuously ready RX and checks actual minimum time between TX chunks.


## Hiệu chuẩn trong Không gian làm việc

Mở **http://localhost:8525/#calibration**. Đây là hiệu chuẩn từ mẫu thật của bộ đang lắp; không dùng thông số từ demo/NYU để thay cho thông số thiết bị.

- Tải bảng checkerboard SVG gợi ý 9×6 góc trong, ô 25 mm. In 100% trên giấy đủ rộng, gắn phẳng và đo lại ô; nhập kích thước thật vào form.
- Phiên camera: thu ít nhất 15 tư thế đa dạng, phủ ảnh, có nghiêng ngang/dọc. OpenCV tính intrinsics/distortion; tách 20% ảnh kiểm tra reprojection. Ngưỡng sàng lọc ban đầu train ≤1px và mỗi ảnh kiểm tra ≤1.5px.
- Bấm Áp dụng camera. Phiên ToF–camera cần ít nhất 25 tư thế mặt phẳng gắn bảng, phủ FoV ToF, nhiều góc và khoảng cách. Cần xác minh phép đo distance_mm là radial range trước khi dùng solver này. Chưa xác minh thì chỉ thu camera và dữ liệu, không xác nhận mô hình ToF.
- Solver ToF tối ưu gốc chung và tia hiệu dụng mỗi vùng trong hệ camera theo ràng buộc mặt phẳng `n·(origin + range*ray) + b = 0`; không áp FoV danh định thành kết quả. Giữ vùng có ít nhất 10 mẫu train và 3 mẫu kiểm tra, yêu cầu ≥16 vùng, đủ hạng và RMS kiểm tra ≤30mm. Vùng thiếu dữ liệu bị loại, không tự điền tia giả. Đây là mô hình tia hiệu dụng cho kiểm tra tâm vùng, không phải footprint đầy đủ cho DELTAR; vùng có đa target/rìa vật có thể không phù hợp mô hình.
- Các ngưỡng là cổng sàng lọc ban đầu của công cụ, chưa phải chứng nhận đo lường. Phải thử các mặt phẳng/vật với khoảng cách biết trước, ngoài tập thu mẫu, trước khi sử dụng sản phẩm. Sai số mặt phẳng không thay thế sai số depth tại mọi pixel.
- Phiên bản được lưu riêng, tải JSON được và có nút áp dụng lại bản cũ. Áp dụng camera sẽ bỏ liên kết ToF cũ; áp dụng rig yêu cầu đúng camera gốc. Thay độ phân giải sẽ đánh dấu không tương thích. Tháo lắp, thay crop/ống kính vẫn phải thu lại dù kích thước ảnh giữ nguyên (không thể tự phát hiện các thay đổi vật lý).
- Dữ liệu nằm ở `calibration_data/` trên PC: session hiện tại, ảnh mẫu, từng phiên bản, active.json. Tạo phiên mới không xóa ảnh hoặc kết quả cũ. Khi lưu cặp RGB–ToF, ZIP kèm các phiên bản đang chọn và cờ tương thích hình học.
- Trang xem trước nhận dạng bảng và, khi rig tương thích đã áp dụng, chiếu các tâm vùng ToF lên RGB theo khoảng cách hiện tại. Không ép ToF phủ toàn ảnh; không tự chạy DELTAR bằng các tâm này.

Đã kiểm tra hai nguồn hiện tại ngày 19/11/2026: có cặp đồng bộ, ảnh 640×480; lần kiểm tra không phát hiện bảng gợi ý 9×6. Báo cáo `calibration_data/preflight.json` lưu trạng thái và timestamp. Chưa xác nhận kích thước bảng thật, chưa thu đủ tư thế, nên **chưa tính hoặc áp dụng hiệu chuẩn vật lý của hệ thống**.

Kiểm thử: `python3 -m unittest discover -p 'test_*.py' -v`. Các bài kiểm tra solver dùng hình học tổng hợp có thông số biết trước, không thay thế kiểm tra thực địa.


## Thiết bị xử lý và xác minh CUDA (19/11/2026)

- V851S: đo ToF, thu camera CSI/ISP, mã hóa H.264 và gửi RTSP/metadata.
- PC: web/API, MediaMTX relay, giải mã RTSP để ghép cặp, thu/lưu dữ liệu, OpenCV/SciPy hiệu chuẩn. Các phần hiệu chuẩn hiện chạy CPU.
- DELTAR runner: bắt buộc GPU CUDA, mặc định `cuda:0`. Nếu CUDA không khả dụng, GPU không tồn tại hoặc cấu hình CPU, runner dừng với lỗi rõ ràng, không fallback CPU. Chuẩn bị đầu vào và ghi ảnh vẫn ở CPU; forward của mạng chạy GPU.
- Đã suy luận thành công một mẫu từ `deltar/demo.zip` bằng `deltar/nyu.pt` trên **NVIDIA GeForce RTX 3060**, PyTorch **2.4.0+cu121**. Metadata tại `outputs/cuda-verification/runtime.json`; depth PNG uint16, NPY mét và preview nằm cùng thư mục. Đây là dữ liệu demo, không phải hiệu chuẩn hay depth của camera hiện tại.
- Runtime JSON ghi device thật của đầu ra, GPU, thời gian CUDA và peak allocated VRAM. Phép đo một lần chưa warmup không đại diện FPS ổn định, không phải latency toàn pipeline.
- Runner chưa được gọi liên tục từ web; trạng thái web DELTAR vẫn chưa sẵn sàng cho đầu vào thật cho đến khi có phân bố và footprint đã hiệu chuẩn.

Chạy lại kiểm chứng (file NPZ đã chuyển từ demo):

```bash
DELTAR_INPUT=outputs/cuda-verification/demo_input.npz DELTAR_OUTPUT=outputs/cuda-verification python3 run_deltar.py
```


## Git repository and complete source snapshot

Repository: https://github.com/laithehoangbk/Depth_DELTAR

```bash
git lfs install
git clone https://github.com/laithehoangbk/Depth_DELTAR.git
cd Depth_DELTAR
git lfs pull
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Install a CUDA-enabled PyTorch/torchvision build appropriate for the NVIDIA driver, plus `timm`, `einops`, `tqdm` for DELTAR. The main requirements file covers the web/calibration services. DELTAR refuses to run inference on CPU.

Included: web/UI, API, synchronizer, calibration/version management, telemetry, CUDA inference runner, tests, original DELTAR source with local encoder-loading changes, author-provided `nyu.pt`, demo/calibration/ZJUL5 archives and visualization script. Model and archives use **Git LFS** (about 1.3 GiB total); LFS storage/bandwidth restrictions of the host apply. `deltar/ASSETS.json` records sizes and SHA256 checksums.

Board-side camera/ToF source and PC bridges are in `components/`; read `components/README.md` for layout, dependencies and bridge startup. Third-party licenses remain with their sources. The Allwinner SDK/toolchain and firmware vendor libraries must be supplied separately. Local runtime logs, captures, measured calibration sessions, generated outputs, Python caches and environment secrets are not tracked. The web remains stopped until explicitly started with `python3 server.py`.
