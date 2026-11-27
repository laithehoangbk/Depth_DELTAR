/etc/init.d/S99camerartsp stop
printf 'person\n' > /etc/camera-rtsp.detector
rm -f /run/camera-rtsp.trilitenet-error
/etc/init.d/S99camerartsp start
sleep 12
cat /etc/camera-rtsp.detector
cat /run/camera-rtsp.json
tail -30 /run/camera-rtsp-service.log
