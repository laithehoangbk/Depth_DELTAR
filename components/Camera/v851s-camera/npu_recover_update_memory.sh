rm -f /tmp/camera_rtsp.new /tmp/npu-transfer.gz
cat /proc/meminfo | head -7; cat /run/camera-rtsp-service.log
/etc/init.d/S99camerartsp stop
/etc/init.d/S99camerartsp start
sleep 8; cat /run/camera-rtsp.json; cat /run/board-watchdog.json; dmesg | tail -35
