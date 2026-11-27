NPU_SUM=$(md5sum /mnt/UDISK/npu/camera_rtsp); test "${NPU_SUM%% *}" = fca1491e285f2d4c26c422cd6596e754 && { test -f /usr/bin/camera_rtsp.pre-npu || cp /usr/bin/camera_rtsp /usr/bin/camera_rtsp.pre-npu; } && cp /mnt/UDISK/npu/camera_rtsp /usr/bin/camera_rtsp.new && chmod 755 /usr/bin/camera_rtsp.new && mv /usr/bin/camera_rtsp.new /usr/bin/camera_rtsp && touch /etc/camera-rtsp.npu-enabled && sync
for NPU_INIT in /etc/init.d/*tof*; do test ! -f "$NPU_INIT" || sh "$NPU_INIT" start; done
/etc/init.d/S99camerartsp start
sleep 5; cat /run/camera-rtsp.json; cat /run/camera-rtsp-service.log; cat /run/board-watchdog.json
