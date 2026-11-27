#pragma once
#include "yolo_core.h"

// Optional hardware experiment. Buffers are allocated once, not per frame.
class YoloG2d {
public:
    ~YoloG2d() { close(); }
    bool open(bool direct_rgb=false);
    void close();
    int process(const unsigned char *y,const unsigned char *vu,int w,int h,int ys,int vs,
                int full,unsigned char *out,Letterbox *lb);
private:
    int fd=-1;
    bool ion_open=false;
    bool direct_rgb=false;
    unsigned char *source=nullptr,*destination=nullptr;
};
