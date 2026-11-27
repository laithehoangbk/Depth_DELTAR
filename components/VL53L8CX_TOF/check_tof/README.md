# Check ToF trên Yuzukilizard V851S

Đã chuyển phần chạy ESP32-C6 thành chương trình C chạy trên Linux ARM của V851S.
Giữ giao diện 2D/3D của dự án gốc. Đọc VL53L8CX ở **8×8, cấu hình 15 Hz**;
web hiển thị dữ liệu thật qua serial, không dùng dữ liệu mô phỏng.

```
VL53L8CX → I2C2 (400 kHz) → V851S /usr/bin/check_tof_v851s
          → UART 115200 → Python bridge trên PC → http://localhost:8515
```

Web server chạy trên PC; chương trình I2C và ST ULD chạy trên V851S.
Không cần nạp lại firmware Linux. PC cần giữ kết nối USB và Docker chạy.
Đóng GTKTerm/serial monitor khi sử dụng web.

## Nguồn và phần đã chuyển

- Source gốc: https://github.com/DangTinhPat/check_tof
- Commit gốc: `f0da8c5b88ba67d02e2035409db4fd7adc053250`.
- `v851s/main.c`: Linux I2C_RDWR, địa chỉ 7-bit 0x29, register 16-bit,
  truyền firmware sensor theo khối 128 byte; continuous 8×8 @ 15 Hz,
  sharpener 20%, target gần nhất; status 5/9 được giữ, giá trị 0 là invalid.
- `v851s/vendor`: ST ULD 1.3.0 đã thử với sensor trên mạch này;
  xem `vendor/SOURCE.md` và `vendor/LICENSE`. Repo gốc không chứa thư viện
  ESP-IDF được README nhắc tới, nên dùng bản ULD Linux đã xác minh từ bước trước.
- Chỉ bật khoảng cách, trạng thái và số target để giảm lưu lượng I2C.
- Đọc lại resolution/frequency từ sensor trước khi start, từ chối cấu hình sai.
- Chạy liên tục, tự thử lại khi khởi tạo lỗi hoặc không có frame trong 1 giây.
  Không thể power-cycle sensor bằng phần mềm vì LPn nối cứng nguồn.
- `gui/server.py`: serial Linux 115200, chỉ nhận frame từ dịch vụ trên mạch;
  HTTP/SSE, chỉ nhận frame từ dịch vụ trên mạch. Không dùng reset RTS của ESP32.
- `gui/index.html`: giữ bản đồ độ sâu, cột 3D, chụp nền, làm mượt, đảo hướng;
  thêm tốc độ đo trên chip và tốc độ nhận tại PC.
- Mã ESP-IDF cũ vẫn ở `examples/`; tài liệu cũ: `README_ESP32.md`.

## Đấu dây đã dùng

| VL53L8CX module có chuyển mức TXS0108E | Yuzukilizard |
| --- | --- |
| VIN và LPn | H2 chân 3: 3,3 V |
| GND | H2 chân 1: GND |
| SCL/CLK | H1 chân 4: PH11 |
| SDA/MOSI | H1 chân 5: PH12 |
| SPI_I2C_N, NCS | GND |
| MISO, INT | Không nối |

Bus `/dev/i2c-2`. Module thực tế đã probe ID `f0/0c` và đọc khoảng cách thành công.
Áp dụng cho module có chuyển mức, không nối chip VL53L8CX logic 1,8 V trực tiếp
vào I2C 3,3 V. Giữ nguyên các dây đã chạy ở bước kiểm tra trước.

## Build và chép lại

Chạy từ thư mục `VL53L8CX_TOF`:

```bash
bash check_tof/v851s/build.sh

docker run --rm --user 0:0 --device /dev/ttyACM0 \
  --mount "type=bind,src=$PWD,dst=/workspace,readonly" \
  --workdir /workspace --entrypoint python3 lumi-cuvslam:17.0.1 \
  /workspace/check_tof/v851s/install_service.py
```

Build dùng toolchain ở `/media/lth/Research/V851S-SDK/environment/rootfs/root/tina-v853-docker`;
đặt `SDK_ROOT`/`TOOLCHAIN_BIN` nếu di chuyển SDK. Executable ở
`v851s/build/check_tof_v851s`, loader `/lib/ld-musl-armhf.so.1`.
Installer kiểm tra overlay lưu bền, truyền và đối chiếu MD5 từng file rồi cài:

- `/usr/bin/check_tof_v851s`: executable lưu bền trên overlay UBI.
- `/usr/lib/check_tof/supervise`: supervisor chạy độc lập với web/USB.
- `/etc/init.d/S99checktof`: được `rc.final` gọi khi boot và `rcK` gọi khi shutdown.

**Dừng web và dịch vụ trước khi cài lại.** Installer không tự start. Sau khi cài,
chạy `/etc/init.d/S99checktof start` hoặc reboot. Không cần chép lại sau reboot.
Đây là cài file vào filesystem hiện tại, không flash lại toàn bộ firmware.

## Chạy web

```bash
bash check_tof/v851s/start_web.sh
```

Mở **http://localhost:8515**. Chọn port 8515 vì máy đã có dịch vụ khác ở 8000.
Server hiện chạy trong container tên `v851s-tof-web`.

```bash
docker logs --tail 30 v851s-tof-web          # xem trạng thái
docker stop v851s-tof-web                  # chỉ dừng web, reader trên chip vẫn chạy
docker start v851s-tof-web                 # chạy lại
docker rm v851s-tof-web                    # bỏ container đã dừng để tạo lại
```

Các cấu hình Python là hằng số đầu `gui/server.py`: `SERIAL_PORT`, `BAUD`,
`HTTP_HOST`, `HTTP_PORT`, `SERVICE_RESTART_COMMAND`.
Serial dùng USB ID cố định `usb-1a86_USB_Single_Serial_5B90002943-if00`;
container bind `/dev` vào `/host-dev` chỉ đọc và chỉ cấp quyền nhóm thiết bị
TTY ACM (major 166), nên nhận lại mạch khi số cổng đổi ACM0/ACM1.
Có thể đặt biến môi trường `TOF_SERIAL_PORT` để đổi thiết bị. Mặc định chỉ bind localhost.
`Chạy lại sensor` trên web khởi động lại reader, không reboot V851S.
Bridge không cần prompt để nhận dữ liệu. Nút chạy lại gửi lệnh dịch vụ vào console Linux.

Dịch vụ chạy tự động khi boot, dùng `setsid` và stdin `/dev/null`, xuất frame
qua `/dev/console`. Đóng web hoặc mất kết nối USB không dừng acquisition.
Supervisor dùng thư mục lock nguyên tử để ngăn chạy hai bản và tự chạy lại reader nếu bị crash.
Reader tự khởi tạo lại sensor khi lỗi I2C/timeout. Khi xem UART trực tiếp sẽ
thấy frame liên tục; không mở GTKTerm cùng web.

Quản lý trên mạch (qua console, khi web dừng):

```sh
/etc/init.d/S99checktof status
/etc/init.d/S99checktof restart
/etc/init.d/S99checktof stop
/etc/init.d/S99checktof start
```

Sau khi stop dịch vụ, có thể thử foreground bằng
`/usr/bin/check_tof_v851s /dev/i2c-2` và Ctrl+C để dừng.
Không chạy foreground cùng lúc với dịch vụ vì cùng truy cập sensor.
 Mỗi frame xuất một dòng:
`F,n,d0,...,d63,timestamp_us,raw_sensor_counter`.
Timestamp dùng CLOCK_MONOTONIC trên V851S ngay sau khi đọc frame.
Byte counter của sensor là counter subframe; không coi mỗi bước tăng là một
frame 8×8. Tốc độ được tính từ timestamp; serial loss được tính theo `n`.

## Kiểm tra

```bash
python3 check_tof/v851s/tests/test_bridge.py
curl http://localhost:8515/api/status
```

API trả về frame 64 zone, cấu hình, tốc độ đọc/nhận, số frame và tuổi dữ liệu.
`acquisition_gaps` là số khoảng cách timestamp lớn hơn 100 ms, không phải số
frame mất được chứng minh bằng counter sensor. `transport_gaps` là số frame
thiếu ở serial. Polling có jitter vài ms nên tốc độ đo có thể lệch nhẹ 15 Hz.
Kết quả đo thật 60 giây được lưu ở `v851s/logs/validation-60s.json`.
Chưa hiệu chuẩn độ chính xác theo thước chuẩn, hướng ảnh tùy cách gắn module.

Kết quả đo thực tế trên mạch trong 60 giây:

- 911 frame, tất cả đều có 64 zone.
- Tốc độ đọc: 15,14675 Hz; khoảng giữa hai frame 65,164–68,036 ms.
- P95 khoảng frame: 67,747 ms; không thiếu số thứ tự frame trên serial.
- Số zone hợp lệ thay đổi 3–64 theo cảnh. Zone không hợp lệ vẫn được truyền bằng 0.
- Đã thử pause/resume, ảnh mượt, góc nhìn 3D, chụp nền và chạy lại sensor trên web.

Ảnh chụp giao diện: `../artifacts/web/v851s-live.png` trong thư mục VL53L8CX_TOF.

## Xác minh tự chạy sau reboot

Đã cài dịch vụ lên firmware thực tế và reboot mạch để kiểm tra, khi container web
đang dừng. Boot ID thay đổi; nhận được 79 frame tự phát 64 zone, tốc độ 15,127 Hz.
Supervisor có PPid 1, binary lưu bền có MD5 khớp bản build sau reboot.

Đã thử kết thúc cưỡng bức reader: supervisor giữ nguyên PID 797, tự tạo reader
mới (805 → 923), nhận lại frame. Gọi start lặp lại không tạo thêm supervisor.
Đã dừng web rồi chỉ nghe serial, không gửi lệnh chạy xuống mạch, để xác minh
acquisition vẫn tiếp tục độc lập.

Bằng chứng trong `v851s/logs/`:

- `autostart-verification.json`, `autostart-reboot-console.log`.
- `autostart-postboot-check.log`: boot ID, PPid và checksum sau reboot.
- `autostart-respawn.json`: reader tự chạy lại sau khi bị kết thúc.
- `autostart-web-independent.json`: frame vẫn phát khi web dừng.

Kernel hiện tại không hỗ trợ `flock(2)`, vì vậy dịch vụ dùng thư mục lock.
`/etc/init.d/rc.final` hiện quét các file `/etc/init.d/S??*`; dịch vụ được cài
đúng cơ chế này, không sửa startup của ứng dụng KidCam đang có.

## Chọn cổng USB trên web

Thanh đầu trang có **Cổng USB** và **Quét lại**:

- **Tự động dò cổng**: quét các `/dev/ttyACM*`, ưu tiên USB ID của V851S.
  Khi mất USB hoặc không có frame, bridge quét lại và thử cổng khả dụng khác.
  Cơ chế dò chỉ nghe dữ liệu; không gửi lệnh xuống các cổng được thử.
- **Chọn thủ công**: chọn trực tiếp `/dev/ttyACM0`, `/dev/ttyACM1`, v.v.
  Bridge chỉ chờ cổng đã chọn khi cổng biến mất. Chọn lại Tự động nếu muốn
  đi theo cổng khác khi USB đổi số.
- Danh sách tự cập nhật mỗi 3 giây; nút Quét lại cập nhật ngay.
- Lựa chọn được lưu ở `/logs/serial-selection.json` trong container, tương ứng
  `v851s/logs/serial-selection.json` trên PC, và giữ qua lần restart web.
- Thay đổi cổng không khởi động lại hay dừng dịch vụ ToF trên V851S.

API: `GET /api/ports`, `POST /api/port` với JSON `{"port":"/dev/ttyACM1"}`;
đặt `port` thành `null` hoặc chuỗi rỗng để trở lại tự động.
Đã kiểm tra kết nối lại bằng pseudo-terminal khi đổi số ACM và chuyển chế độ
thủ công/tự động trên trình duyệt với dữ liệu thật. Chưa thử rút/cắm USB vật lý
trong đợt kiểm tra này.
