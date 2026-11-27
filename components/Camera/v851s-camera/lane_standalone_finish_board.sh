cat /tmp/lane-probe.log
cat /tmp/lane-probe.rc
ps | grep lane_probe
dmesg | grep -E 'hardware hang|going to idle|Out of memory|Killed process|failed to|VIP.*error' | tail -20
