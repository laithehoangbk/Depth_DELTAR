#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="$(cd "$HERE/../.." && pwd)"
SDK_ROOT="${SDK_ROOT:-$PROJECT/Firmware/sdk-storage/environment/rootfs/root/tina-v853-docker}"
TOOLCHAIN_BIN="${TOOLCHAIN_BIN:-$SDK_ROOT/prebuilt/rootfsbuilt/arm/toolchain-sunxi-musl-gcc-830/toolchain/bin}"
export STAGING_DIR="${STAGING_DIR:-$SDK_ROOT/out/v851s/lizard/openwrt/staging_dir/target}"
VIP="$PROJECT/Firmware/V851S/Software/BSP/openwrt/package/npu/viplite-driver"
mkdir -p "$HERE/build/lane-recheck"
"$TOOLCHAIN_BIN/arm-openwrt-linux-g++" -std=c++11 -Os -Wall -Wextra -Werror \
    -I"$VIP/include" "$HERE/lane_probe.cpp" "$HERE/lane_core.cpp" "$HERE/lane_viplite.cpp" \
    -L"$VIP/lib" -lVIPlite -lVIPuser -o "$HERE/build/lane-recheck/lane_probe"
"$TOOLCHAIN_BIN/arm-openwrt-linux-strip" "$HERE/build/lane-recheck/lane_probe"
"$TOOLCHAIN_BIN/arm-openwrt-linux-g++" -std=c++11 -Os -Wall -Wextra -Werror \
    -I"$VIP/include" "$HERE/npu_graph_probe.cpp" -L"$VIP/lib" -lVIPlite -lVIPuser \
    -o "$HERE/build/lane-recheck/npu_graph_probe"
"$TOOLCHAIN_BIN/arm-openwrt-linux-strip" "$HERE/build/lane-recheck/npu_graph_probe"
