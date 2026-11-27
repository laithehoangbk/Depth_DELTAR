# Chọn detect người / lane trên web 8515

Giao diện `http://localhost:8515/` có lựa chọn **Detect người · YOLO** / **Detect lane · CLRNet**, nút **Áp dụng**, trạng thái model, thời gian ảnh mới nhất và trung bình sau 5 ảnh warmup.

**Trạng thái kiểm chứng ngày 11/11/2026: detect người chạy được; lane chưa chạy inference thành công trên NPU.** Không coi việc thêm lựa chọn hay nạp được NB là bằng chứng lane đã chạy. NB gốc và bản thử GatherND đều không có output inference hoàn tất trên board. Không có latency/FPS lane hợp lệ.

## Luồng thực thi

- Browser POST `/api/camera/detection` với JSON `{"mode":"person"}` hoặc `{"mode":"lane"}`.
- `detection.py` chỉ chấp nhận hai giá trị trên, gửi qua UART worker hiện có. USB cần kết nối để đổi model; video vẫn đi qua Wi-Fi.
- Board kiểm tra NB tồn tại, ghi atomically `/etc/camera-rtsp.detector`.
- Camera phát hiện thay đổi ở vòng frame, thoát qua cleanup. Supervisor khởi động lại sau 5 giây để giải phóng heap/model cũ trước khi nạp model mới. Video gián đoạn trong lúc đổi; ToF tiếp tục riêng.
- Person dùng `/mnt/UDISK/npu/yolov8s.nb`, camera 640×480, preprocessing hiện có.
- Lane dùng `/mnt/UDISK/npu/clrnet.nb`, camera 320×240 để giảm RAM. Input model vẫn BGR CHW UINT8 800×320, crop top `round(H*160/720)`, bilinear resize, byte pixel trực tiếp tương ứng scale input 1/255. Không letterbox và không đổi RGB.
- `lane_viplite.cpp` xác nhận input/output đúng shape, UINT8 affine; đọc scale/zero point thật từ NB, không hard-code scale output. NB được mmap read-only để tránh thêm bản sao ~10 MB trong RAM.
- `lane_core.cpp` giải mã `[1,192,78]` giống `CLRNet/run_onnx_image.py`: softmax hai logits, confidence 0.40, lane-distance NMS 50 pixel ở chiều rộng 800, tối đa 5 làn, khôi phục tọa độ về ảnh camera. Polyline màu xanh được vẽ vào NV21 trước H.264.
- Nếu VIPLite trả lỗi inference lane, board phát trạng thái lỗi, ghi `/run/camera-rtsp.lane-error`, chọn person rồi thoát. Supervisor khởi động lại person. Lỗi driver/hardware có thể làm lời gọi VIPLite mất nhiều thời gian trước khi trả về; đây không phải timeout HTTP.
- Chỉ một detector hoạt động. Lựa chọn giữ qua reboot; counter và mean reset theo tiến trình model mới.

## Định nghĩa thời gian

Tất cả số đo board dùng `CLOCK_MONOTONIC`, đơn vị ms:

| Trường JSON | Phạm vi |
|---|---|
| `model_load_ms` | Nạp/prepare/bind model, tách khỏi thời gian mỗi ảnh |
| `preprocess_ms` | NV21 → crop/resize/BGR CHW hoặc preprocessing YOLO |
| `vip_run_ms` | Wall time quanh lời gọi đồng bộ `vip_run_network`; gồm driver chờ hardware, không phải bộ đếm chu kỳ NPU thuần |
| `cache_ms` | Flush input + invalidate output |
| `npu_infer_ms` | VIP run + cache; giữ tương thích JSON cũ |
| `postprocess_ms` | Dequantize, softmax, NMS, giải mã làn hoặc person boxes |
| `copy_ms` | Copy camera frame sang input encoder |
| `draw_ms` | Vẽ overlay |
| `encode_ms` | Queue input, chờ encode và lấy output H.264 |
| `publish_ms` | Đóng gói/append H.264 tới RTSP và trả buffer encoder |
| `pipeline_ms` | Bắt đầu xử lý frame đến hoàn tất append RTSP; gồm các bước trên và overhead |

`pipeline_ms` **không gồm** chờ capture trước callback, truyền Wi-Fi, MediaMTX, giải mã và hiển thị trình duyệt. Tổng này có phạm vi rộng hơn benchmark NPU cũ chỉ cộng pre/infer/post. `mean_*` bỏ 5 warmup. `/run/npu-benchmark.jsonl` chỉ ghi 125 frame đầu mỗi lần chạy để giới hạn RAM. JSON heartbeat `/run/camera-rtsp.json` được gửi về PC qua UDP 8516; `/api/camera` trả lại `encoder.detection`. Các pha loading/first_inference cũng gửi heartbeat với frames=0; UI không hiển thị các số 0 đó như latency inference hợp lệ.

## Kết quả thử thật và giới hạn

### Kiểm tra lại 12/11/2026

- Trạng thái khi bắt đầu: person đang chạy, có cờ lỗi lane; supervisor ghi tiến trình lane trước đó thoát mã 137 (bị SIGKILL, chưa đủ bằng chứng để khẳng định riêng lần đó là OOM).
- Lưu frame camera thật tại `captures/lane-recheck-20261112.jpg`. ONNX gốc chạy CPU trên PC với BGR /255, crop 107/480 pixel, output hữu hạn và decoder trả 2 ứng viên. Đây không phải kiểm chứng nhận diện đúng; cảnh camera trong phòng có thể tạo false positive. Báo cáo `logs/lane-camera-onnx-20261112.json`.
- Dừng hẳn camera/ISP/encoder/RTSP, chạy `lane_probe` với NV21 320×240 tạo từ frame đã lưu, dùng cùng `LaneViplite` và NB trên board. Model nạp/prepare thành công, nhưng `vip_run_network` trả -1: `CMD_WAIT`, `wait network=clrnet_NCHW timeout`; kernel báo `hardware hang wait irq time=20000ms` và `VIP not going to idle`. Khi đang chờ, MemAvailable khoảng 6,7 MiB. Vì lỗi vẫn xảy ra khi tắt video, thiếu RAM của pipeline camera không giải thích được toàn bộ lỗi inference này.
- Lỗi xảy ra trước dequantization/postprocessing/overlay. Chưa xác định operator/chỉ thị gây treo; cần khoanh vùng graph/compiler/driver, không điều chỉnh confidence để che lỗi. Không có latency lane thành công.
- Log riêng: `logs/lane-standalone-start-20261112.log`, `logs/lane-standalone-result-20261112.log`, `logs/lane-standalone-finish-20261112.log`. Công cụ chẩn đoán: `lane_probe.cpp`, build bằng `bash Camera/v851s-camera/build_lane_probe.sh`; chỉ chạy khi đã dừng dịch vụ camera và có `/tmp/lane-probe.nv21` đúng 115.200 byte NV21 limited range 320×240.
- Các hang capture do VIPLite tạo đã làm UDISK đầy. Đã sao lưu 5 file dưới `build/backups/viplite_hang_capture*.log.gz`, đối chiếu MD5 dữ liệu giải nén với bản board trước khi xóa. Sau dọn, UDISK còn 18,7 MiB. Manifest: `logs/lane-dump-backup-verified-20261112.json`. Nén file lớn trong `/tmp` khi camera đang chạy đã gây thêm OOM; đã xóa file nén tạm và khởi động lại dịch vụ person. Không nên chạy thao tác này cùng camera trên board RAM nhỏ.

### Các phép thử trước đó

Kiểm tra tách graph bổ sung ngày 12/11: NBG chỉ gồm ResNet18 backbone + FPN đã chạy thành công (`VIP_SUCCESS`) trên chip, một lần gọi 116,121 ms, input UINT8 1×3×320×800 và ba output UINT8. Input thử là mẫu byte xác định, không phải đánh giá lane. Log `logs/lane-backbone-result-20261112.log`, báo cáo `logs/lane-backbone-validation-20261112.json`; NBG MD5 `2941ff1c85429350f0305351799cc1a0`. Kết quả này thu hẹp phạm vi lỗi sang phần head hoặc tương tác của graph đầy đủ, chưa chứng minh một operator riêng lẻ bị lỗi. Script compiler đã kiểm tra truyền đúng biến môi trường sang tiến trình con; không xác nhận có lỗi thiếu `export`.

NBG cắt tại output của sampling đầu tiên (`/heads/GridSample_output_0`) cũng chạy thành công, 199,243 ms cho một lần gọi, output UINT8 1×64×192×36. MD5 `eee9b441b946fffc7eef12c292c64733`; log `logs/lane-sampling-result-20261112.log`. Do đó chưa có bằng chứng Gather/GridSample đầu tiên tự nó không chạy được trên chip. Thời gian các graph cắt không phải latency của CLRNet đầy đủ.

NBG cắt tại `/heads/cls_layers/Gemm_output_0` và `/heads/reg_layers/Gemm_output_0` (chưa đến Tan và các vòng refinement sau) tái lập lỗi `CMD_WAIT`, status -1 sau 20.652,197 ms, kernel timeout 20.000 ms. Đây là thời gian chờ lỗi, không phải latency inference thành công. MD5 `b5ee13813c08adbfdf0e8d0a517f4b52`; log `logs/lane-first-head-result-final-20261112.log`. Phạm vi cần khoanh vùng tiếp là đoạn ROI attention/FC sau sampling đầu tiên hoặc cách compiler kết hợp đoạn này; chưa xác định riêng một operator. Không còn cơ sở để quy toàn bộ lỗi cho Tan hay các bước refinement phía sau. Probe chạy với cwd `/proc` để VIPLite không tạo dump lớn làm đầy flash/RAM. Sau thử nghiệm đã xóa NB probe trên board, giữ nguyên NB CLRNet gốc và khởi động lại person.

- Model gốc SHA256 `7c0f23d7cd289c646157c9a28156ac1923b646081f7da6ea5ab56121e9cba708`, CID 0xee.
- Camera 640×480: OOM khi nạp CLRNet. Đã phục hồi bằng reboot sau khi heap driver không được giải phóng đầy đủ khi tiến trình bị OOM kill.
- Camera 320×240 + mmap: model nạp được, nhưng kernel báo `error hardware hang wait irq time=20000ms`, FE/SH không idle. `20000ms` là mốc timeout, không phải latency inference đo thành công.
- Đã thử biểu diễn lấy mẫu bằng GatherND thay cho Gather, giữ phép toán và kiểm tra output trên PC. Bản thử SHA256 `747453f2a296ed6b979c8a7199edb441bcb3484998c27fe076da4e9aa34cdb13` vẫn không hoàn tất inference trên board. Chưa xác định operator/chỉ thị chính xác gây hang; không kết luận chắc chắn Gather là nguyên nhân. Bản thử lưu riêng tại `NPUWork/clrnet_gathernd_trial`; script conversion mặc định đã trả về bản gốc.
- Bản tích hợp hiện đã chứng minh báo lỗi/tự trở về person. Mẫu person sau phục hồi: VIP run khoảng 74.3 ms, pre khoảng 9.5 ms, tổng pipeline khoảng 90 ms. Số trên UI là số đo mới nhất của board.
- Chất lượng mô phỏng UINT8 trên hai ảnh calib vốn đã giảm so với ONNX; xem báo cáo conversion gốc. Các test decoder chỉ kiểm tra tương đồng với decoder gốc, không chứng nhận nhận diện làn đúng trên thực tế.
- Cần xử lý lỗi NBG/driver trên chip trước khi nghiệm thu inference lane và overlay live. Bộ vẽ lane đã kiểm tra ở core; chưa có output lane thật từ NPU để nghiệm thu hình vẽ trên video.

## Build và kiểm tra

```bash
bash Camera/v851s-camera/build.sh
python3 -m unittest discover -s Camera/v851s-camera -p test_lane_core.py -v
python3 -m unittest discover -s Camera/v851s-camera -p test_yolo_core.py -v
python3 -m unittest discover -s VL53L8CX_TOF/check_tof/gui -p 'test_*.py' -v
```

Build ARM dùng `-Wall -Wextra -Werror`. Test core đối chiếu decoder C++ với output ONNX và emulation UINT8, kiểm tra NV21 full/limited range, padding stride, crop/resize BGR và input không hợp lệ. Web test kiểm tra enum, lỗi UART, loading beacon frames=0 và hồi quy ToF/Wi-Fi. Playwright đã thực hiện thao tác chọn model trên trang thật, xác nhận trạng thái loading/inference đầu tiên và person sau phục hồi.

Kết quả kiểm tra cuối: 4 test lane core (gồm vẽ NV21 sát mép và giữ nguyên padding), 6 test YOLO, 10 test web và 3 test lowering đều pass. Các test này không thay thế việc chạy lane thành công trên NPU.

Log: `logs/lane-install-retry.log`, `logs/lane-lowmem-switch-inspect.log`, `logs/lane-npu-hang.log`, `logs/lane-gathernd-live.jsonl`, `logs/lane-gathernd-install.log`. NB gốc kèm kết quả thử board nằm trong `NPUWork/clrnet_tusimple_uint8/board_validation.json` và gói weights ở dự án Lane_Detection.

Bản camera trước tích hợp đã chuyển về PC tại `Camera/v851s-camera/build/backups/camera_rtsp.before-lane`, MD5 `70f1d3b9d176fde8b38cb0cdee8cb3c8` (đã đối chiếu dữ liệu nhận qua TCP), để dành chỗ trong UDISK. Supervisor trước đó ở `/mnt/UDISK/npu/supervise.before-lane`. Muốn khôi phục, dừng `S99camerartsp`, truyền binary backup từ PC về `/usr/bin/camera_rtsp`, copy supervisor backup về `/usr/lib/camera-rtsp/supervise`, chmod 755, chọn person rồi start lại. Chỉ dùng backup đúng board này. Supervisor mới cũng chọn lại person nếu tiến trình lane bị SIGKILL/OOM hoặc segfault (mã 137/139).

UDISK đã được giải phóng bằng cách chuyển binary backup trùng và core dump cũ về PC. Core dump được giữ nguyên tại `build/backups/coredump-camera_rtsp-1395-11-1027`, 4.796.416 byte, MD5 `2b0b037a8765b787f9ab5e1a61c05e55`, đối chiếu trước khi xóa bản trên board. Supervisor đặt `ulimit -c 0` để lỗi camera không tiếp tục tạo core dump làm đầy flash.
