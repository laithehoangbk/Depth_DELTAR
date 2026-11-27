# TriLiteNet Base trên camera V851S

## Tích hợp

- Web 8515 có lựa chọn **Detect lane · TriLiteNet Base (thử nghiệm)**.
- Mode `trilitenet` dùng file `/mnt/UDISK/npu/trilitenet_base.nb`; NBG đã được nạp và checksum trên board đã khớp file đã convert.
- Board dùng graph lane-only từ TriLiteNet Base, bỏ head detection và drivable area. Camera chạy 320×240 trong mode này để giảm dùng RAM; backend đổi NV21 sang BGR planar, nội suy lên 640×480 và đưa byte UINT8 vào NBG. Output lane FP16 được giải mã argmax và vẽ đỏ lên frame.
- Nếu tiến trình bị SIGKILL/segfault, supervisor đổi mode về `person`. Nếu VIPLite trả lỗi inference, camera cũng quay về `person`.
- Build: `bash Camera/v851s-camera/build.sh`. TriLiteNet backend: `trilitenet_viplite.cpp/.h`. Triển khai qua USB/Wi-Fi: `deploy_trilitenet.py`.

## Kết quả chạy trên board

Ngày 12/11/2026, bản NBG đủ ba head ban đầu bị kernel OOM-kill (exit 137) lúc nạp model, trước frame/inference đầu tiên. Để giảm bộ nhớ, đã tạo graph lane-only từ cùng model: NBG giảm từ 5.71 MB xuống 3.96 MB, memory pool từ 13,309,696 xuống 10,122,240 bytes. Mô phỏng CPU lane-only giữ pixel agreement 99.79% và 99.84% so với output lane của ONNX FP32. Đang dùng bản rút gọn này cho lần kiểm tra chip tiếp theo.

Bốn lượt thử trên board đều OOM trước inference: ba lượt NBG đầy đủ (heap VIP 15, 13.5 và 13 MiB), và một lượt lane-only (heap 11 MiB, camera 320×240). Kernel xác nhận `Out of memory: Kill process camera_rtsp` cả với NBG lane-only. Board có 40,456 KiB RAM và khoảng 2.5 MiB `MemAvailable` khi detector người chạy. Supervisor tự trở lại `person`; board hiện đã chạy camera/person ổn định. Báo cáo lượt thử và trạng thái board: `logs/trilitenet-board-20261112.json`. Số person sau khi phục hồi: VIP run khoảng 74.3 ms, pipeline trung bình khoảng 94.4 ms; đây là số YOLO người, không phải TriLiteNet.

NBG lane-only cũng không đủ nhẹ để chạy cùng camera trên cấu hình RAM hiện tại. Tùy chọn vẫn được đánh dấu thử nghiệm; supervisor tự quay về detect người nếu tiến trình bị OOM-kill. Không có latency NPU hoặc lane mask live, nên chưa thể xác nhận TriLiteNet chạy đúng trên chip. Không dùng kết quả CPU emulation làm bằng chứng chạy trên chip.

## Kiểm chứng

- NBG CPU quantized emulation trên hai ảnh calibration trước đó: mask lane pixel agreement khoảng 99.8% so với ONNX FP32; báo cáo `NPUWork/TriLiteNet-Base/validation_uint8.json`.
- Full NBG và lane-only NBG trên chip: OOM trước inference; xem `laneonly_attempt` trong `logs/trilitenet-board-20261112.json`.
- Sau thử nghiệm, camera đang chạy lại ở chế độ người. Trạng thái trực tiếp tại `http://localhost:8515/api/camera`; log/status board được báo qua heartbeat Wi-Fi.
