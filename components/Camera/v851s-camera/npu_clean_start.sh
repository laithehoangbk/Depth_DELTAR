cat /proc/uptime; cat /run/board-watchdog.json
/etc/init.d/S99camerartsp stop
NPU_MODEL=/mnt/UDISK/npu/yolov8s.nb CAMERA_FRAMES=125 /mnt/UDISK/npu/camera_rtsp > /mnt/UDISK/npu/clean-camera.log 2>&1 & echo $! > /run/npu-camera-test.pid
sleep 5; cat /run/camera-rtsp.json; tail -12 /mnt/UDISK/npu/clean-camera.log
