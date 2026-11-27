/etc/init.d/S99camerartsp stop
wget -O /mnt/UDISK/npu/camera_rtsp.mmap.new http://10.10.60.13:8522/camera_rtsp >/tmp/lane-download.log 2>&1
LANE_BINARY_OK=0; test "$(md5sum /mnt/UDISK/npu/camera_rtsp.mmap.new | cut -d' ' -f1)" != f595e4899616d7bcee61a711730dc734 || LANE_BINARY_OK=1
test "$LANE_BINARY_OK" != 1 || cp /mnt/UDISK/npu/camera_rtsp.mmap.new /usr/bin/camera_rtsp.new
test "$LANE_BINARY_OK" != 1 || chmod 755 /usr/bin/camera_rtsp.new
test "$LANE_BINARY_OK" != 1 || mv /usr/bin/camera_rtsp.new /usr/bin/camera_rtsp
md5sum /usr/bin/camera_rtsp
printf 'person\n' > /etc/camera-rtsp.detector
sync
(sleep 2; reboot -f) >/dev/null 2>&1 </dev/null &
