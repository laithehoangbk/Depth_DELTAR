#include "pinet_viplite.h"
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

namespace {
constexpr int kInputW=512, kInputH=256, kGridW=64, kGridH=32;
constexpr int kGridSize=kGridW*kGridH;
double ms() { timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return t.tv_sec*1000.0+t.tv_nsec/1e6; }
bool ok(vip_status_e result,const char *operation) {
    if (result==VIP_SUCCESS) return true;
    std::fprintf(stderr,"[ERROR] PiNet VIPLite %s: %d\n",operation,int(result)); return false;
}
int bound(int value,int low,int high) { return std::max(low,std::min(high,value)); }
void yuv_to_bgr(const uint8_t *y,const uint8_t *vu,int x,int row,int ys,int vs,bool full,uint8_t *bgr) {
    int c=std::max(0,int(y[row*ys+x])-(full?0:16))*(full?256:298);
    int v=int(vu[(row/2)*vs+(x&~1)])-128, u=int(vu[(row/2)*vs+(x&~1)+1])-128;
    bgr[0]=uint8_t(bound((c+(full?454:516)*u+128)>>8,0,255));
    bgr[1]=uint8_t(bound((c-(full?88:100)*u-(full?183:208)*v+128)>>8,0,255));
    bgr[2]=uint8_t(bound((c+(full?359:409)*v+128)>>8,0,255));
}
}

bool PinetViplite::create_buffer(unsigned index) {
    vip_buffer_create_params_t p={};
    auto query=[&](vip_buffer_property_e property,void *value) {
        return ok(index?vip_query_output(network_,index-1,property,value):vip_query_input(network_,0,property,value),"query tensor");
    };
    if (!query(VIP_BUFFER_PROP_NUM_OF_DIMENSION,&p.num_of_dims) ||
        !query(VIP_BUFFER_PROP_DATA_FORMAT,&p.data_format) ||
        !query(VIP_BUFFER_PROP_QUANT_FORMAT,&p.quant_format) ||
        !query(VIP_BUFFER_PROP_SIZES_OF_DIMENSION,p.sizes) ||
        !query(VIP_BUFFER_PROP_TF_SCALE,&p.quant_data.affine.scale) ||
        !query(VIP_BUFFER_PROP_TF_ZERO_POINT,&p.quant_data.affine.zeroPoint)) {
        std::snprintf(error_,sizeof(error_),"PiNet tensor %u query failed",index); return false;
    }
    if (p.data_format!=VIP_BUFFER_FORMAT_UINT8 ||
        (!index && p.quant_format!=VIP_BUFFER_QUANTIZE_NONE) ||
        (index && p.quant_format!=VIP_BUFFER_QUANTIZE_TF_ASYMM) ||
        !std::isfinite(p.quant_data.affine.scale) || p.quant_data.affine.scale<=0 ||
        p.quant_data.affine.zeroPoint<0 || p.quant_data.affine.zeroPoint>255) {
        std::snprintf(error_,sizeof(error_),"PiNet tensor %u format/qformat/scale invalid (%u/%u/%.7g)",index,p.data_format,p.quant_format,p.quant_data.affine.scale); return false;
    }
    int channel=p.sizes[2];
    if (p.num_of_dims!=4 || p.sizes[3]!=1 ||
        (!index && (p.sizes[0]!=kInputW || p.sizes[1]!=kInputH || channel!=3)) ||
        (index && (p.sizes[0]!=kGridW || p.sizes[1]!=kGridH || (channel!=1 && channel!=2 && channel!=4)))) {
        std::snprintf(error_,sizeof(error_),"PiNet tensor %u shape mismatch: %u x %u x %u x %u",index,p.sizes[0],p.sizes[1],p.sizes[2],p.sizes[3]); return false;
    }
    if (index==0 && (std::fabs(p.quant_data.affine.scale-1.f)>1e-6 || p.quant_data.affine.zeroPoint!=0)) {
        std::snprintf(error_,sizeof(error_),"PiNet input quantization mismatch (scale %.7g zero %d)",p.quant_data.affine.scale,p.quant_data.affine.zeroPoint); return false;
    }
    if (index) {
        int slot=channel==1?0:channel==2?1:2;
        const float expected_scale[3]={0.00418900885f,0.00380685786f,0.00620073685f};
        const int expected_zero[3]={15,0,126};
        if (std::fabs(p.quant_data.affine.scale-expected_scale[slot])>expected_scale[slot]*0.02f ||
            p.quant_data.affine.zeroPoint!=expected_zero[slot]) {
            std::snprintf(error_,sizeof(error_),"PiNet output q mismatch C=%d scale=%.7g zero=%d",channel,p.quant_data.affine.scale,p.quant_data.affine.zeroPoint);
            return false;
        }
        scales_[slot]=p.quant_data.affine.scale; zeros_[slot]=p.quant_data.affine.zeroPoint;
        output_buffers_[slot]=index;
    }
    if (!ok(vip_create_buffer(&p,sizeof(p),&buffers_[index]),"create buffer")) { std::snprintf(error_,sizeof(error_),"PiNet tensor %u buffer allocation failed",index); return false; }
    data_[index]=static_cast<unsigned char *>(vip_map_buffer(buffers_[index]));
    std::fprintf(stderr,"[INFO] PiNet buffer %u: %ux%ux%u UINT8 scale=%.10g zero=%d\n",index,p.sizes[0],p.sizes[1],p.sizes[2],p.quant_data.affine.scale,p.quant_data.affine.zeroPoint);
    if (!data_[index]) std::snprintf(error_,sizeof(error_),"PiNet tensor %u mapping failed",index);
    return data_[index]!=nullptr;
}

bool PinetViplite::open(const char *path) {
    close();
    error_[0]='\0';
    // The exported NBG needs about 3.8 MiB of video memory including IO buffers.
    if (!ok(vip_init(4*1024*1024),"init")) { std::snprintf(error_,sizeof(error_),"VIPLite heap init failed"); return false; }
    initialized_=true;
    int fd=::open(path,O_RDONLY); struct stat st={};
    if (fd<0) { std::snprintf(error_,sizeof(error_),"PiNet model file open failed"); close(); return false; }
    if (fstat(fd,&st) || st.st_size<=0 || st.st_size>0x7fffffff) { std::snprintf(error_,sizeof(error_),"PiNet model file is empty/invalid"); ::close(fd); close(); return false; }
    mapped_size_=size_t(st.st_size); mapped_model_=mmap(nullptr,mapped_size_,PROT_READ,MAP_PRIVATE,fd,0); ::close(fd);
    if (mapped_model_==MAP_FAILED) { mapped_model_=nullptr; std::snprintf(error_,sizeof(error_),"PiNet model mmap failed"); close(); return false; }
    vip_uint32_t inputs=0,outputs=0;
    if (!ok(vip_create_network(mapped_model_,mapped_size_,VIP_CREATE_NETWORK_FROM_MEMORY,&network_),"create network") ||
        !ok(vip_query_network(network_,VIP_NETWORK_PROP_INPUT_COUNT,&inputs),"input count") ||
        !ok(vip_query_network(network_,VIP_NETWORK_PROP_OUTPUT_COUNT,&outputs),"output count") || inputs!=1 || outputs!=3) {
        std::snprintf(error_,sizeof(error_),"PiNet expects 1 input/3 outputs, got %u/%u",inputs,outputs); close(); return false;
    }
    for (unsigned i=0;i<4;++i) if (!create_buffer(i)) { close(); return false; }
    if (!ok(vip_prepare_network(network_),"prepare")) { std::snprintf(error_,sizeof(error_),"PiNet VIPLite prepare failed"); close(); return false; }
    prepared_=true;
    if (!ok(vip_set_input(network_,0,buffers_[0]),"bind input")) { std::snprintf(error_,sizeof(error_),"PiNet input bind failed"); close(); return false; }
    for (unsigned i=1;i<4;++i) if (!ok(vip_set_output(network_,i-1,buffers_[i]),"bind output")) { std::snprintf(error_,sizeof(error_),"PiNet output %u bind failed",i-1); close(); return false; }
    std::fprintf(stderr,"[INFO] PiNet-3H ready: %s, BGR crop bottom half -> 512x256\n",path);
    return true;
}

void PinetViplite::close() {
    if (network_) { if (prepared_) vip_finish_network(network_); vip_destroy_network(network_); network_=nullptr; prepared_=false; }
    for (unsigned i=0;i<4;++i) if (buffers_[i]) {
        if (data_[i]) vip_unmap_buffer(buffers_[i]);
        vip_destroy_buffer(buffers_[i]); buffers_[i]=nullptr; data_[i]=nullptr;
    }
    if (initialized_) { vip_destroy(); initialized_=false; }
    if (mapped_model_) { munmap(mapped_model_,mapped_size_); mapped_model_=nullptr; mapped_size_=0; }
    lane_count_=0; std::memset(lanes_,0,sizeof(lanes_));
}

int PinetViplite::process(const unsigned char *y,const unsigned char *vu,int w,int h,int ys,int vs,int full,YoloTiming &t) {
    if (!network_ || !y || !vu || (w!=320 && w!=640) || (h!=240 && h!=480) || ys<w || vs<w) return -1;
    double start=ms();
    const int roi_y=h/2, roi_h=h-roi_y;
    for (int row=0;row<kInputH;++row) {
        float sy=std::max(0.f,(row+.5f)*roi_h/kInputH-.5f); int y0=int(sy),y1=std::min(y0+1,h-1); float fy=sy-y0;
        for (int x=0;x<kInputW;++x) {
            float sx=std::max(0.f,(x+.5f)*w/kInputW-.5f); int x0=int(sx),x1=std::min(x0+1,w-1); float fx=sx-x0;
            uint8_t p00[3],p01[3],p10[3],p11[3];
            yuv_to_bgr(y,vu,x0,roi_y+y0,ys,vs,full,p00); yuv_to_bgr(y,vu,x1,roi_y+y0,ys,vs,full,p01);
            yuv_to_bgr(y,vu,x0,roi_y+y1,ys,vs,full,p10); yuv_to_bgr(y,vu,x1,roi_y+y1,ys,vs,full,p11);
            int pos=row*kInputW+x;
            for (int c=0;c<3;++c) {
                float top=p00[c]+(p01[c]-p00[c])*fx, bottom=p10[c]+(p11[c]-p10[c])*fx;
                data_[0][c*kInputH*kInputW+pos]=uint8_t(bound(int(std::nearbyint(top+(bottom-top)*fy)),0,255));
            }
        }
    }
    t.preprocess_ms=ms()-start;
    return run_inference(t);
}

int PinetViplite::process_chw(const unsigned char *chw,YoloTiming &t) {
    if (!network_ || !chw) return -1;
    double start=ms();
    std::memcpy(data_[0],chw,size_t(kInputW)*kInputH*3);
    t.preprocess_ms=ms()-start;
    return run_inference(t);
}

int PinetViplite::run_inference(YoloTiming &t) {
    double start=ms();
    if (!ok(vip_flush_buffer(buffers_[0],VIP_BUFFER_OPER_TYPE_FLUSH),"flush input")) return -1;
    double run=ms(); if (!ok(vip_run_network(network_),"run")) return -1; double done=ms();
    for (unsigned i=1;i<4;++i) if (!ok(vip_flush_buffer(buffers_[i],VIP_BUFFER_OPER_TYPE_INVALIDATE),"invalidate output")) return -1;
    t.infer_ms=ms()-start; t.npu_run_ms=done-run; t.cache_ms=t.infer_ms-t.npu_run_ms;
    start=ms();
    const unsigned char *confidence=data_[output_buffers_[0]],*offsets=data_[output_buffers_[1]],*embeddings=data_[output_buffers_[2]];
    float confidence_scale=scales_[0],offset_scale=scales_[1],embedding_scale=scales_[2];
    int confidence_zero=zeros_[0],offset_zero=zeros_[1],embedding_zero=zeros_[2];
    lane_count_=0; std::memset(lanes_,0,sizeof(lanes_));
    float means[12][4]={}; int counts[12]={};
    for (int gy=0;gy<kGridH;++gy) for (int gx=0;gx<kGridW;++gx) {
        int cell=gy*kGridW+gx;
        float score=(int(confidence[cell])-confidence_zero)*confidence_scale;
        if (score<=.96f) continue;
        int px=int((((int(offsets[cell])-offset_zero)*offset_scale)+gx)*8);
        int py=int((((int(offsets[kGridSize+cell])-offset_zero)*offset_scale)+gy)*8);
        if (px<0 || px>kInputW || py<0 || py>kInputH) continue;
        float feature[4]; for (int c=0;c<4;++c) feature[c]=(int(embeddings[c*kGridSize+cell])-embedding_zero)*embedding_scale;
        int selected=-1; float best=1e9f;
        for (int i=0;i<lane_count_;++i) {
            float sum=0; for (int c=0;c<4;++c) { float d=feature[c]-means[i][c]; sum+=d*d*d*d; }
            float distance=std::sqrt(sum); if (distance<best) {best=distance;selected=i;}
        }
        if (selected>=0 && best<=.08f) {
            int n=counts[selected]; for (int c=0;c<4;++c) means[selected][c]=(means[selected][c]*n+feature[c])/(n+1);
        } else if (selected<0 && lane_count_<12) {
            selected=lane_count_++; for (int c=0;c<4;++c) means[selected][c]=feature[c];
        } else continue;
        PinetLane &lane=lanes_[selected]; if (lane.count<256) lane.points[lane.count++]={px,py}; ++counts[selected];
    }
    int kept=0; for (int i=0;i<lane_count_;++i) if (lanes_[i].count>5) {
        PinetLane &lane=lanes_[i];
        std::sort(lane.points,lane.points+lane.count,[](const PinetPoint &a,const PinetPoint &b){return a.y>b.y;});
        if (kept!=i) lanes_[kept]=lane;
        ++kept;
    }
    lane_count_=kept; t.postprocess_ms=ms()-start; return lane_count_;
}

void PinetViplite::draw_nv21(unsigned char *y,unsigned char *vu,int w,int h,int stride) const {
    if (!y || !vu || stride<w || (w!=320 && w!=640) || (h!=240 && h!=480)) return;
    const int roi_y=h/2,roi_h=h-roi_y;
    auto draw_point=[&](int x,int row) {
        if (x<0 || x>=w || row<roi_y || row>=h) return;
        y[row*stride+x]=190;
        int uv=(row/2)*stride+(x&~1); vu[uv]=uint8_t((int(vu[uv])*55+255*45)/100); vu[uv+1]=uint8_t((int(vu[uv+1])*55+35*45)/100);
    };
    for (int i=0;i<lane_count_;++i) {
        const PinetLane &lane=lanes_[i];
        for (int p=1;p<lane.count;++p) {
            int x0=lane.points[p-1].x*w/kInputW, x1=lane.points[p].x*w/kInputW;
            int y0=roi_y+lane.points[p-1].y*roi_h/kInputH, y1=roi_y+lane.points[p].y*roi_h/kInputH;
            int dx=std::abs(x1-x0), sx=x0<x1?1:-1, dy=-std::abs(y1-y0), sy=y0<y1?1:-1, error=dx+dy;
            for (;;) { draw_point(x0,y0); if (x0==x1 && y0==y1) break; int twice=2*error; if (twice>=dy) {error+=dy;x0+=sx;} if (twice<=dx) {error+=dx;y0+=sy;} }
        }
    }
}
