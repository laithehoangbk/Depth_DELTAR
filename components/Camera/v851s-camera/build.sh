#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="$(cd "$HERE/../.." && pwd)"
SDK_ROOT="${SDK_ROOT:-$PROJECT/Firmware/sdk-storage/environment/rootfs/root/tina-v853-docker}"
TOOLCHAIN_BIN="${TOOLCHAIN_BIN:-$SDK_ROOT/prebuilt/rootfsbuilt/arm/toolchain-sunxi-musl-gcc-830/toolchain/bin}"
CC="$TOOLCHAIN_BIN/arm-openwrt-linux-gcc"
STAGING_DIR="${STAGING_DIR:-$SDK_ROOT/out/v851s/lizard/openwrt/staging_dir/target}"
export STAGING_DIR
LIB="$STAGING_DIR/usr/lib/eyesee-mpp"
HEADERS="$SDK_ROOT/platform/allwinner/eyesee-mpp/middleware/sun8iw21/media/LIBRARY/libisp/include/V4l2Camera"
[[ -x "$CC" && -f "$HEADERS/sunxi_camera_v2.h" && -f "$LIB/libISP.a" ]] || {
    echo 'Missing Tina compiler, ISP header or libraries; set SDK_ROOT/TOOLCHAIN_BIN/STAGING_DIR.' >&2
    exit 1
}
mkdir -p "$HERE/build"
"$CC" -std=c11 -Os -Wall -Wextra -Werror -I"$STAGING_DIR/usr/include" \
    "$HERE/uart_file.c" -L"$STAGING_DIR/usr/lib" -lz -o "$HERE/build/uart_file"
"$TOOLCHAIN_BIN/arm-openwrt-linux-strip" "$HERE/build/uart_file"
"$CC" -std=c11 -Os -Wall -Wextra -Werror -ffunction-sections -fdata-sections \
    -I"$HEADERS" "$HERE/camera_capture.c" -o "$HERE/build/camera_capture" \
    -L"$LIB" -L"$STAGING_DIR/usr/lib" -Wl,--gc-sections \
    -Wl,--start-group -lISP -lisp_dev -lisp_ini -liniparser \
    -lisp_ae -lisp_af -lisp_afs -lisp_awb -lisp_base -lisp_gtm -lisp_iso \
    -lisp_math -lisp_md -lisp_pltm -lisp_rolloff -llog -Wl,--end-group \
    -lglog -lstdc++ -lpthread -lm -ldl
"$TOOLCHAIN_BIN/arm-openwrt-linux-strip" "$HERE/build/camera_capture"
file "$HERE/build/camera_capture"
"$TOOLCHAIN_BIN/arm-openwrt-linux-readelf" -d "$HERE/build/camera_capture" | sed -n '/NEEDED/p'

CEDAR="$SDK_ROOT/platform/allwinner/eyesee-mpp/middleware/sun8iw21/media/LIBRARY/libcedarc/include"
RTSP_SDK="$PROJECT/Firmware/V851S/Software/sunxi-mpp"
VIP="$PROJECT/Firmware/V851S/Software/BSP/openwrt/package/npu/viplite-driver"
# This firmware exposes the system ION/IOMMU heap, not a CMA heap. The SDK's
# prebuilt CdcIonUtil selects CMA; rebuild that SDK unit for this board ABI.
"$CC" -Os -DCONF_USE_IOMMU=1 -DCONF_KERNEL_VERSION_4_9 \
    -I"$CEDAR" -I"$CEDAR/../base/include" \
    -c "$CEDAR/../base/CdcIonUtil.c" -o "$HERE/build/cedar_ion_iommu.o"
# Override the vendor stream unit: it advertises an invalid, unused AAC track.
RTSP_SOURCE="$PROJECT/Firmware/V851S/Software/BSP/platform/allwinner/eyesee-mpp/system/private/rtsp"
RTSP_SOURCE="$RTSP_SOURCE" python3 "$HERE/patch_rtsp.py"
for rtsp_unit in MediaStream_video UnicastVideo_bounded TinySource_bounded GroupsockHelper_local; do
    "$TOOLCHAIN_BIN/arm-openwrt-linux-g++" -std=c++11 -Os -fno-rtti -DLOCALE_NOT_USED -DSOCKLEN_T=socklen_t \
        -I"$RTSP_SOURCE/IPCProgram/interface" -I"$RTSP_SOURCE/liveMedia/include" \
        -I"$RTSP_SOURCE/groupsock/include" -I"$RTSP_SOURCE/UsageEnvironment/include" \
        -I"$RTSP_SOURCE/BasicUsageEnvironment/include" \
        -c "$HERE/build/$rtsp_unit.cpp" -o "$HERE/build/$rtsp_unit.o"
done
"$CC" -std=c11 -Os -Wall -Wextra -Werror -DCAMERA_RTSP \
    -I"$HEADERS" -c "$HERE/camera_capture.c" -o "$HERE/build/camera_rtsp_capture.o"
bash "$HERE/build_preprocess.sh"
"$TOOLCHAIN_BIN/arm-openwrt-linux-g++" -std=c++11 -Os -Wall -Wextra -Werror \
    -isystem "$CEDAR" -I"$RTSP_SDK/include/rtsp" -I"$VIP/include" "$HERE/camera_rtsp.cpp" \
    "$HERE/build/yolo_core.o" "$HERE/build/yolo_g2d.o" "$HERE/yolo_viplite.cpp" \
    "$HERE/lane_core.cpp" "$HERE/lane_viplite.cpp" \
    "$HERE/trilitenet_viplite.cpp" \
    "$HERE/pinet_viplite.cpp" \
    "$HERE/build/camera_rtsp_capture.o" "$HERE/build/cedar_ion_iommu.o" "$HERE/build/MediaStream_video.o" "$HERE/build/UnicastVideo_bounded.o" "$HERE/build/TinySource_bounded.o" "$HERE/build/GroupsockHelper_local.o" -o "$HERE/build/camera_rtsp" \
    -L"$LIB" -L"$STAGING_DIR/usr/lib" -L"$RTSP_SDK/lib" -L"$VIP/lib" -lVIPlite -lVIPuser -Wl,--gc-sections \
    -Wl,--start-group -lTinyServer -lvencoder -lvenc_codec -lvenc_base \
    -lMemAdapter -lVE -lcdc_base -lion \
    -lISP -lisp_dev -lisp_ini -liniparser -lisp_ae -lisp_af -lisp_afs \
    -lisp_awb -lisp_base -lisp_gtm -lisp_iso -lisp_math -lisp_md -lisp_pltm \
    -lisp_rolloff -llog -Wl,--end-group -lglog -lpthread -lm -ldl -lz
"$TOOLCHAIN_BIN/arm-openwrt-linux-strip" "$HERE/build/camera_rtsp"
file "$HERE/build/camera_rtsp"
