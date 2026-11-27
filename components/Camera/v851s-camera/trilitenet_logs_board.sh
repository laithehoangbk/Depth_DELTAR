cat /etc/camera-rtsp.detector
cat /run/camera-rtsp.trilitenet-error
dmesg | grep -E 'Out of memory|Killed process' | tail -10
grep MemAvailable /proc/meminfo
cat /run/camera-rtsp-service.log
