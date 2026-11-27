cat /tmp/npu-graph-probe.log
cat /tmp/npu-graph-probe.rc
ps | grep npu_graph_probe
dmesg | grep -E 'hardware hang|going to idle|Out of memory|Killed process' | tail -8
