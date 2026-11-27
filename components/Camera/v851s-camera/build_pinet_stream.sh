#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="$(cd "$HERE/../.." && pwd)"
SDK_ROOT="${SDK_ROOT:-$PROJECT/Firmware/sdk-storage/environment/rootfs/root/tina-v853-docker}"
TOOLCHAIN_BIN="${TOOLCHAIN_BIN:-$SDK_ROOT/prebuilt/rootfsbuilt/arm/toolchain-sunxi-musl-gcc-830/toolchain/bin}"
STAGING_DIR="${STAGING_DIR:-$SDK_ROOT/out/v851s/lizard/openwrt/staging_dir/target}"
export STAGING_DIR
VIP="$PROJECT/Firmware/V851S/Software/BSP/openwrt/package/npu/viplite-driver"
OUT="$HERE/build/pinet-video"
mkdir -p "$OUT"
"$TOOLCHAIN_BIN/arm-openwrt-linux-g++" -std=c++11 -Os -Wall -Wextra -Werror \
    -I"$VIP/include" -I"$STAGING_DIR/usr/include" \
    "$HERE/pinet_stream_server.cpp" "$HERE/pinet_viplite.cpp" \
    -L"$VIP/lib" -L"$STAGING_DIR/usr/lib/eyesee-mpp" -L"$STAGING_DIR/usr/lib" \
    -lVIPlite -lVIPuser -lion -llog -lglog -lpthread -ldl -lm \
    -o "$OUT/pinet_stream_server"
"$TOOLCHAIN_BIN/arm-openwrt-linux-strip" "$OUT/pinet_stream_server"
file "$OUT/pinet_stream_server"
