cat /tmp/lane-probe.log
cat /tmp/lane-probe.rc
cat /proc/meminfo
dmesg | grep -E 'npu|vip|Out of memory|Killed process' | tail -80
