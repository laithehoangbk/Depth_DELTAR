wget -O /mnt/UDISK/npu/profile_preprocess http://10.10.60.13:8521/profile_preprocess >/tmp/preprofile-download.log 2>&1 && chmod 755 /mnt/UDISK/npu/profile_preprocess
wget -O /mnt/UDISK/npu/profile-frame.nv21 http://10.10.60.13:8521/profile-frame.nv21 >>/tmp/preprofile-download.log 2>&1
md5sum /mnt/UDISK/npu/profile_preprocess /mnt/UDISK/npu/profile-frame.nv21
cat /run/camera-rtsp.json
/mnt/UDISK/npu/profile_preprocess; echo PROFILE_EXIT=$?
cat /run/camera-rtsp.json; cat /proc/cpuinfo; cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq
