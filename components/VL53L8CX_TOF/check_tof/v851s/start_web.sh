#!/usr/bin/env bash
set -euo pipefail
WORKSPACE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
mkdir -p "$WORKSPACE/check_tof/v851s/logs"
docker run --detach --name v851s-tof-web --restart unless-stopped --init --user 0:0 \
    --network host --device-cgroup-rule 'c 166:* rw' \
    --mount type=bind,src=/dev,dst=/host-dev,readonly \
    --env TOF_SERIAL_PORT=/host-dev/serial/by-id/usb-1a86_USB_Single_Serial_5B90002943-if00 \
    --mount "type=bind,src=$WORKSPACE,dst=/workspace,readonly" \
    --mount "type=bind,src=$WORKSPACE/check_tof/v851s/logs,dst=/logs" \
    --workdir /workspace/check_tof/gui --entrypoint python3 \
    lumi-cuvslam:17.0.1 /workspace/check_tof/gui/server.py
printf 'Web: http://localhost:8515\nLogs: docker logs v851s-tof-web\n'
