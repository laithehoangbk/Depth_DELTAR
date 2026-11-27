/etc/init.d/S99camerartsp stop
rm -f /mnt/UDISK/npu/clrnet-backbone-probe.nb
wget -O /mnt/UDISK/npu/clrnet-backbone-probe.nb http://10.10.60.13:8522/clrnet-first-head-probe.nb
wget -O /tmp/npu_graph_probe http://10.10.60.13:8522/npu_graph_probe
chmod 755 /tmp/npu_graph_probe
md5sum /mnt/UDISK/npu/clrnet-backbone-probe.nb
rm -f /tmp/npu-graph-probe.rc
(ulimit -c 0; /tmp/npu_graph_probe > /tmp/npu-graph-probe.log 2>&1; echo $? > /tmp/npu-graph-probe.rc) & true
