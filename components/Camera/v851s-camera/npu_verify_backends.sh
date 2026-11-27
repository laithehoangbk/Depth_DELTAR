for PRE_FILE in benchmark_preprocess yolo_test camera_rtsp supervise busstop-640x480.nv21; do wget -O /mnt/UDISK/npu/$PRE_FILE http://10.10.60.13:8521/$PRE_FILE > /tmp/preprofile-download.log 2>&1 || break; done
PRE_SUM=$(md5sum /mnt/UDISK/npu/benchmark_preprocess); test "${PRE_SUM%% *}" = ea6d1c26aa6f905c1624a19a632a6294
PRE_SUM=$(md5sum /mnt/UDISK/npu/yolo_test); test "${PRE_SUM%% *}" = 1b66401de1a504a3a725071a64e790e0
PRE_SUM=$(md5sum /mnt/UDISK/npu/camera_rtsp); test "${PRE_SUM%% *}" = 135bd27f73114e2e17977d0c8b5c166f
PRE_SUM=$(md5sum /mnt/UDISK/npu/supervise); test "${PRE_SUM%% *}" = 76a7df501f98e241268c5e84edd61bcf
PRE_SUM=$(md5sum /mnt/UDISK/npu/busstop-640x480.nv21); test "${PRE_SUM%% *}" = 0484b6d295cf4379cc920a82a34724de
chmod 755 /mnt/UDISK/npu/benchmark_preprocess /mnt/UDISK/npu/yolo_test
echo PRE_FILES_VERIFIED
/etc/init.d/S99camerartsp stop
G2D_DUMP=/mnt/UDISK/npu/g2d-input.bin /mnt/UDISK/npu/benchmark_preprocess; echo CAMERA_FIXTURE_BENCH_EXIT=$?
PROFILE_RANDOM=1 /mnt/UDISK/npu/benchmark_preprocess; echo RANDOM_BENCH_EXIT=$?
for PRE_BACKEND in reference integer neon g2d g2d-rgb; do NPU_PREPROCESS=$PRE_BACKEND NPU_TEST_NV21=/mnt/UDISK/npu/busstop-640x480.nv21 /mnt/UDISK/npu/yolo_test; PRE_RC=$?; echo NPU_BACKEND=$PRE_BACKEND RESULT=$PRE_RC; done
/etc/init.d/S99camerartsp start
sleep 5; cat /run/camera-rtsp.json; dmesg | tail -20
