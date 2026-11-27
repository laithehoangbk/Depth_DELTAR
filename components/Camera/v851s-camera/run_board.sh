#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="$(cd "$HERE/../.." && pwd)"
CAMERA_PORT="${CAMERA_PORT:-$(readlink -f /dev/serial/by-id/usb-1a86_USB_Single_Serial_5B90002943-if00)}"
[[ -c "$CAMERA_PORT" ]] || { echo "V851S serial device unavailable; set CAMERA_PORT." >&2; exit 1; }
BRIDGE_RUNNING="$(docker inspect -f '{{.State.Running}}' v851s-tof-web 2>/dev/null || true)"
restore_bridge() {
    if [[ "$BRIDGE_RUNNING" == true ]]; then docker start v851s-tof-web >/dev/null; fi
}
trap restore_bridge EXIT
if [[ "$BRIDGE_RUNNING" == true ]]; then docker stop v851s-tof-web >/dev/null; fi
docker run --rm -i --user 0:0 --device="$CAMERA_PORT" \
    -e CAMERA_PORT="$CAMERA_PORT" -e CAMERA_ACTION="${CAMERA_ACTION:-inspect}" \
    -e CAMERA_BOARD_SCRIPT="${CAMERA_BOARD_SCRIPT:-board_commands.sh}" \
    -e CAMERA_UPDATE_URL="${CAMERA_UPDATE_URL:-http://10.10.60.13:8520/camera_rtsp}" \
    -v "$PROJECT:/workspace" -w /workspace/Camera/v851s-camera \
    --entrypoint python3 lumi-cuvslam:17.0.1 board_camera.py
