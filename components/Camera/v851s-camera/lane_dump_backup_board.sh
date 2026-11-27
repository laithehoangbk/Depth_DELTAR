md5sum /viplite_hang_capture*.log
busybox tar -cf - /viplite_hang_capture*.log | busybox nc 10.10.60.13 8524
