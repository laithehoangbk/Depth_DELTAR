rm -f /mnt/UDISK/npu/clrnet.nb
sync
cp /tmp/supervise.lane-final /usr/lib/camera-rtsp/supervise
chmod 755 /usr/lib/camera-rtsp/supervise
md5sum /usr/lib/camera-rtsp/supervise
printf 'person\n' > /etc/camera-rtsp.detector
/etc/init.d/S99camerartsp start
sleep 6; cat /run/camera-rtsp.json
which nc
