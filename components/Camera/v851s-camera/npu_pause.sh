NPU_TOF=$(pidof check_tof_v851s); test -z "$NPU_TOF" || kill -STOP $NPU_TOF; printf '%s\n' "$NPU_TOF" > /run/npu-tof-paused.pid
/etc/init.d/S99camerartsp stop; cat /proc/meminfo | head -5; mkdir -p /mnt/UDISK/npu
