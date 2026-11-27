#pragma once
#include <cstddef>
#include <cstdint>
#include "yolo_viplite.h"

class TriLiteViplite {
public:
    ~TriLiteViplite() { close(); }
    bool open(const char *path);
    void close();
    int process(const unsigned char *y, const unsigned char *vu, int w, int h,
                int ys, int vs, int full, YoloTiming &timing);
    void draw_nv21(unsigned char *y, unsigned char *vu, int w, int h, int stride) const;
    int lane_pixels() const { return lane_pixels_; }
private:
    bool create_buffer(unsigned index);
    bool initialized_=false, prepared_=false;
    vip_network network_=nullptr;
    vip_buffer buffers_[4]={};
    unsigned char *data_[4]={};
    void *mapped_model_=nullptr;
    size_t mapped_size_=0;
    unsigned char lane_mask_[640*480]={};
    int lane_pixels_=0;
};
