: > /tmp/supervise.lane-final
printf '%s\n' '#!/bin/sh' >> /tmp/supervise.lane-final
printf '%s\n' '# Vendor ISP emits a warning per frame: keep that output out of RAM-backed logs.' >> /tmp/supervise.lane-final
printf '%s\n' 'mkdir -p /run' >> /tmp/supervise.lane-final
printf '%s\n' child= >> /tmp/supervise.lane-final
printf '%s\n' stopping=0 >> /tmp/supervise.lane-final
printf '%s\n' 'stop_camera() {' >> /tmp/supervise.lane-final
printf '%s\n' '    stopping=1' >> /tmp/supervise.lane-final
printf '%s\n' '    [ -z "$child" ] || kill -TERM "$child" 2>/dev/null' >> /tmp/supervise.lane-final
printf '%s\n' '}' >> /tmp/supervise.lane-final
printf '%s\n' 'trap stop_camera TERM INT' >> /tmp/supervise.lane-final
printf '%s\n' 'while [ "$stopping" = 0 ]; do' >> /tmp/supervise.lane-final
printf '%s\n' '    rm -f /run/camera-rtsp.json' >> /tmp/supervise.lane-final
printf '%s\n' '    backend=neon' >> /tmp/supervise.lane-final
printf '%s\n' '    [ ! -f /etc/camera-rtsp.preprocess ] || read -r backend < /etc/camera-rtsp.preprocess' >> /tmp/supervise.lane-final
printf '%s\n' '    case "$backend" in reference|integer|neon|g2d|g2d-rgb|auto) ;; *) backend=neon ;; esac' >> /tmp/supervise.lane-final
printf '%s\n' '    detector=person' >> /tmp/supervise.lane-final
printf '%s\n' '    [ ! -f /etc/camera-rtsp.detector ] || read -r detector < /etc/camera-rtsp.detector' >> /tmp/supervise.lane-final
printf '%s\n' '    camera_width=640' >> /tmp/supervise.lane-final
printf '%s\n' '    camera_height=480' >> /tmp/supervise.lane-final
printf '%s\n' '    if [ "$detector" = lane ]; then camera_width=320; camera_height=240; fi' >> /tmp/supervise.lane-final
printf '%s\n' '    NPU_PREPROCESS="$backend" CAMERA_WIDTH="$camera_width" CAMERA_HEIGHT="$camera_height" CAMERA_FRAMES=0 /usr/bin/camera_rtsp </dev/null >/dev/null 2>&1 &' >> /tmp/supervise.lane-final
printf '%s\n' '    child=$!' >> /tmp/supervise.lane-final
printf '%s\n' '    echo "$child" > /run/camera-rtsp-app.pid' >> /tmp/supervise.lane-final
printf '%s\n' '    wait "$child"' >> /tmp/supervise.lane-final
printf '%s\n' '    result=$?' >> /tmp/supervise.lane-final
printf '%s\n' '    if [ "$stopping" = 1 ]; then' >> /tmp/supervise.lane-final
printf '%s\n' '        wait "$child" 2>/dev/null' >> /tmp/supervise.lane-final
printf '%s\n' '        break' >> /tmp/supervise.lane-final
printf '%s\n' '    fi' >> /tmp/supervise.lane-final
printf '%s\n' '    if [ "$detector" = lane ] && { [ "$result" = 137 ] || [ "$result" = 139 ]; }; then' >> /tmp/supervise.lane-final
printf '%s\n' '        printf '"'"'person\n'"'"' > /etc/camera-rtsp.detector' >> /tmp/supervise.lane-final
printf '%s\n' '        printf '"'"'Lane process terminated: %s\n'"'"' "$result" > /run/camera-rtsp.lane-error' >> /tmp/supervise.lane-final
printf '%s\n' '    fi' >> /tmp/supervise.lane-final
printf '%s\n' '    printf '"'"'Camera exited: code=%s; restarting after 5 seconds\n'"'"' "$result" > /run/camera-rtsp-service.log' >> /tmp/supervise.lane-final
printf '%s\n' '    child=' >> /tmp/supervise.lane-final
printf '%s\n' '    sleep 5 &' >> /tmp/supervise.lane-final
printf '%s\n' '    child=$!' >> /tmp/supervise.lane-final
printf '%s\n' '    wait "$child"' >> /tmp/supervise.lane-final
printf '%s\n' done >> /tmp/supervise.lane-final
printf '%s\n' 'rm -f /run/camera-rtsp-app.pid /run/camera-rtsp-supervisor.pid /run/camera-rtsp.json' >> /tmp/supervise.lane-final
test "$(md5sum /tmp/supervise.lane-final | cut -d' ' -f1)" = e49cdd0dda9f8c883a5303b208b9c13f && echo SUPERVISOR_OK
/etc/init.d/S99camerartsp stop
cp /tmp/supervise.lane-final /usr/lib/camera-rtsp/supervise
chmod 755 /usr/lib/camera-rtsp/supervise
md5sum /usr/lib/camera-rtsp/supervise
/etc/init.d/S99camerartsp start
rm -f /tmp/supervise.lane-final
