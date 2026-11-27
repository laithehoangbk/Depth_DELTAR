wget --post-file=/mnt/UDISK/npu/camera_rtsp.before-lane -O /tmp/lane-backup-reply http://10.10.60.13:8523/before-lane
cat /tmp/lane-backup-reply
LANE_BACKUP_OK=0; grep -q 70f1d3b9d176fde8b38cb0cdee8cb3c8 /tmp/lane-backup-reply && LANE_BACKUP_OK=1
test "$LANE_BACKUP_OK" != 1 || rm -f /mnt/UDISK/npu/camera_rtsp.before-lane
sync
df -h /mnt/UDISK
wget -O /tmp/supervise.lane-final http://10.10.60.13:8522/supervise
LANE_SUP_OK=0; test "$(md5sum /tmp/supervise.lane-final | cut -d' ' -f1)" != e49cdd0dda9f8c883a5303b208b9c13f || LANE_SUP_OK=1
test "$LANE_SUP_OK" != 1 || cp /tmp/supervise.lane-final /usr/lib/camera-rtsp/supervise
test "$LANE_SUP_OK" != 1 || chmod 755 /usr/lib/camera-rtsp/supervise
md5sum /usr/lib/camera-rtsp/supervise
/etc/init.d/S99camerartsp start
sleep 6; cat /run/camera-rtsp.json
