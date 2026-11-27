#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
IMAGE='bluenviron/mediamtx:1.21.3@sha256:59e43552f3be43695b70c19424dc2a42fcec18075f88d91561a24ac5d70a586c'
if docker container inspect v851s-camera-bridge >/dev/null 2>&1; then
    docker start v851s-camera-bridge >/dev/null
else
    docker run -d --name v851s-camera-bridge --restart unless-stopped --network host \
        --read-only --cap-drop ALL --security-opt no-new-privileges \
        --log-opt max-size=5m --log-opt max-file=2 \
        --mount "type=bind,src=$HERE/mediamtx.yml,dst=/mediamtx.yml,readonly" "$IMAGE"
fi
