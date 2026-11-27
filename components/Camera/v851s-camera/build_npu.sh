#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="$(cd "$HERE/../.." && pwd)"
SDK_ROOT="${SDK_ROOT:-$PROJECT/Firmware/sdk-storage/environment/rootfs/root/tina-v853-docker}"
TOOLCHAIN_BIN="${TOOLCHAIN_BIN:-$SDK_ROOT/prebuilt/rootfsbuilt/arm/toolchain-sunxi-musl-gcc-830/toolchain/bin}"
export STAGING_DIR="${STAGING_DIR:-$SDK_ROOT/out/v851s/lizard/openwrt/staging_dir/target}"
VIP="$PROJECT/Firmware/V851S/Software/BSP/openwrt/package/npu/viplite-driver"
mkdir -p "$HERE/build/npu-deploy"
bash "$HERE/build_preprocess.sh"
"$TOOLCHAIN_BIN/arm-openwrt-linux-g++" -std=c++11 -O2 -Wall -Wextra -Werror \
    -I"$VIP/include" "$HERE/build/yolo_core.o" "$HERE/build/yolo_g2d.o" "$HERE/yolo_viplite.cpp" "$HERE/yolo_test.cpp" \
    -L"$VIP/lib" -L"$STAGING_DIR/usr/lib/eyesee-mpp" -L"$STAGING_DIR/usr/lib" \
    -lVIPlite -lVIPuser -lion -llog -lglog -lpthread -ldl -lm -o "$HERE/build/npu-deploy/yolo_test"
"$TOOLCHAIN_BIN/arm-openwrt-linux-strip" "$HERE/build/npu-deploy/yolo_test"
