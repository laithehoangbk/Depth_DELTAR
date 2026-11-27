#include "yolo_g2d.h"
#include <cstddef>
#include <ion_memmanager.h>
#include <linux/g2d_driver.h>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <sys/ioctl.h>
#include <unistd.h>

bool YoloG2d::open(bool rgb) {
    close();
    direct_rgb=rgb;
    fd=::open("/dev/g2d",O_RDWR|O_CLOEXEC);
    if (fd<0) { std::perror("[ERROR] open /dev/g2d"); return false; }
    if (ion_memOpen()) { close(); return false; }
    ion_open=true;
    IonAllocAttr p={}; p.mLen=640*480*3/2; p.mAlign=4096;
    p.mIonHeapType=IonHeapType_IOMMU; p.mbSupportCache=1;
    source=ion_allocMem_extend(&p);
    p.mLen=direct_rgb?320*240*3:320*240*3/2; destination=ion_allocMem_extend(&p);
    if (!source || !destination) { close(); return false; }
    return true;
}
void YoloG2d::close() {
    if (source) { ion_freeMem(source); source=nullptr; }
    if (destination) { ion_freeMem(destination); destination=nullptr; }
    if (ion_open) { ion_memClose(); ion_open=false; }
    if (fd>=0) { ::close(fd); fd=-1; }
}
int YoloG2d::process(const unsigned char *y,const unsigned char *vu,int w,int h,int ys,int vs,
                    int full,unsigned char *out,Letterbox *lb) {
    if (fd<0 || !source || !destination || !y || !vu || !out || !lb || w!=640 || h!=480 || ys<w || vs<w) return -1;
    for (int row=0;row<h;++row) std::memcpy(source+row*w,y+row*ys,w);
    for (int row=0;row<h/2;++row) std::memcpy(source+w*h+row*w,vu+row*vs,w);
    if (ion_flushCache(source,640*480*3/2)) return -1;
    g2d_blt_h job={}; job.flag_h=G2D_BLT_NONE_H;
    auto &s=job.src_image_h; auto &d=job.dst_image_h;
    s.format=G2D_FORMAT_YUV420UVC_V1U1V0U0; // NV21
    s.width=640; s.height=480; s.clip_rect={0,0,640,480};
    s.gamut=G2D_BT601; s.color_range=full?COLOR_RANGE_0_255:COLOR_RANGE_16_235;
    s.mode=G2D_PIXEL_ALPHA; s.alpha=255; s.fd=ion_getMemMapFd(source);
    d.format=direct_rgb?G2D_FORMAT_RGB888:G2D_FORMAT_YUV420UVC_V1U1V0U0;
    d.width=320; d.height=240; d.clip_rect={0,0,320,240};
    d.gamut=G2D_BT601; d.color_range=direct_rgb?COLOR_RANGE_0_255:s.color_range;
    d.mode=G2D_PIXEL_ALPHA; d.alpha=255; d.fd=ion_getMemMapFd(destination);
    if (s.fd<0 || d.fd<0) return -1;
    if (ioctl(fd,G2D_CMD_BITBLT_H,&job)<0) { std::perror("[ERROR] G2D bitblt"); return -1; }
    if (ion_flushCache(destination,direct_rgb?320*240*3:320*240*3/2)) return -1;
    *lb={0.5f,0,40,640,480};
    if (!direct_rgb) return yolo_pack_nv21_320(destination,destination+320*240,full,out);
    std::memset(out,114,307200);
    for (int row=0;row<240;++row) for (int col=0;col<320;++col)
        for (int ch=0;ch<3;++ch) out[ch*102400+(row+40)*320+col]=destination[(row*320+col)*3+ch];
    return 0;
}
