# Board and bridge components

Source snapshot included with Depth Studio on 2026-11-27:

- `Camera/v851s-camera/`: V851S CSI capture, hardware H.264/RTSP, timestamp metadata, preprocessing/NPU integrations, build/deploy scripts, board services and MediaMTX bridge configuration.
- `VL53L8CX_TOF/check_tof/`: ToF board reader, ST driver, UART/HTTP bridge, camera encoding/Wi-Fi/telemetry APIs and associated tests. Original repository: https://github.com/DangTinhPat/check_tof.
- `Firmware/board_serial.py`: UART helper imported by camera deployment tools.

The directory hierarchy preserves the relative imports expected by the source. Source files and tests are included; build outputs, runtime logs, captures and unrelated deployed NPU model files are excluded. NPU integrations reference their own external models and SDKs; those models are not needed by the DELTAR runner.

The Allwinner/Tina SDK, ARM toolchain, vendor ISP/Cedar/NPU libraries and board firmware are external build prerequisites; they are not bundled here. See camera build scripts and original component README files for required locations. In particular `Camera/v851s-camera/build.sh` expects the corresponding firmware SDK tree under `components/Firmware` (or configure the SDK paths in the script/environment). This source snapshot is not a self-contained firmware SDK.

`VL53L8CX_TOF/check_tof/v851s/start_web.sh` references the existing local Docker image `lumi-cuvslam:17.0.1`. For a PC that does not have it, the bridge Python server uses standard-library modules and can be run directly:

```bash
cd components/VL53L8CX_TOF/check_tof/gui
mkdir -p ../v851s/logs
TOF_LOG_PATH=../v851s/logs/board.log \
TOF_PORT_CONFIG=../v851s/logs/serial-selection.json \
TOF_SERIAL_PORT=/dev/ttyACM0 python3 server.py
```

Set the serial port to the actual board. Only one UART reader should own the port. The bridge sends commands to the board; review the source and board service configuration before connecting a different board. Start MediaMTX with `bash components/Camera/v851s-camera/bridge/start.sh` from repository root. Its source is updated by the camera discovery/bridge logic. Depth Studio itself runs from repository root as documented in the main README.

Preserve the licenses shipped in each vendor directory. DELTAR's original source and its GPLv3 license are under `vendor/deltar/`. The datasets/model in `deltar/` come from the author-provided downloads; see the upstream project for their applicable usage terms. This repository does not grant new rights to third-party assets.
