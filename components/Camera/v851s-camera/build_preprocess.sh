#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="$(cd "$HERE/../.." && pwd)"
SDK_ROOT="${SDK_ROOT:-$PROJECT/Firmware/sdk-storage/environment/rootfs/root/tina-v853-docker}"
TOOLCHAIN_BIN="${TOOLCHAIN_BIN:-$SDK_ROOT/prebuilt/rootfsbuilt/arm/toolchain-sunxi-musl-gcc-830/toolchain/bin}"
export STAGING_DIR="${STAGING_DIR:-$SDK_ROOT/out/v851s/lizard/openwrt/staging_dir/target}"
CXX="$TOOLCHAIN_BIN/arm-openwrt-linux-g++"
LIB="$STAGING_DIR/usr/lib/eyesee-mpp"
ION="$STAGING_DIR/usr/include/eyesee-mpp/system/public/libion/include"
mkdir -p "$HERE/build/include/linux" "$HERE/build/npu-deploy"
# Export only this UAPI header, not kernel-internal include paths.
cp "$SDK_ROOT/kernel/linux-4.9/include/linux/g2d_driver.h" "$HERE/build/include/linux/"
FLAGS=(-std=c++11 -O2 -mcpu=cortex-a7 -mfpu=neon-vfpv4 -Wall -Wextra -Werror)
"$CXX" "${FLAGS[@]}" -c "$HERE/yolo_core.cpp" -o "$HERE/build/yolo_core.o"
"$CXX" "${FLAGS[@]}" -I"$HERE/build/include" -I"$ION" -I"$TOOLCHAIN_BIN/../include" \
    -c "$HERE/yolo_g2d.cpp" -o "$HERE/build/yolo_g2d.o"
"$CXX" "${FLAGS[@]}" "$HERE/benchmark_preprocess.cpp" "$HERE/build/yolo_core.o" "$HERE/build/yolo_g2d.o" \
    -L"$LIB" -L"$STAGING_DIR/usr/lib" -lion -llog -lglog -lpthread -ldl -lm \
    -o "$HERE/build/npu-deploy/benchmark_preprocess"
"$TOOLCHAIN_BIN/arm-openwrt-linux-strip" "$HERE/build/npu-deploy/benchmark_preprocess"
