/etc/init.d/S99camerartsp stop
mkdir -p /mnt/UDISK/npu
md5sum /mnt/UDISK/npu/clrnet.nb
wget -O /mnt/UDISK/npu/camera_rtsp.lane.new http://10.10.60.13:8522/camera_rtsp >/tmp/lane-download.log 2>&1
cat /tmp/lane-download.log
LANE_BINARY_OK=0; test "$(md5sum /mnt/UDISK/npu/camera_rtsp.lane.new | cut -d' ' -f1)" != 6b1063e80d032189c956aaf2949b0765 || LANE_BINARY_OK=1
LANE_MODEL_OK=0; test "$(md5sum /mnt/UDISK/npu/clrnet.nb | cut -d' ' -f1)" != 7f37c8f266501564bdc77148dec7ae03 || LANE_MODEL_OK=1
test "$LANE_BINARY_OK$LANE_MODEL_OK" != 11 || cp /usr/bin/camera_rtsp /mnt/UDISK/npu/camera_rtsp.before-lane
test "$LANE_BINARY_OK$LANE_MODEL_OK" != 11 || cp /mnt/UDISK/npu/camera_rtsp.lane.new /usr/bin/camera_rtsp.new
test "$LANE_BINARY_OK$LANE_MODEL_OK" != 11 || chmod 755 /usr/bin/camera_rtsp.new
test "$LANE_BINARY_OK$LANE_MODEL_OK" != 11 || mv /usr/bin/camera_rtsp.new /usr/bin/camera_rtsp
md5sum /usr/bin/camera_rtsp
printf 'person\n' > /etc/camera-rtsp.detector
sync
/etc/init.d/S99camerartsp start
sleep 5; cat /run/camera-rtsp.json
