test "$(md5sum /usr/bin/camera_rtsp.previous | cut -d' ' -f1)" != 70f1d3b9d176fde8b38cb0cdee8cb3c8 || rm -f /usr/bin/camera_rtsp.previous
sync
wget -O /tmp/supervise.lane-final http://10.10.60.13:8522/supervise
LANE_SUP_OK=0; test "$(md5sum /tmp/supervise.lane-final | cut -d' ' -f1)" != 820f65c3d3ae4878788461372df68fd5 || LANE_SUP_OK=1
test "$LANE_SUP_OK" != 1 || /etc/init.d/S99camerartsp stop
test "$LANE_SUP_OK" != 1 || cp /tmp/supervise.lane-final /usr/lib/camera-rtsp/supervise
test "$LANE_SUP_OK" != 1 || chmod 755 /usr/lib/camera-rtsp/supervise
md5sum /usr/lib/camera-rtsp/supervise
df -h /mnt/UDISK
/etc/init.d/S99camerartsp start
