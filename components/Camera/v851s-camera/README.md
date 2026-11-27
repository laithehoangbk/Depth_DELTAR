# Camera capture độc lập cho Yuzukilizard V851S

Chương trình C lấy ảnh trực tiếp từ camera CSI qua V4L2, chạy ISP của Tina
để điều khiển phơi sáng/cân bằng trắng. Không phụ thuộc Rust hoặc `lumi-camera-legacy`. Có thêm luồng H.264/RTSP
và giao diện WebRTC trên PC; đã tích hợp YOLOv8s UINT8 trên NPU.

Mạch đang kiểm tra nhận sensor `gc2053_mipi` trong sysfs (GC2053 MIPI).

## Các file

- `camera_capture.c`: khởi tạo camera, MMAP 3 buffer, lấy frame, trả buffer,
  lưu snapshot NV21 và RGB PPM, đóng camera/ISP khi xong hoặc SIGINT/SIGTERM.
- `build.sh`: cross-compile bằng SDK Tina đang dùng cho mạch này.
- `build/camera_capture`: binary ARMv7, musl hard-float.
- `uart_file.c`, `build/uart_file`: hỗ trợ chuyển file qua UART cho firmware
  không có applet base64/gzip.
- `board_camera.py`, `run_board.sh`: kiểm tra, chuyển binary, chụp và lấy ảnh
  qua UART 115200-8-N-1.
- `captures/`: ảnh lấy về PC; `logs/`: log chạy trên mạch.

## Build trên PC

Từ thư mục V851S:

```bash
bash Camera/v851s-camera/build.sh
```

SDK mặc định là `Firmware/sdk-storage/environment/rootfs/root/tina-v853-docker`.
Có thể đổi `SDK_ROOT`, `TOOLCHAIN_BIN`, `STAGING_DIR` qua biến môi trường.
Header và thư viện ISP phải thuộc SDK tương thích firmware trên mạch.
Binary dùng `/lib/ld-musl-armhf.so.1`, `libglog.so.0.3.5`,
`libstdc++.so.6`, `libc.so`; helper UART cần thêm `libz.so.1`.

## Chạy qua UART từ PC

```bash
CAMERA_PORT=/dev/ttyACM1 CAMERA_ACTION=inspect bash Camera/v851s-camera/run_board.sh
CAMERA_PORT=/dev/ttyACM1 CAMERA_ACTION=upload bash Camera/v851s-camera/run_board.sh
CAMERA_PORT=/dev/ttyACM1 CAMERA_ACTION=capture bash Camera/v851s-camera/run_board.sh
```

Nếu chỉ cần lấy lại ảnh đã chụp trong `/tmp`, không chụp mới:

```bash
CAMERA_PORT=/dev/ttyACM1 CAMERA_ACTION=download bash Camera/v851s-camera/run_board.sh
```

Ảnh được nén gzip, chuyển base64 theo khối nhỏ, kiểm tra CRC gzip và MD5
ảnh sau giải nén. UART 115200 mất khoảng một vài phút tùy nội dung ảnh.

Script dùng image Docker `lumi-cuvslam:17.0.1` có sẵn. Cổng UART cần đang ở
shell root Tina. Đổi `CAMERA_PORT` khi tên cổng thay đổi; đóng terminal serial
khác trước khi chạy. Mỗi thao tác tạm dừng cầu nối Docker `v851s-tof-web`
nếu đang chạy, tạm ngưng tiến trình đọc ToF để UART không xen dữ liệu, rồi
khôi phục. Không sửa firmware hoặc cấu hình tự khởi động.

Thao tác capture tạm ngưng supervisor KidCam, dừng ứng dụng KidCam để giải
phóng camera, chạy chụp, sau đó tiếp tục supervisor để khởi động lại KidCam.
Đây là helper dành cho firmware có `/run/kidcam-supervisor.pid` và
`/run/kidcam-app.pid`. Nếu firmware khác, dừng đúng dịch vụ giữ camera rồi
chạy binary trực tiếp. Nếu cáp bị rút giữa lúc chụp, cần khôi phục các tiến
trình đã tạm ngưng bằng UART sau khi nối lại.

Lệnh khôi phục nếu kết nối bị ngắt giữa chừng:

```sh
kill -CONT $(cat /run/kidcam-supervisor.pid)
kill -CONT $(pidof check_tof_v851s)
```

File trên mạch được đặt trong RAM:

```text
/tmp/camera_capture
/tmp/uart_file
/tmp/camera-frame.nv21
/tmp/camera-frame.ppm
/tmp/camera-capture.log
```

Sau capture thành công, ảnh được lấy về `captures/camera-frame.ppm` và
`captures/camera-frame.nv21`. Chuyển file kiểm tra MD5 ở cả hai đầu để phát
hiện lỗi truyền; đây không phải cơ chế xác thực bảo mật.

## Chạy trực tiếp trên mạch

Đảm bảo không có ứng dụng khác giữ camera. Ví dụ firmware KidCam:

```sh
/etc/init.d/S99kidcam stop
/tmp/camera_capture
/etc/init.d/S99kidcam start
```

Mặc định: `/dev/video0`, NV21M 640×480, yêu cầu 15 FPS, bỏ 20 frame đầu
cho ISP ổn định, nhận 60 frame rồi lưu frame cuối và thoát. FPS báo trong
log là tốc độ nhận frame sau warmup, không bao gồm thời gian lưu ảnh,
truyền UART hoặc inference.

Đổi cấu hình bằng biến môi trường trên mạch:

```sh
CAMERA_WIDTH=320 CAMERA_HEIGHT=320 CAMERA_FRAMES=30 CAMERA_OUTPUT=/tmp/test /tmp/camera_capture
```

| Biến | Mặc định | Giới hạn |
|---|---|---|
| `CAMERA_DEVICE` | `/dev/video0` | Camera CSI V4L2 multiplanar, ISP0 |
| `CAMERA_WIDTH` | 640 | 32–640, số chẵn |
| `CAMERA_HEIGHT` | 480 | 32–480, số chẵn |
| `CAMERA_FPS` | 15 | 1–30, phụ thuộc sensor/driver |
| `CAMERA_FRAMES` | 60 | 2–1000000 |
| `CAMERA_WARMUP` | 20 | 0–300 |
| `CAMERA_OUTPUT` | `/tmp/camera-frame` | Tiền tố file; thư mục phải tồn tại |

Đây là ảnh YUV sau ISP, không phải Bayer RAW. Khi lưu NV21, chương trình
bỏ padding từng dòng; kích thước file là `width × height × 3 / 2`.
PPM dùng chuyển đổi BT.601: limited range khi driver trả SMPTE170M,
full range khi driver trả JPEG. Tên JPEG ở đây là colorspace của frame YUV,
không có nghĩa camera trả ảnh JPEG nén.
Các kích thước được driver đổi khác sẽ báo lỗi thay vì lưu ảnh sai định dạng.

Mở PPM trên PC hoặc đổi sang PNG:

```bash
python3 - <<'PY'
from PIL import Image
Image.open('Camera/v851s-camera/captures/camera-frame.ppm').save('Camera/v851s-camera/captures/camera-frame.png')
PY
```

Chương trình chỉ chụp hữu hạn, chưa cài làm dịch vụ tự chạy sau reboot.
Binary trong `/tmp` mất sau khi reboot.

## Kết quả kiểm tra trên mạch — 11/11/2026

- Firmware Linux 4.9.191, sensor `gc2053_mipi`, ISP600.
- Nhận ảnh NV21M 640×480, stride Y/VU đều 640, colorspace JPEG (full range).
- Bỏ 20 frame đầu, đo 60 frame: 2,968 giây giữa frame đầu/cuối, **19,88 FPS**.
- Mặc dù yêu cầu 15 FPS, driver/sensor chọn profile 1920×1088 20 FPS rồi
  scale xuống 640×480. Không coi `CAMERA_FPS` là tốc độ được đảm bảo.
- Lưu NV21, PPM và đóng camera/ISP thành công, mã thoát 0.
- Đã lấy ảnh về PC: PPM 921.615 byte, NV21 460.800 byte, MD5 khớp với
  file trên mạch. Đã mở kiểm tra ảnh thực thấy trần nhà/đèn, có nội dung hợp lệ.
- Ảnh xem ngay: `captures/camera-frame.png` (640×480 RGB).
- Đã kiểm tra KidCam supervisor và ứng dụng khởi động lại sau phép thử.
- Log đầy đủ: `logs/board-capture.log`.

SDK ISP vẫn phát cảnh báo `VIDIOC_VIN_ISP_GET_INFO error`, thiếu SD card và
không đọc được nhiệt độ sensor. Lần thử vẫn nhận và lưu frame; chưa thể
coi đây là kết quả chứng nhận toàn bộ chức năng ISP hoặc kiểm thử chạy lâu.
Không sửa hay che các cảnh báo từ thư viện vendor.

SHA256 binary `build/camera_capture` đã chạy trên mạch:

```text
e6b7182996230ca9670384a1e118525e2c9e5591ae70c35e4491241c54bd9349
```

Kiểm tra trên PC: build C với `-Wall -Wextra -Werror`, cú pháp shell/Python,
helper UART chuyển dữ liệu nhị phân hai chiều và từ chối gzip lỗi CRC,
ghi NV21 bỏ padding, chuyển mức đen/trắng sang RGB: đạt.

## H.264 / RTSP và web

Luồng dữ liệu hiện tại:

```text
GC2053 MIPI → V4L2/ISP → Cedar VE H.264 → RTSP TCP trên V851S
                                            ↓ Wi-Fi
                         MediaMTX trên PC → WebRTC → localhost:8515
VL53L8CX → I2C-2 → check_tof_v851s → UART USB → bản đồ độ sâu
```

`camera_rtsp.cpp` mã hóa bằng phần cứng: Baseline, không B-frame, 640×480,
15 FPS, CBR mục tiêu 800 kbit/s, GOP 15. Sensor hiện xuất khoảng 20 FPS;
chương trình chọn frame theo timestamp để đầu ra đạt 15 FPS. Không đổi
độ phân giải/tốc độ ToF và không chạy inference trong pipeline này.

SDK cần các chỉnh sửa tương thích được thực hiện **trong thư mục build**:

- Biên dịch lại `CdcIonUtil.c` với IOMMU cho heap ION của firmware hiện tại.
- Biên dịch lại `MediaStream.cpp`, bỏ kênh AAC và bộ đệm audio không dùng.
- Lưu SPS/PPS trước khi nhận DESCRIBE; sửa đơn vị bitrate SDP thành 800 kbps.
- Lấy IP trực tiếp từ `wlan0`, tránh phép tìm IP multicast/DNS gây chặn 5 giây.
- Giới hạn hàng đợi NAL, bỏ dữ liệu cũ khi đầy để kết nối chậm không chặn camera.

Không sửa nguồn SDK/legacy tại chỗ. `build.sh` kiểm tra đoạn nguồn cần vá
trước khi tạo file. Thư viện Cedar/ISP/TinyServer là thành phần vendor, cần
SDK và firmware tương thích. VBV 512 KiB, ngưỡng frame 128 KiB.
`patch_rtsp.py` tạo các đơn vị nguồn đã sửa để link trước thư viện vendor.

Bật cầu nối trên PC:

```bash
bash Camera/v851s-camera/bridge/start.sh
```

Docker `v851s-camera-bridge` dùng MediaMTX 1.21.3 được ghim digest,
`restart unless-stopped`; không chuyển mã video trên PC. Dịch vụ web
`v851s-tof-web` hiện có cũng chạy nền. Các cổng cầu nối chỉ lắng nghe
localhost. Trình duyệt cần hỗ trợ H.264/WebRTC.

Web thay ô “Độ nổi 3D” bằng camera, có nút kết nối lại, phát hiện hình đứng,
tốc độ hiển thị thực tế và trạng thái encoder. Cấu hình Wi-Fi nằm trong mục
“Wi-Fi V851S”: USB phải kết nối, mạng 2,4 GHz WPA2, mật khẩu 8–63 ký tự
ASCII. SSID gửi dưới dạng hex, mật khẩu được dẫn xuất thành PSK trước khi
gửi qua console; HTTP API/log không trả mật khẩu/PSK. PSK vẫn là thông tin
bí mật và chỉ lưu trong cấu hình root trên mạch (quyền 0600).

IP có thể đổi sau boot; luồng giám sát nền cập nhật nguồn MediaMTX theo IP
đọc qua UART, kể cả khi không mở trình duyệt và sau khi bridge restart. Cổng USB được tự dò bằng USB ID; vẫn có lựa chọn thủ công.

## Dịch vụ trên mạch

Các thành phần đã cài:

```text
/usr/bin/camera_rtsp
/usr/lib/camera-rtsp/supervise
/etc/init.d/S99camerartsp
/etc/camera-rtsp.enabled
/etc/camera-rtsp/kidcam.init       # bản init KidCam gốc để khôi phục
/run/camera-rtsp.json              # thông số, cập nhật mỗi 5 giây
/run/camera-rtsp-service.log       # mã thoát gần nhất nếu ứng dụng lỗi
```

Dịch vụ mới giữ quyền sử dụng camera. Init KidCam được thêm điều kiện bỏ
qua khi có `/etc/camera-rtsp.enabled`; LCD KidCam không chạy đồng thời.
Supervisor khởi động lại ứng dụng sau 5 giây khi tiến trình thoát. Output
vendor ISP được chuyển vào `/dev/null` để cảnh báo theo frame không làm
đầy RAM; thông số và mã thoát nằm ở các file `/run` có kích thước giới hạn.
Supervisor không thể phục hồi khi kernel mất phản hồi.

Lệnh trên mạch:

```sh
/etc/init.d/S99camerartsp status
/etc/init.d/S99camerartsp stop
/etc/init.d/S99camerartsp start
/etc/init.d/S99camerartsp restart
cat /run/camera-rtsp.json
```

`service/install.sh` dùng trên mạch, cùng thư mục với binary và các file
`supervise`, `S99camerartsp`. Chỉ cài sau khi kiểm tra checksum file truyền.
Không cần nạp lại firmware. Script chưa được thiết kế để cài trên board
khác hoặc firmware không có init KidCam này.

Khôi phục KidCam bằng nội dung `service/rollback.sh`:

```sh
/etc/init.d/S99camerartsp stop
rm -f /etc/camera-rtsp.enabled
cp /etc/camera-rtsp/kidcam.init /etc/init.d/S99kidcam
chmod 755 /etc/init.d/S99kidcam
/etc/init.d/S99kidcam start
```

Không chạy hai chương trình cùng giữ `/dev/video0`. Helper chụp ảnh hiện
nhận biết dịch vụ RTSP để tạm dừng/khôi phục khi chụp snapshot.

## Kiểm tra và giới hạn hiện tại

### Bản sửa tách đường truyền và giảm trễ (11/11/2026)

- ToF: I²C → `check_tof_v851s` → USB/UART → SSE → bản đồ độ sâu.
- Camera: CSI → H.264 → RTSP qua Wi-Fi → MediaMTX → WebRTC → video.
- Binary camera mới gửi bản tin trạng thái UDP broadcast cổng 8516 mỗi 5 giây.
  PC nhận IP từ địa chỉ nguồn của bản tin và lưu IP cuối ở
  `/logs/camera-source.json`; mất ToF hoặc USB không dừng camera.
  UART chỉ còn là cách tìm IP dự phòng cho binary camera cũ.
- Không đọc trạng thái encoder qua UART nữa. Chu kỳ kiểm tra Wi-Fi qua UART
  giảm từ 8 xuống 30 giây; quét danh sách mạng chỉ khi người dùng yêu cầu.
- Hàng đợi nguồn RTSP giới hạn 250 ms theo PTS và 256 KiB bộ nhớ. Khi quá
  giới hạn sẽ bỏ dữ liệu cũ, chờ IDR và giữ SPS/PPS để khôi phục giải mã.
  GOP đổi từ 15 xuống 8 frame (khoảng 533 ms ở 15 FPS).
  RTP giới hạn 1.200 byte/gói để chuẩn bị thử UDP không phân mảnh IP;
  transport đang triển khai vẫn là TCP, chưa tự chuyển sang UDP khi chưa đo.
- Trình duyệt yêu cầu jitter buffer 50 ms khi API được hỗ trợ, hiển thị
  độ trễ bộ đệm đo từ WebRTC stats và kết nối lại nếu không có hình 5 giây
  (giới hạn mỗi 12 giây) hoặc đệm đo được >400 ms trong 3 lần đo liên tiếp.
  Số đo bộ đệm này **không phải** tổng độ trễ từ cảm biến đến màn hình.

Build ARM và 8 kiểm tra hồi quy trên PC đã qua; kiểm tra hàng đợi với
ASAN/UBSAN qua 100.000 NAL và tình huống bỏ frame/chờ IDR. Binary mới
đã cài ngày 11/11/2026, MD5 `c0eeff3c6f0f2cf50055f6fae8688d45`.
Heartbeat Wi-Fi hoạt động, encoder 14,97 FPS và ToF khoảng 15,14 Hz trong
đoạn đo đầu. Tuy nhiên mạch lại mất cả UART/Wi-Fi khoảng 09:07:30 UTC,
trước khi phép thử ngắt riêng dịch vụ bắt đầu, nên **chưa đạt ổn định** và
chưa xác nhận độc lập trên phần cứng. Log tại `logs/isolation-update.log`,
`logs/independence-result.json` và log board. Các số đo board ở phần dưới
thuộc bản trước sửa này.

Chẩn đoán SDIO tạm thời: `CAMERA_SDIO_CLOCK=25000000 bash
Camera/v851s-camera/run_observation.sh` thu UART từ boot, đặt clock qua
debugfs, xác nhận giá trị đọc lại rồi mới cho RTSP kết nối sau 60 giây.
Log `logs/sdio25-uart.log` và `logs/sdio25-observation.log`. Clock này không
ghi vào firmware và mất sau reboot; đây là phép kiểm tra giả thuyết dựa trên
lỗi CRC SDIO đã ghi nhận, chưa là bản sửa được xác nhận.

Kết quả thử 25 MHz: không khắc phục. UART ghi nhận I²C2 không gửi được START
ở khoảng giây 76–77 sau boot, địa chỉ ToF `0x29` báo Remote I/O error,
sau đó nhiều giao dịch lỗi liên tiếp, rồi mất phản hồi. Decoder cũng ghi nhận
frame H.264 lỗi và stream ngừng sau khoảng 19 giây nhận. Chưa chứng minh
được lỗi bus ToF là nguyên nhân ban đầu hay hậu quả của lỗi phần cứng khác.
Không cài hạ clock SDIO vào init.

Đã sửa `VL53L8CX_TOF/check_tof/v851s/main.c`: chốt lỗi sau giao dịch I²C
thất bại đầu tiên, không gửi các giao dịch ULD tiếp theo cho tới lần restart;
không gọi stop-ranging khi bus đã lỗi; retry backoff 2–30 giây. Read buffer
được xóa trước khi đọc để tránh dùng dữ liệu cũ khi giao dịch thất bại.
Kiểm tra fault injection tại `v851s/tests/test_bus_fault.c` qua ASAN/UBSAN:
1.000 lần gọi tiếp theo không phát sinh thêm ioctl, sau reset latch giao dịch
bình thường được khôi phục. Đây là sửa cơ chế xử lý lỗi, chưa khẳng định
đã chữa nguyên nhân làm bus I²C mất giao tiếp.

Hai chương trình và init service riêng nhau; lỗi ứng dụng/kết nối được xử lý
riêng. Chúng vẫn dùng chung kernel, RAM và nguồn điện của V851S. Nếu kernel
hoặc phần cứng treo toàn bộ, không thể bảo đảm một luồng vẫn chạy chỉ bằng
cách tách process. Log CRC SDIO và `miss interrupt!` là manh mối cần kiểm tra,
chưa là kết luận nguyên nhân. Cần thử lần lượt: ngắt RTSP, ngắt ToF, ngắt
USB, khôi phục từng đường, rồi chạy liên tục ít nhất 30 phút và đo độ trễ
bằng camera nhìn đồng hồ trên PC để đối chiếu thời gian trên ảnh.

Cập nhật binary qua helper (khi board đã phản hồi UART/Wi-Fi): mở HTTP
tạm thời chỉ chia sẻ thư mục `build`, rồi chạy `CAMERA_ACTION=update bash
Camera/v851s-camera/run_board.sh`. Đặt `CAMERA_UPDATE_URL` theo IP PC, ví dụ
`http://10.10.60.13:8520/camera_rtsp`. Helper kiểm tra MD5, giữ binary cũ ở
`/usr/bin/camera_rtsp.previous`, staging trên cùng filesystem rồi đổi tên,
chỉ stop/start dịch vụ camera. Chương trình ToF trên board không bị tạm dừng
trong thao tác cập nhật này; web PC tạm dừng khi helper chiếm UART.

Đã kiểm tra trên board thật: RTSP H.264 Baseline 640×480 15/1; giải mã ảnh
ở `captures/rtsp-frame.png`; WebRTC trên Chrome hiển thị khoảng 14,9 FPS.
Đã xác nhận dịch vụ camera tự khởi động sau reset và Wi-Fi tự kết nối với
cấu hình đã lưu. Encoder đo khoảng 14,99 FPS; CPU ứng dụng khoảng
11–16%, RSS khoảng 4,5–6,1 MB trong các đoạn đo ban đầu. Đây là số đo
ngắn hạn, chưa phải kết quả nghiệm thu chạy lâu.

Các lần thử trước khi sửa lớp RTSP bị ngắt sớm; đã gặp mất kết nối Wi-Fi
và UART không phản hồi. Tắt power save không khắc phục nên không áp dụng
thay đổi đó khi boot. Có ghi nhận một lỗi CRC SDIO khi tải binary; chưa đủ
bằng chứng để quy mọi lần mất phản hồi về cùng một nguyên nhân.

Sau các sửa RTSP: DESCRIBE đo 32,7 ms, SDP chứa đúng SPS/PPS và bitrate;
đã kiểm tra restart bridge, stop/start camera và reboot mềm V851S thành công.
Phép thử 30 phút sau sửa **không đạt**: nhận khoảng 3 phút 57 giây video
(3.551 frame), sau đó mất cả Wi-Fi và dữ liệu UART. Log trước lỗi có
`[BH_WRN] miss interrupt!` từ driver Wi-Fi; chưa xác định nguyên nhân cuối.
Kết quả ở `logs/soak-30min.log` và `logs/soak-health.jsonl`.
Các log cũ được giữ để đối chiếu, không dùng chúng làm kết quả bản cuối.

`build_iw.sh` tạo công cụ chẩn đoán `iw` từ source OpenWrt có sẵn trong
SDK, giữ source/license trong `build/iw-5.9-8fab0c9e`. Không tự đổi tham số
Wi-Fi khi boot. `isolate_board.py` là phép thử tạm ngắt Wi-Fi 100 giây,
sau đó bật lại; không dùng như dịch vụ sản phẩm.

Kiểm tra hồi quy trên PC:

```bash
python3 -m unittest discover -s VL53L8CX_TOF/check_tof/gui -p test_controls.py -v
```

`monitor_soak.py` ghi trạng thái camera/ToF mỗi 10 giây trong 30 phút vào
`logs/soak-health.jsonl`; cần chạy cùng một trình đọc RTSP để đo truyền
video, ví dụ ffmpeg. Không coi chỉ số encoder là FPS nhận được trên web.
## YOLOv8s trên NPU

Đã triển khai camera letterbox 320×320, model UINT8 `.nb`, box người với
score ≥ 0.25 và benchmark từng bước. Xem cấu hình, kết quả thực trên board,
log và cách bật/tắt tại [NPU_BENCHMARK.md](NPU_BENCHMARK.md).

Bản tối ưu hiện dùng NEON: preprocessing camera giảm từ 63.03 xuống
9.67 ms/ảnh. Đã thử thêm G2D resize + NEON, đo 5.83 ms/ảnh nhưng khác
output tham chiếu. Xem [PREPROCESS_OPTIMIZATION.md](PREPROCESS_OPTIMIZATION.md)
để so sánh số nguyên/NEON/G2D, chọn backend và xem log kiểm chứng.


## Detect biển báo 640×640

Đã thêm lựa chọn **Detect biển báo · YOLO 640×640** trên giao diện và nạp
model UINT8 lên NPU. Letterbox căn giữa, padding 114, score 0.25; có thể
chuyển lại detect người. Xem [SIGN_DEPLOYMENT.md](SIGN_DEPLOYMENT.md) cho
cấu hình, kết quả đối chiếu output thật và benchmark camera từng bước.

## Chỉ xem camera, không chạy model

Trên web `http://localhost:8515/`, chọn **Chế độ camera V851S → Chỉ xem camera · không chạy AI → Áp dụng**.
Chế độ `stream` dùng capture/ISP → H.264 → RTSP/WebRTC, cấu hình mặc định
640×480, mục tiêu 15 FPS. Độ phân giải thực được báo trên video web và có thể
kiểm tra bằng FFprobe, không phải kích thước CSS của khung hiển thị.

Lựa chọn lưu ở `/etc/camera-rtsp.detector`, ghi atomic và `sync`, được dùng lại
sau reboot. Camera phát hiện thay đổi và thoát qua cleanup; supervisor khởi
động tiến trình mới sau khoảng chờ hiện có. Web tự kết nối lại. ToF dùng service
riêng, thao tác đổi chế độ camera không restart ToF.

Ở `stream`, không kiểm tra file model, không gọi mở model/VIPLite, không chạy
preprocessing AI, inference hoặc vẽ box/lane. Trạng thái có `mode=stream`,
`enabled=false`, `phase=disabled`, `preprocessing=none`, kích thước input AI
bằng 0. Vẫn có xử lý ISP và encoder phần cứng để tạo video.

Chọn lại model và bấm Áp dụng để bật AI; API kiểm tra model và bảo đảm flag
`/etc/camera-rtsp.npu-enabled` tồn tại trước khi cập nhật lựa chọn. Chọn stream
không xóa flag này nên có thể đổi lại từ web. Bộ file `pinet-deploy` phải mang
cùng binary camera mới, tránh cơ chế chọn PiNet nạp lại binary không có stream.

Kiểm tra hồi quy:

```bash
python3 -m unittest discover -s VL53L8CX_TOF/check_tof/gui -p test_controls.py -v
bash Camera/v851s-camera/build.sh
```


## Cấu hình encoder từ Lumi Depth Studio

Trang `http://localhost:8525/camera` điều chỉnh encoder thật trên board. Xem
[kiểm thử encoder](ENCODING_CONFIG_TEST_2026-11-18.md) và
[hướng dẫn web](../../Depth_DELTAR/README.md).

Supervisor chỉ đọc whitelist KEY=value từ `/etc/camera-rtsp.conf`, không chạy shell
trong file cấu hình. Các khóa: `CAMERA_WIDTH`, `CAMERA_HEIGHT`, `CAMERA_FPS`,
`CAMERA_BITRATE_KBPS`, `CAMERA_GOP`, `CAMERA_PROFILE`, `CAMERA_RC_MODE`,
`CAMERA_QP_MIN`, `CAMERA_QP_MAX`, `CAMERA_QP_INIT`, `CAMERA_VBR_QUALITY`,
`CAMERA_CONFIG_ID`. Giới hạn nằm trong `encoding_config.h`; width/height của
stream giới hạn 320×240, 640×480, 1280×720 tại API. AI giữ kích thước riêng.

File `.previous` giữ cấu hình trước; `.pending` ghi revision đang kiểm tra;
`/run/camera-rtsp.apply-live` phân biệt lần áp dụng cùng boot. Pending còn lại sau
reboot hoặc camera không phát được sẽ rollback. Cờ lỗi là
`/run/camera-rtsp.encoding-error`. Camera ghi trạng thái encoding/revision/rollback
vào `/run/camera-rtsp.json` và beacon UDP. Thay đổi file cấu hình làm camera thoát
qua cleanup rồi supervisor chạy lại; dịch vụ ToF độc lập.

720p đã chạy ở chế độ không AI, H.264 level 3.1. Không mở tùy chọn 1080p chưa thử.
Mức QP cấu hình là tham số rate-control; QP từng macroblock có thể khác giới hạn này.


## Metadata đồng bộ RGB–ToF (18/11/2026)

`sync_metadata.h` chèn SEI user_data_unregistered vào mỗi frame H.264 với UUID
`LUMI_TOF_SYNC_V1` (16 byte). Nội dung JSON: schema v1, boot ID, camera epoch,
frame ID, V4L2 timestamp/flags, PTS encoder và snapshot tối đa 3 mẫu ToF.
Camera chỉ đọc `/run/tof-sync.json` từ driver ToF, không giữ I2C hoặc chờ sensor.
Driver ToF ghi file atomic trên RAM; không ghi flash mỗi frame.

`clock_ok` yêu cầu cờ V4L2 MONOTONIC, timestamp không ở tương lai và cách thời điểm
xử lý dưới 1 giây. Nếu V4L2 trả 0 và chương trình phải dùng thời gian nhận thay thế,
cờ xác minh bị xóa để backend từ chối ghép cặp. SEI dùng RBSP escaping chuẩn H.264;
RTSP relay giữ metadata và PyAV đọc lại từ side data của từng decoded frame.
Các binary trong hai bundle PiNet cũng đã cập nhật để không mất tính năng khi đổi mode.

Xem cách ghép/lưu cặp và giới hạn timestamp/phơi sáng tại
[Depth_DELTAR](../../Depth_DELTAR/README.md), báo cáo
[kiểm thử đồng bộ](SYNC_TEST_2026-11-18.md).
