/etc/init.d/S99camerartsp stop
printf 'person\n' > /etc/camera-rtsp.detector
wget -O /mnt/UDISK/npu/camera_rtsp.lowmem.new http://10.10.60.13:8522/camera_rtsp >/tmp/lane-download.log 2>&1
LANE_BINARY_OK=0; test "$(md5sum /mnt/UDISK/npu/camera_rtsp.lowmem.new | cut -d' ' -f1)" != 302bb2feb972a8ca7e7ced7b44dd158b || LANE_BINARY_OK=1
test "$LANE_BINARY_OK" != 1 || cp /mnt/UDISK/npu/camera_rtsp.lowmem.new /usr/bin/camera_rtsp.new
test "$LANE_BINARY_OK" != 1 || chmod 755 /usr/bin/camera_rtsp.new
test "$LANE_BINARY_OK" != 1 || mv /usr/bin/camera_rtsp.new /usr/bin/camera_rtsp
wget -O /mnt/UDISK/npu/supervise.lane.new http://10.10.60.13:8522/supervise >/tmp/lane-download.log 2>&1
LANE_SUP_OK=0; test "$(md5sum /mnt/UDISK/npu/supervise.lane.new | cut -d' ' -f1)" != 71a73e14a426765788bb933bf986516d || LANE_SUP_OK=1
test "$LANE_SUP_OK" != 1 || cp /usr/lib/camera-rtsp/supervise /mnt/UDISK/npu/supervise.before-lane
test "$LANE_SUP_OK" != 1 || cp /mnt/UDISK/npu/supervise.lane.new /usr/lib/camera-rtsp/supervise
test "$LANE_SUP_OK" != 1 || chmod 755 /usr/lib/camera-rtsp/supervise
md5sum /usr/bin/camera_rtsp /usr/lib/camera-rtsp/supervise
sync
(sleep 2; reboot -f) >/dev/null 2>&1 </dev/null & true
