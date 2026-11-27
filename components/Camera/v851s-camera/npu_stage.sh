for NPU_INIT in /etc/init.d/*tof*; do test ! -f "$NPU_INIT" || sh "$NPU_INIT" stop; done
/etc/init.d/S99camerartsp stop
mkdir -p /mnt/UDISK/npu
wget -O /mnt/UDISK/npu/yolov8s.nb.new http://10.10.60.13:8521/yolov8s.nb > /tmp/npu-download.log 2>&1; NPU_SUM=$(md5sum /mnt/UDISK/npu/yolov8s.nb.new); test "${NPU_SUM%% *}" = 6fa9f07febca64021ae14a1b7d1e3581 && mv /mnt/UDISK/npu/yolov8s.nb.new /mnt/UDISK/npu/yolov8s.nb; md5sum /mnt/UDISK/npu/yolov8s.nb
wget -O /mnt/UDISK/npu/yolo_test.new http://10.10.60.13:8521/yolo_test > /tmp/npu-download.log 2>&1; NPU_SUM=$(md5sum /mnt/UDISK/npu/yolo_test.new); test "${NPU_SUM%% *}" = 486f57fcbf42238abddcc66e98358321 && mv /mnt/UDISK/npu/yolo_test.new /mnt/UDISK/npu/yolo_test; md5sum /mnt/UDISK/npu/yolo_test
wget -O /mnt/UDISK/npu/busstop.bin.new http://10.10.60.13:8521/busstop.bin > /tmp/npu-download.log 2>&1; NPU_SUM=$(md5sum /mnt/UDISK/npu/busstop.bin.new); test "${NPU_SUM%% *}" = 15f228289dfc12ce242a1227f2181240 && mv /mnt/UDISK/npu/busstop.bin.new /mnt/UDISK/npu/busstop.bin; md5sum /mnt/UDISK/npu/busstop.bin
chmod 755 /mnt/UDISK/npu/yolo_test
NPU_TEST_INPUT=/mnt/UDISK/npu/busstop.bin NPU_DUMP=1 /mnt/UDISK/npu/yolo_test > /mnt/UDISK/npu/smoke.log 2>&1; NPU_RC=$?; cat /mnt/UDISK/npu/smoke.log; echo NPU_RESULT=$NPU_RC
cat /proc/meminfo
