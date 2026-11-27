#!/bin/sh
set -eu
/etc/init.d/S99camerartsp stop
rm -f /etc/camera-rtsp.enabled
cp /etc/camera-rtsp/kidcam.init /etc/init.d/S99kidcam
chmod 755 /etc/init.d/S99kidcam
/etc/init.d/S99kidcam start
