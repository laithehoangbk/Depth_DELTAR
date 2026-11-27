#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="$(cd "$HERE/../.." && pwd)"
CAMERA_PORT="$(readlink -f /dev/serial/by-id/usb-1a86_USB_Single_Serial_5B90002943-if00)"
docker stop v851s-tof-web >/dev/null
trap 'docker start v851s-tof-web >/dev/null' EXIT
docker run --rm -i --user 0 --network host --device="$CAMERA_PORT" -e CAMERA_PORT="$CAMERA_PORT" -e CAMERA_SDIO_CLOCK="${CAMERA_SDIO_CLOCK:-0}" \
 -v "$PROJECT:/workspace" -w /workspace/Camera/v851s-camera \
 --entrypoint python3 lumi-cuvslam:17.0.1 observe_stream.py
