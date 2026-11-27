#pragma once
#include <cstddef>
#include "lane_core.h"
#include "yolo_viplite.h"

class LaneViplite {
public:
    ~LaneViplite() { close(); }
    bool open(const char *path);
    void close();
    int process(const unsigned char *y, const unsigned char *vu, int w, int h,
                int ys, int vs, int full, LaneLine *lanes, YoloTiming &timing);
private:
    bool buffer(bool output);
    bool initialized=false, prepared=false;
    vip_network network=nullptr;
    vip_buffer buffers[2]={};
    unsigned char *data[2]={};
    float scale=0;
    int zero=0;
    void *mapped_model=nullptr;
    size_t mapped_size=0;
};
