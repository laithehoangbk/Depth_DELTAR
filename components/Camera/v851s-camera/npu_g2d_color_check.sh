wget -O /mnt/UDISK/npu/benchmark_preprocess http://10.10.60.13:8521/benchmark_preprocess > /tmp/preprofile-download.log 2>&1 && chmod 755 /mnt/UDISK/npu/benchmark_preprocess
wget -O /mnt/UDISK/npu/yolo_test http://10.10.60.13:8521/yolo_test > /tmp/preprofile-download.log 2>&1 && chmod 755 /mnt/UDISK/npu/yolo_test
/etc/init.d/S99camerartsp stop
PROFILE_RANDOM=1 PROFILE_PACK_ONLY=1 /mnt/UDISK/npu/benchmark_preprocess; echo PACK_RANDOM_EXIT=$?
PROFILE_COLOR_ONLY=1 /mnt/UDISK/npu/benchmark_preprocess; echo COLOR_CHECK_EXIT=$?
/mnt/UDISK/npu/benchmark_preprocess; echo FINAL_BENCH_EXIT=$?
NPU_PREPROCESS=g2d-rgb NPU_TEST_NV21=/mnt/UDISK/npu/busstop-640x480.nv21 /mnt/UDISK/npu/yolo_test; echo FINAL_RGB_NPU_EXIT=$?
/etc/init.d/S99camerartsp start
