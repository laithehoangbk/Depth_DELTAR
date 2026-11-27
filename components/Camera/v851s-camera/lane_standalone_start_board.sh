/etc/init.d/S99camerartsp stop
wget -O /tmp/lane_probe http://10.10.60.13:8522/lane_probe
wget -O /tmp/lane-probe.nv21 http://10.10.60.13:8522/lane-probe.nv21
chmod 755 /tmp/lane_probe
cat /proc/meminfo
(ulimit -c 0; /tmp/lane_probe > /tmp/lane-probe.log 2>&1; echo $? > /tmp/lane-probe.rc) & true
