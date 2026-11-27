#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SDK_ROOT="${SDK_ROOT:-$HERE/../../Firmware/sdk-storage/environment/rootfs/root/tina-v853-docker}"
STAGING_DIR="$SDK_ROOT/out/v851s/lizard/openwrt/staging_dir/target"
export STAGING_DIR
TOOLCHAIN="$SDK_ROOT/prebuilt/rootfsbuilt/arm/toolchain-sunxi-musl-gcc-830/toolchain/bin"
IW_DIR="$HERE/build/iw-5.9-8fab0c9e"
if [[ ! -d "$IW_DIR" ]]; then
    tar -xf "$SDK_ROOT/openwrt/dl/iw-5.9-8fab0c9e.tar.xz" -C "$HERE/build"
    for patchfile in "$SDK_ROOT"/openwrt/openwrt/package/network/utils/iw/patches/*.patch; do
        patch -s -d "$IW_DIR" -p1 < "$patchfile"
    done
fi
printf 'const char iw_version[] = "5.9-8fab0c9e-v851s";\n' > "$IW_DIR/version.c"
printf '#!/bin/sh\n' > "$IW_DIR/version.sh"
chmod +x "$IW_DIR/version.sh"
make -C "$IW_DIR" -j4 CC="$TOOLCHAIN/arm-openwrt-linux-gcc" \
    CFLAGS="-Os -I$STAGING_DIR/usr/include/libnl-tiny -DCONFIG_LIBNL20 -D_GNU_SOURCE -ffunction-sections -fdata-sections" \
    LDFLAGS="-L$STAGING_DIR/usr/lib -Wl,--gc-sections" NL1FOUND= NL2FOUND=Y \
    NLLIBNAME=libnl-tiny LIBS='-lm -lnl-tiny' V=1
cp "$IW_DIR/iw" "$HERE/build/iw"
"$TOOLCHAIN/arm-openwrt-linux-strip" "$HERE/build/iw"
