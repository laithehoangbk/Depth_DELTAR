printf 'person\n' > /etc/camera-rtsp.detector
cat /run/camera-rtsp-service.log
cat /proc/meminfo
ps | grep camera
dmesg > /mnt/UDISK/npu/clrnet-hang-kernel.log
dmesg | tail -180
