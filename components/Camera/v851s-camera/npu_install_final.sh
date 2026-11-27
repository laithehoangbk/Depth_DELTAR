wget -O /mnt/UDISK/npu/camera_rtsp http://10.10.60.13:8521/camera_rtsp > /tmp/npu-download.log 2>&1
NPU_SUM=$(md5sum /mnt/UDISK/npu/camera_rtsp); test "${NPU_SUM%% *}" = b737a45741e61830e86744b80657b9f2 && { test -f /usr/bin/camera_rtsp.pre-npu || cp /usr/bin/camera_rtsp /usr/bin/camera_rtsp.pre-npu; } && cp /mnt/UDISK/npu/camera_rtsp /usr/bin/camera_rtsp.new && chmod 755 /usr/bin/camera_rtsp.new && mv /usr/bin/camera_rtsp.new /usr/bin/camera_rtsp && touch /etc/camera-rtsp.npu-enabled && sync
for NPU_INIT in /etc/init.d/*tof*; do test ! -f "$NPU_INIT" || sh "$NPU_INIT" start; done
/etc/init.d/S99camerartsp start
sleep 5; cat /run/camera-rtsp.json; cat /run/camera-rtsp-service.log; cat /run/board-watchdog.json
