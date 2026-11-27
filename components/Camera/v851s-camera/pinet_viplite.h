#pragma once
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include "yolo_viplite.h"

struct PinetPoint { int x; int y; };
struct PinetLane { int count; PinetPoint points[256]; };

class PinetViplite {
public:
    ~PinetViplite() { close(); }
    bool open(const char *path);
    void close();
    int process(const unsigned char *y, const unsigned char *vu, int w, int h,
                int ys, int vs, int full, YoloTiming &timing);
    int process_chw(const unsigned char *chw, YoloTiming &timing);
    void draw_nv21(unsigned char *y, unsigned char *vu, int w, int h, int stride) const;
    const PinetLane *lanes() const { return lanes_; }
    int lane_count() const { return lane_count_; }
    const char *error() const { return error_; }
private:
    bool create_buffer(unsigned index);
    int run_inference(YoloTiming &timing);
    bool initialized_=false, prepared_=false;
    vip_network network_=nullptr;
    vip_buffer buffers_[4]={};
    unsigned char *data_[4]={};
    void *mapped_model_=nullptr;
    size_t mapped_size_=0;
    float scales_[3]={};
    int zeros_[3]={};
    unsigned output_buffers_[3]={};
    char error_[160]={};
    PinetLane lanes_[12]={};
    int lane_count_=0;
};
