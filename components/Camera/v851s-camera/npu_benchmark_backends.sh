ls -l /dev/g2d /dev/ion; cat /run/camera-rtsp.json
wget -O /mnt/UDISK/npu/benchmark_preprocess http://10.10.60.13:8521/benchmark_preprocess > /tmp/preprofile-download.log 2>&1 && chmod 755 /mnt/UDISK/npu/benchmark_preprocess
wget -O /mnt/UDISK/npu/profile-frame.nv21 http://10.10.60.13:8521/profile-frame.nv21 >> /tmp/preprofile-download.log 2>&1
md5sum /mnt/UDISK/npu/benchmark_preprocess /mnt/UDISK/npu/profile-frame.nv21
/etc/init.d/S99camerartsp stop
G2D_DUMP=/mnt/UDISK/npu/g2d-input.bin /mnt/UDISK/npu/benchmark_preprocess; echo BACKENDS_EXIT=$?
/etc/init.d/S99camerartsp start
sleep 5; cat /run/camera-rtsp.json; dmesg | tail -25
