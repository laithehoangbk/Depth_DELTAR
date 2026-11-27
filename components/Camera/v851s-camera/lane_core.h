#pragma once
#include <stdint.h>

struct LanePoint { float x, y; };
struct LaneLine { float score; int prior, count; LanePoint points[72]; };
extern "C" {
// NV21 -> cropped, bilinear-resized BGR CHW bytes (800*320*3).
int lane_preprocess(const uint8_t *y, const uint8_t *vu, int w, int h,
                    int ys, int vs, int full, uint8_t *out);
int lane_decode(const float *predictions, int w, int h, LaneLine *lanes, int capacity);
int lane_postprocess(const uint8_t *raw, float scale, int zero, int w, int h,
                     LaneLine *lanes, int capacity);
void lane_draw_nv21(uint8_t *y, uint8_t *vu, int w, int h, int stride,
                    const LaneLine *lanes, int count);
}
