cat /run/camera-rtsp.json; cat /run/camera-rtsp-app.pid; uptime
/etc/init.d/S99camerartsp stop
sleep 2
/etc/init.d/S99camerartsp start
sleep 8
cat /run/camera-rtsp.json; cat /run/camera-rtsp-app.pid; cat /run/board-watchdog.json
ps | grep -E 'camera_rtsp|check_tof|watchdog'
dmesg | tail -25
