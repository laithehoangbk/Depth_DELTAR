# Wi-Fi & System monitoring — 19/11/2026

Web: http://localhost:8525/system. Existing site design and data bridges reused.
No extra UART reader, RTSP reader or new third-party package was introduced.

## Changes

- Bridge serializes CPU/memory/network/temperature/storage/camera/kernel diagnostics
  on the existing UART worker. Five-second polling, bounded event history, stale age.
  CPU is computed from two `/proc/stat` samples (guest counters excluded). RAM used
  is MemTotal minus MemAvailable. Missing optional values remain null.
- Device shell lacks `head`; CPU is read using shell built-ins. Console command lines
  are split below 400 characters. Echo is disabled for the read group and restored in
  finally, while ToF records continue to be parsed. Kernel warnings are taken directly
  from the live UART parser, avoiding dmesg replay/duplication in the live board log.
- PC background monitoring polls cached APIs; pings board and gateway independently.
  IP validation and argv subprocess invocation prevent shell command injection.
  RTT/loss statistics hold 60 board ICMP samples, reset on IP change. Charts hold
  120 readings. A missing ping utility is an error/unknown, not inferred packet loss.
- Wi-Fi form proxies the existing validated WPA2 save/connect API. Added reassociate
  action preserving the saved credentials. Scan results are collected after 3 seconds,
  without a blocking sleep in the UART worker. Saved configuration is synced to disk.
- Page shows independent board/USB/ping/RTSP/ToF status, stale metrics, resource charts,
  kernel warnings, reboot events and a downloadable diagnostic JSON.
- Summary logs are stored in outputs/system-diagnostics.jsonl every ~15 seconds or
  on state change, rotated at 2 MiB × up to 4 files. Password/PSK excluded.

## Validation

- 28 bridge tests and 22 Depth tests pass, including telemetry parsing, CPU/rate
  calculations, reboot and event handling, delayed scan, preserving saved credentials,
  continued ToF parsing during failures, ICMP validation, failure reporting, bounded
  histories, Wi-Fi proxy errors, malformed/oversized requests and foreign-origin rejection.
- JavaScript and Python syntax checks pass; every board command chunk passes sh -n.
- On real board: CPU ~31–34%, RAM available ~9–10 MiB, RSSI around -24 to -27 dBm,
  temperature ~67–68°C, CPU clock 912 MHz, camera ~15 FPS. These are observations,
  not guarantees or calibrated hardware accuracy claims. Signal_poll NOISE=9999 is
  treated as unsupported and shown as null, not a physical noise measurement.
- Real scan returned SSIDs with RSSI/frequency. Refresh and reassociate accepted and
  completed; the saved network remained GOFA. No credentials were re-entered or
  replaced in the real-board test; save/connect reused the existing tested path.
- Ten monitor samples over ~20 seconds had fresh UART telemetry and live ToF throughout.
  CPU last 31.4%, available memory 9800 KiB, RSSI -27 dBm. Evidence:
  outputs/system-test-2026-11-19/{samples,summary}.json.
- Real browser displayed live values, downloadable JSON completed. Desktop and
  390-pixel phone layout checked; phone scrollWidth=viewport width=390, no overflow.
  Screenshots: ../output/playwright/system-monitor.png and system-monitor-mobile.png.
- The observed network instability persists. Board RSSI is strong at the sampled
  times, but kernel TXRX retries / miss-interrupt warnings and board reboots remain.
  Dashboard makes these visible; it does not claim to repair the radio/driver issue.

## Runtime

Backend: server.py + system_monitor.py on PC; telemetry.py + wifi.py in existing
v851s-tof-web container. Old UI at 8515 remains paused while its APIs stay active.
Camera/ToF firmware and encoder parameters were not changed by this dashboard task.
RAM history resets on PC-server restart; rotating summary files remain.

A late serial fault left ToF/console unreadable while video and embedded ToF metadata
continued over RTSP. A USB-bridge reset alone did not restore UART. Explicit host
line-coding changes 9600 → 115200 restored 15 ToF frames/second and console markers.
The bridge now forces that sequence once at port open (20 ms), then flushes startup
bytes. This is host serial configuration, not a board reboot. Exact cause of the
initial UART fault is not established. This is separate from RTSP/Wi-Fi outages.
