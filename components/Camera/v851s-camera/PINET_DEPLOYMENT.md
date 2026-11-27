# PiNet-3H trên camera V851S

Runtime `pinet_viplite` nạp NBG UINT8 qua VIPLite, đọc camera NV21 320×240,
cắt nửa dưới khung hình, đổi BGR và resize bilinear thành NCHW 512×256. Ba
output UINT8 được giải lượng tử theo metadata NBG, gom điểm theo embedding,
rồi vẽ các lane lên luồng RTSP. Chọn mode **PiNet-3H** ở giao diện
`http://localhost:8515`.

Model được cài tại `/mnt/UDISK/npu/pinet_3h.nb`. Runtime và supervisor nằm
tại `/usr/bin/camera_rtsp` và `/usr/lib/camera-rtsp/supervise`; bản trước khi
triển khai được giữ ở các file hậu tố `.pre-pinet`. Chế độ PiNet giới hạn
capture ở 320×240 để giảm RAM. Adapter kiểm tra shape, kiểu dữ liệu và scale/
zero-point trước khi prepare NBG.

## Kết quả chạy camera

Đã chạy thật trên board với trạng thái `mode=pinet`, `phase=running`, không
có lỗi khởi tạo hoặc infer. Sau 553 frame, camera vẫn phát RTSP 320×240 ở
xấp xỉ 4.97 FPS; RAM khả dụng quan sát được khoảng 10.6 MiB.

| Stage | Trung bình |
|---|---:|
| NV21 → crop/resize/BGR | 115.8 ms |
| VIPLite/NPU infer, gồm cache | 38.4 ms |
| Riêng `vip_run_network` | 38.3 ms |
| Postprocess + clustering | 0.65 ms |
| Copy khung hình NV21 | 0.37 ms |
| Vẽ overlay | 0.004 ms |
| H.264 encode | 2.40 ms |
| Publish RTSP | 0.85 ms |
| Pipeline đo tới publish | 158.7 ms |

Frame camera dùng xác nhận là cảnh bàn trong nhà, không thấy vạch đường nên
decoder trả 0 lane và overlay không có đường để vẽ. Đây xác nhận NPU và luồng
camera hoạt động ổn định, nhưng chưa phải đánh giá độ chính xác trên cảnh có
lane. Các ảnh kiểm tra NBG trước đó là suy luận CPU Acuity, không thay cho bộ
ảnh camera có ground truth.

## Chạy video trên NPU

`run_pinet_video.py` giải mã video trên host, crop nửa dưới và resize đúng
512×256 BGR CHW; mỗi tensor được gửi qua Wi-Fi tới VIPLite runner trên board.
NBG inference và clustering lane chạy trên V851S. `run_pinet_video_on_board.py`
tạm dừng camera để tránh dùng chung VIPLite. Kết quả có video overlay và
CSV latency theo frame.

Với `video1.mp4`, đã infer đủ 1,260 frame; có lane ở 1,154 frame. Trung bình
NPU run là 37.0 ms, postprocess 0.53 ms. Tổng round trip gửi frame và nhận
kết quả qua Wi-Fi là 390 ms trung bình, tương đương khoảng 2.56 frame/s cho
luồng thử này; đây là throughput truyền video offline, không phải giới hạn
riêng của NPU. Video annotate ở
`captures/video1_pinet_annotated.mp4`; số liệu ở
`../../NPUWork/PiNet_3H/video1_board_frames.csv` và
`../../NPUWork/PiNet_3H/video1_board_summary.json`.

Trong lần chạy này, khi camera khởi động lại sau bài test, kernel log báo lỗi
VIPLite allocator trong `mmap`; sau đó camera RTSP không lên và UART shell
không phản hồi lệnh. Mode lưu trên board vẫn là `pinet`. Cần power-cycle board
để khôi phục camera service; lần test video đã hoàn tất và artifact đã lưu.

## Build

```bash
bash Camera/v851s-camera/build.sh
```
