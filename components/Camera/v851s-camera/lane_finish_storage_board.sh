rm -f /mnt/UDISK/npu/camera_rtsp.before-lane
sync
wget -O /mnt/UDISK/npu/clrnet.nb http://10.10.60.13:8522/clrnet-original.nb >/tmp/lane-download.log 2>&1
md5sum /mnt/UDISK/npu/clrnet.nb /usr/bin/camera_rtsp /usr/lib/camera-rtsp/supervise
df -h /mnt/UDISK
sync
