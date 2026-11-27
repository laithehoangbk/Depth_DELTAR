#pragma once
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif
typedef struct { float x1, y1, x2, y2, score; } PersonBox;
typedef struct { float ratio; int left, top, width, height; } Letterbox;
typedef struct { const uint8_t *data; int channels, grid; float scale; int zero; } YoloTensor;
enum { YOLO_PRE_AUTO=0, YOLO_PRE_REFERENCE=1, YOLO_PRE_INTEGER=2, YOLO_PRE_NEON=3 };
int yolo_preprocess_sized(const uint8_t *y,const uint8_t *vu,int width,int height,
                          int ys,int vs,int full,uint8_t *out,Letterbox *lb,int size,int mode);
int yolo_postprocess_model(const YoloTensor tensors[6],const Letterbox *lb,
                          PersonBox *boxes,int capacity,int size,int classes);
void yolo_draw_nv21_label(uint8_t *y,uint8_t *vu,int width,int height,int stride,
                         const PersonBox *boxes,int count,int sign);
/* Pack an already resized 320x240 NV21 image into the model letterbox. */
int yolo_pack_nv21_320(const uint8_t *y,const uint8_t *vu,int full,uint8_t *out);
int yolo_preprocess_mode(const uint8_t *y, const uint8_t *vu, int width, int height,
                        int y_stride, int vu_stride, int full_range,
                        uint8_t *output, Letterbox *letterbox, int mode);

/* Input is camera NV21; output is planar RGB UINT8, exactly 320*320*3 bytes. */
int yolo_preprocess(const uint8_t *y, const uint8_t *vu, int width, int height,
                    int y_stride, int vu_stride, int full_range,
                    uint8_t *output, Letterbox *letterbox);
int yolo_postprocess(const YoloTensor tensors[6], const Letterbox *letterbox,
                     PersonBox *boxes, int capacity);
void yolo_draw_nv21(uint8_t *y, uint8_t *vu, int width, int height, int stride,
                    const PersonBox *boxes, int count);
#ifdef __cplusplus
}
#endif
