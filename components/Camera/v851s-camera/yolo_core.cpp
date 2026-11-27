#include "yolo_core.h"
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <vector>
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif

namespace {
uint8_t clip(int n) { return static_cast<uint8_t>(std::max(0, std::min(255, n))); }
void rgb(const uint8_t *y, const uint8_t *vu, int x, int row, int ys, int vs,
         bool full, float out[3]) {
    int c = std::max(0, int(y[row * ys + x]) - (full ? 0 : 16));
    int v = int(vu[(row / 2) * vs + (x & ~1)]) - 128;
    int u = int(vu[(row / 2) * vs + (x & ~1) + 1]) - 128;
    if (full) {
        out[0] = clip((256*c + 359*v + 128) >> 8);
        out[1] = clip((256*c - 88*u - 183*v + 128) >> 8);
        out[2] = clip((256*c + 454*u + 128) >> 8);
    } else {
        out[0] = clip((298*c + 409*v + 128) >> 8);
        out[1] = clip((298*c - 100*u - 208*v + 128) >> 8);
        out[2] = clip((298*c + 516*u + 128) >> 8);
    }
}
float overlap(const PersonBox &a, const PersonBox &b) {
    float inter = std::max(0.f, std::min(a.x2,b.x2)-std::max(a.x1,b.x1)) *
                  std::max(0.f, std::min(a.y2,b.y2)-std::max(a.y1,b.y1));
    float area = (a.x2-a.x1)*(a.y2-a.y1) + (b.x2-b.x1)*(b.y2-b.y1) - inter;
    return inter / std::max(area, 1e-9f);
}
void pixel(uint8_t *y, uint8_t *vu, int w, int h, int stride, int x, int row) {
    if (x < 0 || row < 0 || x >= w || row >= h) return;
    y[row*stride+x] = 150;
    vu[(row/2)*stride+(x&~1)] = 21;
    vu[(row/2)*stride+(x&~1)+1] = 44;
}
// Compact 3x5 font for digits and the person/sign labels beside each box.
const uint16_t glyphs[] = {31599,11415,29671,29647,23497,31183,31215,29257,31727,31695};
void label(uint8_t *y, uint8_t *vu, int w, int h, int stride, int x, int row, float score, bool sign) {
    char text[16]; std::snprintf(text,sizeof(text),"%s %.2f",sign?"sign":"p",score);
    for (int i=0; text[i]; ++i) {
        uint16_t bits = text[i]>='0' && text[i]<='9' ? glyphs[text[i]-'0'] :
                        text[i]=='.' ? 2 : text[i]=='p' ? 31652 : text[i]=='s' ? 31183 : text[i]=='i' ? 9362 : text[i]=='g' ? 31567 : text[i]=='n' ? 23405 : 0;
        for (int r=0; r<5; ++r) for (int c=0; c<3; ++c)
            if (bits & (1u << (14-r*3-c)))
                for (int dy=0; dy<2; ++dy) for (int dx=0; dx<2; ++dx)
                    pixel(y,vu,w,h,stride,x+i*8+c*2+dx,row+r*2+dy);
    }
}
}

namespace {
// Exact 2:1 bilinear: clip each source RGB first, then average its 2x2 block.
void integer_half(const uint8_t *y,const uint8_t *vu,int ys,int vs,bool full,uint8_t *out) {
    for (int row=0;row<240;++row) for (int col=0;col<320;++col) {
        int v=int(vu[row*vs+2*col])-128, u=int(vu[row*vs+2*col+1])-128;
        int chroma[3]={ (full?359:409)*v+128,
                        -(full?88:100)*u-(full?183:208)*v+128,
                        (full?454:516)*u+128 };
        int sums[3]={};
        for (int dy=0;dy<2;++dy) for (int dx=0;dx<2;++dx) {
            int c=std::max(0,int(y[(2*row+dy)*ys+2*col+dx])-(full?0:16))*(full?256:298);
            for (int ch=0;ch<3;++ch) sums[ch]+=clip((c+chroma[ch])>>8);
        }
        for (int ch=0;ch<3;++ch) out[ch*102400+(row+40)*320+col]=(sums[ch]+2)>>2;
    }
}
#ifdef __ARM_NEON
uint8x8_t color8(int16x8_t y,int32x4_t lo,int32x4_t hi,int coefficient) {
    int32x4_t a=vmlal_n_s16(lo,vget_low_s16(y),coefficient);
    int32x4_t b=vmlal_n_s16(hi,vget_high_s16(y),coefficient);
    return vqmovun_s16(vcombine_s16(vshrn_n_s32(a,8),vshrn_n_s32(b,8)));
}
void neon_half(const uint8_t *y,const uint8_t *vu,int ys,int vs,bool full,uint8_t *out) {
    for (int row=0;row<240;++row) for (int col=0;col<320;col+=8) {
        uint8x8x2_t uv=vld2_u8(vu+row*vs+2*col);
        int16x8_t v=vsubq_s16(vreinterpretq_s16_u16(vmovl_u8(uv.val[0])),vdupq_n_s16(128));
        int16x8_t u=vsubq_s16(vreinterpretq_s16_u16(vmovl_u8(uv.val[1])),vdupq_n_s16(128));
        int32x4_t lo[3],hi[3];
        lo[0]=vmlal_n_s16(vdupq_n_s32(128),vget_low_s16(v),full?359:409);
        hi[0]=vmlal_n_s16(vdupq_n_s32(128),vget_high_s16(v),full?359:409);
        lo[1]=vmlal_n_s16(vmlal_n_s16(vdupq_n_s32(128),vget_low_s16(u),full?-88:-100),vget_low_s16(v),full?-183:-208);
        hi[1]=vmlal_n_s16(vmlal_n_s16(vdupq_n_s32(128),vget_high_s16(u),full?-88:-100),vget_high_s16(v),full?-183:-208);
        lo[2]=vmlal_n_s16(vdupq_n_s32(128),vget_low_s16(u),full?454:516);
        hi[2]=vmlal_n_s16(vdupq_n_s32(128),vget_high_s16(u),full?454:516);
        int16x8_t luminance[4];
        for (int dy=0;dy<2;++dy) {
            uint8x8x2_t yy=vld2_u8(y+(2*row+dy)*ys+2*col);
            for (int dx=0;dx<2;++dx)
                luminance[2*dy+dx]=vreinterpretq_s16_u16(vmovl_u8(full?yy.val[dx]:vqsub_u8(yy.val[dx],vdup_n_u8(16))));
        }
        for (int ch=0;ch<3;++ch) {
            uint16x8_t sum=vmovl_u8(color8(luminance[0],lo[ch],hi[ch],full?256:298));
            for (int k=1;k<4;++k) sum=vaddw_u8(sum,color8(luminance[k],lo[ch],hi[ch],full?256:298));
            vst1_u8(out+ch*102400+(row+40)*320+col,vrshrn_n_u16(sum,2));
        }
    }
}
#endif
}

static int pack_nv21(const uint8_t *,const uint8_t *,int,int,int,int,int,uint8_t *,int,int,int);

extern "C" int yolo_preprocess_sized(const uint8_t *y, const uint8_t *vu, int w, int h,
                                int ys, int vs, int full, uint8_t *out, Letterbox *lb,int size,int mode) {
    if (!y || !vu || !out || !lb || w<2 || h<2 || (w|h)&1 || ys<w || vs<w || (size!=320 && size!=640)) return -1;
    lb->ratio = std::min(float(size)/w,float(size)/h); lb->width=w; lb->height=h;
    int rw=std::lround(w*lb->ratio), rh=std::lround(h*lb->ratio);
    lb->left=(size-rw)/2; lb->top=(size-rh)/2;
    std::memset(out,114,size*size*3);
    if (size==320 && w==640 && h==480 && mode!=YOLO_PRE_REFERENCE) {
#ifdef __ARM_NEON
        if (mode==YOLO_PRE_AUTO || mode==YOLO_PRE_NEON) neon_half(y,vu,ys,vs,full,out);
        else
#endif
        integer_half(y,vu,ys,vs,full,out);
        return 0;
    }
    if (rw==w && rh==h && mode!=YOLO_PRE_REFERENCE)
        return pack_nv21(y,vu,w,h,ys,vs,full,out,size,lb->left,lb->top);
    for (int row=0; row<rh; ++row) {
        float sy=std::max(0.f,(row+0.5f)*h/rh-0.5f);
        int y0=int(sy), y1=std::min(y0+1,h-1); float fy=sy-y0;
        for (int col=0; col<rw; ++col) {
            float sx=std::max(0.f,(col+0.5f)*w/rw-0.5f);
            int x0=int(sx), x1=std::min(x0+1,w-1); float fx=sx-x0;
            float a[3],b[3],c[3],d[3];
            rgb(y,vu,x0,y0,ys,vs,full,a); rgb(y,vu,x1,y0,ys,vs,full,b);
            rgb(y,vu,x0,y1,ys,vs,full,c); rgb(y,vu,x1,y1,ys,vs,full,d);
            int offset=(row+lb->top)*size+col+lb->left;
            for (int ch=0; ch<3; ++ch)
                out[ch*size*size+offset]=clip(std::lround((a[ch]+(b[ch]-a[ch])*fx)*(1-fy)+(c[ch]+(d[ch]-c[ch])*fx)*fy));
        }
    }
    return 0;
}

extern "C" int yolo_preprocess_mode(const uint8_t *y,const uint8_t *vu,int w,int h,int ys,int vs,int full,uint8_t *out,Letterbox *lb,int mode) {
    return yolo_preprocess_sized(y,vu,w,h,ys,vs,full,out,lb,320,mode);
}

extern "C" int yolo_preprocess(const uint8_t *y,const uint8_t *vu,int w,int h,int ys,int vs,int full,uint8_t *out,Letterbox *lb) {
    return yolo_preprocess_mode(y,vu,w,h,ys,vs,full,out,lb,YOLO_PRE_AUTO);
}

static int pack_nv21(const uint8_t *y,const uint8_t *vu,int w,int h,int ys,int vs,int full,uint8_t *out,int size,int left,int top) {
    if (!y || !vu || !out) return -1;
    for (int row=0;row<h;++row) {
#ifdef __ARM_NEON
        int col=0;
        for (;col+8<=w;col+=8) {
            uint8x8_t bytes=vld1_u8(vu+(row/2)*vs+col);
            uint8x8x2_t uv=vuzp_u8(bytes,bytes);
            int16x8_t v=vsubq_s16(vreinterpretq_s16_u16(vmovl_u8(vzip_u8(uv.val[0],uv.val[0]).val[0])),vdupq_n_s16(128));
            int16x8_t u=vsubq_s16(vreinterpretq_s16_u16(vmovl_u8(vzip_u8(uv.val[1],uv.val[1]).val[0])),vdupq_n_s16(128));
            uint8x8_t yy=vld1_u8(y+row*ys+col);
            int16x8_t luminance=vreinterpretq_s16_u16(vmovl_u8(full?yy:vqsub_u8(yy,vdup_n_u8(16))));
            int32x4_t lo[3],hi[3];
            lo[0]=vmlal_n_s16(vdupq_n_s32(128),vget_low_s16(v),full?359:409);
            hi[0]=vmlal_n_s16(vdupq_n_s32(128),vget_high_s16(v),full?359:409);
            lo[1]=vmlal_n_s16(vmlal_n_s16(vdupq_n_s32(128),vget_low_s16(u),full?-88:-100),vget_low_s16(v),full?-183:-208);
            hi[1]=vmlal_n_s16(vmlal_n_s16(vdupq_n_s32(128),vget_high_s16(u),full?-88:-100),vget_high_s16(v),full?-183:-208);
            lo[2]=vmlal_n_s16(vdupq_n_s32(128),vget_low_s16(u),full?454:516);
            hi[2]=vmlal_n_s16(vdupq_n_s32(128),vget_high_s16(u),full?454:516);
            for (int ch=0;ch<3;++ch) vst1_u8(out+ch*size*size+(row+top)*size+col+left,color8(luminance,lo[ch],hi[ch],full?256:298));
        }
#else
        int col=0;
#endif
        for (;col<w;++col) {
            float value[3]; rgb(y,vu,col,row,ys,vs,full,value);
            for (int ch=0;ch<3;++ch) out[ch*size*size+(row+top)*size+col+left]=value[ch];
        }
    }
    return 0;
}

extern "C" int yolo_pack_nv21_320(const uint8_t *y,const uint8_t *vu,int full,uint8_t *out) {
    if (!y || !vu || !out) return -1;
    std::memset(out,114,307200);
    return pack_nv21(y,vu,320,240,320,320,full,out,320,0,40);
}

extern "C" int yolo_postprocess_model(const YoloTensor tensors[6], const Letterbox *lb,
                                 PersonBox *boxes, int capacity, int size, int classes) {
    if (!tensors || !lb || !boxes || capacity<1 || lb->ratio<=0 || (size!=320 && size!=640) || (classes!=1 && classes!=80)) return -1;
    std::vector<PersonBox> candidates; candidates.reserve(256);
    for (int level=0; level<3; ++level) {
        int grid=(size/8)>>level, cells=grid*grid, stride=8<<level;
        const YoloTensor *reg=nullptr, *cls=nullptr;
        for (int j=0; j<6; ++j) if (tensors[j].grid==grid) {
            if (tensors[j].channels==64) reg=&tensors[j];
            if (tensors[j].channels==classes) cls=&tensors[j];
        }
        if (!reg || !cls || !reg->data || !cls->data || reg->scale<=0 || cls->scale<=0) return -1;
        const float cutoff=std::log(0.25f/0.75f);
        for (int i=0; i<cells; ++i) {
            int q=cls->data[i];
            float logit=(q-cls->zero)*cls->scale;
            if (logit<cutoff) continue;
            bool person=true;
            for (int ch=1; ch<classes; ++ch) if (cls->data[ch*cells+i]>q) { person=false; break; }
            if (!person) continue;
            float distance[4];
            for (int side=0; side<4; ++side) {
                int maximum=0;
                for (int b=0; b<16; ++b) maximum=std::max(maximum,int(reg->data[(side*16+b)*cells+i]));
                float sum=0, weighted=0;
                for (int b=0; b<16; ++b) {
                    float e=std::exp((int(reg->data[(side*16+b)*cells+i])-maximum)*reg->scale);
                    sum+=e; weighted+=b*e;
                }
                distance[side]=weighted/sum;
            }
            float cx=i%grid+0.5f, cy=i/grid+0.5f;
            PersonBox b={(cx-distance[0])*stride,(cy-distance[1])*stride,
                         (cx+distance[2])*stride,(cy+distance[3])*stride,
                         1.f/(1.f+std::exp(-logit))};
            candidates.push_back(b);
        }
    }
    std::sort(candidates.begin(),candidates.end(),[](const PersonBox&a,const PersonBox&b){return a.score>b.score;});
    int count=0;
    // NMS in model coordinates, then inverse letterbox and clip to camera bounds.
    for (size_t i=0; i<candidates.size() && count<capacity; ++i) {
        if (candidates[i].score<0) continue;
        PersonBox b=candidates[i];
        for (size_t j=i+1; j<candidates.size(); ++j)
            if (candidates[j].score>=0 && overlap(b,candidates[j])>0.45f) candidates[j].score=-1;
        b.x1=std::max(0.f,std::min(float(lb->width),(b.x1-lb->left)/lb->ratio));
        b.x2=std::max(0.f,std::min(float(lb->width),(b.x2-lb->left)/lb->ratio));
        b.y1=std::max(0.f,std::min(float(lb->height),(b.y1-lb->top)/lb->ratio));
        b.y2=std::max(0.f,std::min(float(lb->height),(b.y2-lb->top)/lb->ratio));
        if (b.x2>b.x1 && b.y2>b.y1) boxes[count++]=b;
    }
    return count;
}

extern "C" int yolo_postprocess(const YoloTensor tensors[6],const Letterbox *lb,PersonBox *boxes,int capacity) {
    return yolo_postprocess_model(tensors,lb,boxes,capacity,320,80);
}

extern "C" void yolo_draw_nv21_label(uint8_t *y,uint8_t *vu,int w,int h,int stride,const PersonBox *boxes,int count,int sign) {
    if (!y || !vu || !boxes || w<2 || h<2 || (w|h)&1 || stride<w) return;
    for (int i=0; i<count; ++i) {
        int l=std::max(0,std::min(w-1,int(boxes[i].x1))), r=std::max(0,std::min(w-1,int(boxes[i].x2)));
        int t=std::max(0,std::min(h-1,int(boxes[i].y1))), b=std::max(0,std::min(h-1,int(boxes[i].y2)));
        for (int k=0; k<2; ++k) {
            for (int x=l; x<=r; ++x) { pixel(y,vu,w,h,stride,x,t+k); pixel(y,vu,w,h,stride,x,b-k); }
            for (int row=t; row<=b; ++row) { pixel(y,vu,w,h,stride,l+k,row); pixel(y,vu,w,h,stride,r-k,row); }
        }
        label(y,vu,w,h,stride,l,std::max(0,t-12),boxes[i].score,sign);
    }
}

extern "C" void yolo_draw_nv21(uint8_t *y,uint8_t *vu,int w,int h,int stride,const PersonBox *boxes,int count) {
    yolo_draw_nv21_label(y,vu,w,h,stride,boxes,count,0);
}
