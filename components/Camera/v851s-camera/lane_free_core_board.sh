test "$(md5sum /mnt/extsd/coredump-camera_rtsp-1395-11-1027 | cut -d' ' -f1)" != 2b0b037a8765b787f9ab5e1a61c05e55 || rm /mnt/extsd/coredump-camera_rtsp-1395-11-1027
sync
df -h /mnt/UDISK
md5sum /mnt/UDISK/npu/clrnet.nb /usr/bin/camera_rtsp /usr/lib/camera-rtsp/supervise
