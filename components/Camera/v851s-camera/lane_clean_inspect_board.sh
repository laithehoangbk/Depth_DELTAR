rm -f /mnt/UDISK/npu/camera_rtsp.lane.new /mnt/UDISK/npu/camera_rtsp.mmap.new /mnt/UDISK/npu/camera_rtsp.lowmem.new
rm -f /mnt/UDISK/npu/supervise.lane.new /mnt/UDISK/npu/clrnet-hang-kernel.log
printf 'person\n' > /etc/camera-rtsp.detector
df -h /mnt/UDISK
dmesg | grep -E 'hang|idle|DMA|pc=|PC |FE |SH |NN |state|reg ' | tail -55
