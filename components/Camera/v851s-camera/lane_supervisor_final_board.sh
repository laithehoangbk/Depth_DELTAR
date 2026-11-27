wget -O /mnt/UDISK/npu/supervise.final.new http://10.10.60.13:8522/supervise >/tmp/lane-download.log 2>&1
LANE_SUP_OK=0; test "$(md5sum /mnt/UDISK/npu/supervise.final.new | cut -d' ' -f1)" != e49cdd0dda9f8c883a5303b208b9c13f || LANE_SUP_OK=1
test "$LANE_SUP_OK" != 1 || cp /mnt/UDISK/npu/supervise.final.new /usr/lib/camera-rtsp/supervise
test "$LANE_SUP_OK" != 1 || chmod 755 /usr/lib/camera-rtsp/supervise
rm -f /mnt/UDISK/npu/supervise.final.new
md5sum /usr/lib/camera-rtsp/supervise
sync
