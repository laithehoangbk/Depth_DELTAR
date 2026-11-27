/etc/init.d/S99camerartsp stop
printf 'person\n' > /etc/camera-rtsp.detector
rm -f /mnt/UDISK/npu/clrnet.nb
wget -O /mnt/UDISK/npu/camera_rtsp.final.new http://10.10.60.13:8522/camera_rtsp >/tmp/lane-download.log 2>&1
LANE_BINARY_OK=0; test "$(md5sum /mnt/UDISK/npu/camera_rtsp.final.new | cut -d' ' -f1)" != 17e9f6f86d6766b1c9450dfc96b776fc || LANE_BINARY_OK=1
test "$LANE_BINARY_OK" != 1 || cp /mnt/UDISK/npu/camera_rtsp.final.new /usr/bin/camera_rtsp.new
test "$LANE_BINARY_OK" != 1 || chmod 755 /usr/bin/camera_rtsp.new
test "$LANE_BINARY_OK" != 1 || mv /usr/bin/camera_rtsp.new /usr/bin/camera_rtsp
rm -f /mnt/UDISK/npu/camera_rtsp.final.new
wget -O /mnt/UDISK/npu/clrnet.nb http://10.10.60.13:8522/clrnet-gathernd.nb >/tmp/lane-download.log 2>&1
md5sum /mnt/UDISK/npu/clrnet.nb /usr/bin/camera_rtsp
sync
/etc/init.d/S99camerartsp start
