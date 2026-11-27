cat /etc/camera-rtsp.detector
cat /run/camera-rtsp-service.log
cat /run/camera-rtsp-app.pid
ps | grep camera
cat /proc/meminfo
cat /sys/kernel/debug/ion/heaps/sys_user | tail -20
cat /proc/$(cat /run/camera-rtsp-app.pid)/wchan
dmesg | tail -10
