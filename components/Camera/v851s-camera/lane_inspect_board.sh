cat /etc/camera-rtsp.detector
cat /run/camera-rtsp-service.log
cat /proc/meminfo
ps | grep camera
cat /sys/kernel/debug/ion/heaps/system | tail -25
dmesg | tail -40
