#pragma once
#include "yolo_core.h"
#include "yolo_g2d.h"
#include <vip_lite.h>

struct YoloTiming { double preprocess_ms, infer_ms, postprocess_ms, npu_run_ms, cache_ms; };
class YoloViplite {
public:
    ~YoloViplite() { close(); }
    bool open(const char *path, bool sign=false);
    void close();
    int process(const unsigned char *y, const unsigned char *vu, int width, int height,
                int ys, int vs, int full, PersonBox *boxes, YoloTiming &timing);
    bool infer(YoloTiming &timing);
    bool dump(const char *prefix);
    int input_size() const { return model_size; }
    unsigned char *input() { return input_data; }
    const char *preprocessing() const { return backend_name; }
private:
    int model_size=320, class_count=80;
    int preprocess_mode=YOLO_PRE_AUTO;
    const char *backend_name="neon";
    bool use_g2d=false;
    YoloG2d g2d;
    bool buffer(bool output, unsigned index, vip_buffer &handle, unsigned char *&data, YoloTensor *tensor);
    bool initialized=false, prepared=false;
    vip_network network=nullptr;
    vip_buffer input_buffer=nullptr, outputs[6]={};
    unsigned char *input_data=nullptr, *output_data[6]={};
    YoloTensor tensors[6]={};
};
