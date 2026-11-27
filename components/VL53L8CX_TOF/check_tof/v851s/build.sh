#!/usr/bin/env bash
set -euo pipefail
SDK_ROOT="${SDK_ROOT:-/media/lth/Research/V851S-SDK/environment/rootfs/root/tina-v853-docker}"
TOOLCHAIN_BIN="${TOOLCHAIN_BIN:-$SDK_ROOT/prebuilt/rootfsbuilt/arm/toolchain-sunxi-musl-gcc-830/toolchain/bin}"
EXAMPLE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
COMPILER="${CC:-$TOOLCHAIN_BIN/arm-openwrt-linux-gcc}"
export STAGING_DIR="${STAGING_DIR:-$SDK_ROOT/out/staging_dir}"
mkdir -p "$EXAMPLE_DIR/build"
OUTPUT_FLAGS=(-DVL53L8CX_DISABLE_AMBIENT_PER_SPAD -DVL53L8CX_DISABLE_NB_SPADS_ENABLED
    -DVL53L8CX_DISABLE_SIGNAL_PER_SPAD -DVL53L8CX_DISABLE_RANGE_SIGMA_MM
    -DVL53L8CX_DISABLE_REFLECTANCE_PERCENT -DVL53L8CX_DISABLE_MOTION_INDICATOR)
"$COMPILER" "${OUTPUT_FLAGS[@]}" -std=gnu11 -Os -Wall -Wextra -Werror -I"$EXAMPLE_DIR/vendor" \
    "$EXAMPLE_DIR/main.c" "$EXAMPLE_DIR/vendor/vl53l8cx_api.c" \
    "$EXAMPLE_DIR/vendor/vl53l8cx_platform.c" \
    -o "$EXAMPLE_DIR/build/check_tof_v851s"
file "$EXAMPLE_DIR/build/check_tof_v851s"
