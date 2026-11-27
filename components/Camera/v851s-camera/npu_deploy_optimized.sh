md5sum /mnt/UDISK/npu/camera_rtsp /mnt/UDISK/npu/supervise
/etc/init.d/S99camerartsp stop
NPU_PREPROCESS=g2d NPU_MODEL=/mnt/UDISK/npu/yolov8s.nb CAMERA_FRAMES=125 /mnt/UDISK/npu/camera_rtsp >/mnt/UDISK/npu/camera-g2d.log 2>&1; echo LIVE_G2D_EXIT=$?
cp /run/npu-benchmark.jsonl /mnt/UDISK/npu/benchmark-g2d.jsonl; cp /run/camera-rtsp.json /mnt/UDISK/npu/status-g2d.json; cat /mnt/UDISK/npu/status-g2d.json
NPU_PREPROCESS=neon NPU_MODEL=/mnt/UDISK/npu/yolov8s.nb CAMERA_FRAMES=125 /mnt/UDISK/npu/camera_rtsp >/mnt/UDISK/npu/camera-neon.log 2>&1; echo LIVE_NEON_EXIT=$?
cp /run/npu-benchmark.jsonl /mnt/UDISK/npu/benchmark-neon.jsonl; cp /run/camera-rtsp.json /mnt/UDISK/npu/status-neon.json; cat /mnt/UDISK/npu/status-neon.json
PRE_SUM=$(md5sum /mnt/UDISK/npu/camera_rtsp); test "${PRE_SUM%% *}" = 135bd27f73114e2e17977d0c8b5c166f && cp /usr/bin/camera_rtsp /usr/bin/camera_rtsp.pre-opt
cp /mnt/UDISK/npu/camera_rtsp /usr/bin/camera_rtsp.new && chmod 755 /usr/bin/camera_rtsp.new && mv /usr/bin/camera_rtsp.new /usr/bin/camera_rtsp
cp /usr/lib/camera-rtsp/supervise /usr/lib/camera-rtsp/supervise.pre-opt; cp /mnt/UDISK/npu/supervise /usr/lib/camera-rtsp/supervise; chmod 755 /usr/lib/camera-rtsp/supervise
echo neon > /etc/camera-rtsp.preprocess; sync
/etc/init.d/S99camerartsp start
sleep 6; cat /run/camera-rtsp.json; cat /run/board-watchdog.json; dmesg | tail -20
