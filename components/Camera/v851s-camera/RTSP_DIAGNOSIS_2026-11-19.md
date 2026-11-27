# RTSP interruption — 19/11/2026

Observed event at 09:18:24–09:18:44 Vietnam time (02:18:24–02:18:44 UTC):
MediaMTX reports upstream TCP timeout, then dial timeout to 10.10.60.168:8554,
followed by stream available/online. UART concurrently logs XRADIO TXRX retry
warnings, HT40 protection changes and later `miss interrupt!` warnings.

Camera process uptime after the event is ~3758 seconds: the camera process did not
restart in this interval. Camera reports 1280×720 at ~15 FPS, CPU ~16%, encode ~8 ms.
ToF remains live via UART. The latest ping sample was 8/8 replies, RTT 5–54 ms;
this is a post-recovery measurement, not a measurement during the outage.

This localizes this event to the upstream board/PC network path rather than an
isolated web rendering failure. It does not distinguish RF interference, AP behavior,
Wi-Fi firmware/driver or SDIO/interrupt causes. The numeric TX status is not decoded.
Do not infer a specific hardware fault from these logs alone.

Backend decoder timeout is 3 seconds and relay read timeout is 10 seconds. These
cause reconnects when the source stalls; lengthening them would delay reporting,
not restore missing frames. Other historical outages may have different causes.

Evidence: logs/rtsp-diagnosis-2026-11-19/{camera,tof,sync}.json,
uart-event.txt, relay-events.txt. No configuration changed during diagnosis.


## Subsequent DHCP/source selection fault

Later event: camera discovery/relay retained 10.10.60.181, while UART had observed
10.10.60.182 after a reboot. Both network interruption (new IP initially unreachable,
XRADIO retries) and a source-selection bug contributed to the outage. Failed UART
Wi-Fi polls retained an old IP; the fallback could overwrite a newer camera source
when its beacon aged beyond 15 seconds. The source now accepts a fallback only from
a connected, recent Wi-Fi poll whose observation time is newer than the last camera
beacon. A failed or older poll cannot revert the relay to an older DHCP address.

Wi-Fi reassociation restored reachability; the relay subsequently read .182 and the
PC decoded VGA at ~15 FPS. Three regression tests cover failed/older/newer UART poll
selection. 32 bridge and 22 Depth tests passed. Raw FFmpeg connection details are kept
in API error_detail; the visible message describes missing source/reconnection.
This does not fix underlying Wi-Fi driver or board-reboot instability.
Evidence: logs/rtsp-dhcp-fix-2026-11-19/verification.json.
