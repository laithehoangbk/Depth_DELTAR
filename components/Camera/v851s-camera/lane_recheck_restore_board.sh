printf 'person\n' > /etc/camera-rtsp.detector
rm -f /tmp/lane_probe /tmp/lane-probe.nv21
/etc/init.d/S99camerartsp start
cat /tmp/lane-probe.rc
ls -l /viplite_hang_capture* /tmp/viplite_hang_capture* 2>/dev/null
