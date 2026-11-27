/etc/init.d/S99camerartsp stop
wget -O /mnt/UDISK/npu/camera_rtsp.new http://10.10.60.13:8521/camera_rtsp > /tmp/npu-download.log 2>&1; NPU_SUM=$(md5sum /mnt/UDISK/npu/camera_rtsp.new); test "${NPU_SUM%% *}" = 55259ebecea10c2cf7d59673350f1689 && mv /mnt/UDISK/npu/camera_rtsp.new /mnt/UDISK/npu/camera_rtsp && chmod 755 /mnt/UDISK/npu/camera_rtsp
NPU_MODEL=/mnt/UDISK/npu/yolov8s.nb CAMERA_FRAMES=125 /mnt/UDISK/npu/camera_rtsp > /mnt/UDISK/npu/heap-camera.log 2>&1 & echo $! > /run/npu-camera-test.pid
sleep 5; cat /run/camera-rtsp.json; tail -15 /mnt/UDISK/npu/heap-camera.log
