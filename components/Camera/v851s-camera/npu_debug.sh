/etc/init.d/S99camerartsp stop
cat /proc/meminfo
NPU_MODEL=/mnt/UDISK/npu/yolov8s.nb CAMERA_FRAMES=15 /usr/bin/camera_rtsp > /mnt/UDISK/npu/camera-debug.log 2>&1; NPU_RC=$?; cat /mnt/UDISK/npu/camera-debug.log; echo CAMERA_NPU_DEBUG_RESULT=$NPU_RC; dmesg | tail -35
