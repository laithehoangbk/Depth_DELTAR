printf 'person\n' > /etc/camera-rtsp.detector
rm -f /mnt/UDISK/npu/clrnet.nb
wget -O /mnt/UDISK/npu/clrnet.nb http://10.10.60.13:8522/clrnet-original.nb >/tmp/lane-download.log 2>&1
md5sum /mnt/UDISK/npu/clrnet.nb
sync
