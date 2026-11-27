/etc/init.d/S99camerartsp stop
cat /proc/meminfo
ls /sys/kernel/debug/ion/heaps
ls /sys/kernel/debug/ion/clients
sync
(sleep 2; reboot -f) >/dev/null 2>&1 </dev/null & true
