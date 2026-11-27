#!/bin/sh
set -eu
# Run on the board only after uploading the three files to this directory.
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
test -s "$HERE/camera_rtsp"
test -s "$HERE/supervise"
test -s "$HERE/S99camerartsp"
mkdir -p /etc/camera-rtsp /usr/lib/camera-rtsp
if [ -f /etc/init.d/S99camerartsp ]; then
    /etc/init.d/S99camerartsp stop
fi
if [ ! -f /etc/camera-rtsp/kidcam.init ]; then
    /etc/init.d/S99kidcam stop
    cp /etc/init.d/S99kidcam /etc/camera-rtsp/kidcam.init
fi
# Preserve the vendor init and skip its boot start while our camera owns VI.
{ printf '#!/bin/sh\n[ ! -f /etc/camera-rtsp.enabled ] || exit 0\n'; cat /etc/camera-rtsp/kidcam.init; } > /etc/init.d/S99kidcam
cp "$HERE/camera_rtsp" /usr/bin/camera_rtsp
cp "$HERE/supervise" /usr/lib/camera-rtsp/supervise
cp "$HERE/S99camerartsp" /etc/init.d/S99camerartsp
chmod 755 /usr/bin/camera_rtsp /usr/lib/camera-rtsp/supervise /etc/init.d/S99camerartsp /etc/init.d/S99kidcam
: > /etc/camera-rtsp.enabled
sync
/etc/init.d/S99camerartsp start
