/etc/init.d/S99camerartsp stop
rm -f /tmp/lane-hang.gz
test "$(md5sum /viplite_hang_capture_21cf3dd4_1302_b6fcc560.log | cut -d' ' -f1)" != ef113db201f6377384ecfb18be692dea || rm /viplite_hang_capture_21cf3dd4_1302_b6fcc560.log
test "$(md5sum /viplite_hang_capture_22bbdcc0_138f_b6f76560.log | cut -d' ' -f1)" != c50a5901d5eaf98e828c19099cb2b372 || rm /viplite_hang_capture_22bbdcc0_138f_b6f76560.log
test "$(md5sum /viplite_hang_capture_382e759_3b4_b6f16560.log | cut -d' ' -f1)" != 22dbb41504e460fdc23c331fa6bdc642 || rm /viplite_hang_capture_382e759_3b4_b6f16560.log
test "$(md5sum /viplite_hang_capture_38c00bd_3cf_b6f1f560.log | cut -d' ' -f1)" != c13f1dda545cc18a8fb5d30ba02a0a52 || rm /viplite_hang_capture_38c00bd_3cf_b6f1f560.log
test "$(md5sum /viplite_hang_capture_3eb62ff_440_b6f79560.log | cut -d' ' -f1)" != 0e56c46dd0ae68d1b1a121be7d785fcc || rm /viplite_hang_capture_3eb62ff_440_b6f79560.log
sync
df -h /mnt/UDISK
printf 'person\n' > /etc/camera-rtsp.detector
/etc/init.d/S99camerartsp start
cat /proc/meminfo
