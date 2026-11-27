#include "yolo_viplite.h"
#include <cmath>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <initializer_list>
#include <time.h>

namespace {
double ms() { timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return t.tv_sec*1000.0+t.tv_nsec/1e6; }
bool ok(vip_status_e s,const char *operation) {
    if (s==VIP_SUCCESS) return true;
    std::fprintf(stderr,"[ERROR] VIPLite %s: %d\n",operation,int(s)); return false;
}
}

bool YoloViplite::buffer(bool output,unsigned index,vip_buffer &handle,unsigned char *&data,YoloTensor *tensor) {
    vip_buffer_create_params_t p={};
    auto query=[&](vip_buffer_property_e key,void *value) {
        return ok(output ? vip_query_output(network,index,key,value) : vip_query_input(network,index,key,value),"query IO");
    };
    if (!query(VIP_BUFFER_PROP_NUM_OF_DIMENSION,&p.num_of_dims) ||
        !query(VIP_BUFFER_PROP_DATA_FORMAT,&p.data_format) ||
        !query(VIP_BUFFER_PROP_QUANT_FORMAT,&p.quant_format) ||
        !query(VIP_BUFFER_PROP_SIZES_OF_DIMENSION,p.sizes) ||
        !query(VIP_BUFFER_PROP_TF_SCALE,&p.quant_data.affine.scale) ||
        !query(VIP_BUFFER_PROP_TF_ZERO_POINT,&p.quant_data.affine.zeroPoint)) return false;
    if (p.num_of_dims!=4 || p.data_format!=VIP_BUFFER_FORMAT_UINT8 ||
        p.quant_format!=VIP_BUFFER_QUANTIZE_TF_ASYMM || p.sizes[3]!=1 ||
        !std::isfinite(p.quant_data.affine.scale) || p.quant_data.affine.scale<=0) return false;
    if (!output && (p.sizes[0]!=unsigned(model_size) || p.sizes[1]!=unsigned(model_size) || p.sizes[2]!=3 ||
        p.quant_data.affine.zeroPoint!=0 || std::fabs(p.quant_data.affine.scale-1.f/255)>1e-8)) return false;
    if (output && (p.sizes[0]!=p.sizes[1] || (p.sizes[0]!=unsigned(model_size/8) && p.sizes[0]!=unsigned(model_size/16) && p.sizes[0]!=unsigned(model_size/32)) ||
        (p.sizes[2]!=64 && p.sizes[2]!=unsigned(class_count)))) return false;
    if (!ok(vip_create_buffer(&p,sizeof(p),&handle),"create buffer")) return false;
    data=static_cast<unsigned char *>(vip_map_buffer(handle));
    if (!data) return false;
    if (tensor) *tensor={data,int(p.sizes[2]),int(p.sizes[0]),p.quant_data.affine.scale,p.quant_data.affine.zeroPoint};
    std::fprintf(stderr,"[INFO] NPU %s %u: %ux%ux%ux%u UINT8 scale=%.10g zero=%d\n",
                 output?"output":"input",index,p.sizes[3],p.sizes[2],p.sizes[1],p.sizes[0],
                 p.quant_data.affine.scale,p.quant_data.affine.zeroPoint);
    return true;
}

bool YoloViplite::open(const char *path, bool sign) {
    close();
    model_size=sign?640:320; class_count=sign?1:80;
    const char *backend=std::getenv("NPU_PREPROCESS");
    preprocess_mode=YOLO_PRE_AUTO; backend_name="neon"; use_g2d=false;
    if (backend && !std::strcmp(backend,"reference")) { preprocess_mode=YOLO_PRE_REFERENCE; backend_name="reference"; }
    else if (backend && !std::strcmp(backend,"integer")) { preprocess_mode=YOLO_PRE_INTEGER; backend_name="integer"; }
    else if (backend && (!std::strcmp(backend,"g2d") || !std::strcmp(backend,"g2d-rgb"))) { use_g2d=true; backend_name=!std::strcmp(backend,"g2d")?"g2d":"g2d-rgb"; }
    else if (backend && std::strcmp(backend,"neon") && std::strcmp(backend,"auto")) {
        std::fprintf(stderr,"[ERROR] Unknown NPU_PREPROCESS: %s\n",backend); return false;
    }
    if (sign && use_g2d) { use_g2d=false; backend_name="neon"; }
    // NBInfo reports 10,213,888 bytes. Keep allocations in the initial heap:
    // this board's dynamic ION mmap path has produced a kernel VMA fault.
    if (!ok(vip_init(12*1024*1024),"init")) return false;
    initialized=true;
    if (!ok(vip_create_network(path,0,VIP_CREATE_NETWORK_FROM_FILE,&network),"create network")) { close(); return false; }
    vip_uint32_t ni=0,no=0;
    if (!ok(vip_query_network(network,VIP_NETWORK_PROP_INPUT_COUNT,&ni),"input count") ||
        !ok(vip_query_network(network,VIP_NETWORK_PROP_OUTPUT_COUNT,&no),"output count") || ni!=1 || no!=6) { close(); return false; }
    if (!buffer(false,0,input_buffer,input_data,nullptr)) { close(); return false; }
    for (unsigned i=0; i<6; ++i) if (!buffer(true,i,outputs[i],output_data[i],&tensors[i])) { close(); return false; }
    for (int grid: {model_size/8,model_size/16,model_size/32}) for (int channels: {64,class_count}) {
        int matches=0;
        for (const auto &t:tensors) matches+=t.grid==grid && t.channels==channels;
        if (matches!=1) { close(); return false; }
    }
    if (!ok(vip_prepare_network(network),"prepare network")) { close(); return false; }
    prepared=true;
    if (!ok(vip_set_input(network,0,input_buffer),"bind input")) { close(); return false; }
    for (unsigned i=0; i<6; ++i)
        if (!ok(vip_set_output(network,i,outputs[i]),"bind output")) { close(); return false; }
    if (use_g2d && !g2d.open(!std::strcmp(backend_name,"g2d-rgb"))) { close(); return false; }
    std::fprintf(stderr,"[INFO] Preprocessing backend: %s\n",backend_name);
    std::fprintf(stderr,"[INFO] YOLO ready: %s, class 0 score >= 0.25, NMS IoU 0.45\n",path);
    return true;
}

void YoloViplite::close() {
    g2d.close();
    if (network) {
        if (prepared) vip_finish_network(network);
        vip_destroy_network(network); network=nullptr; prepared=false;
    }
    if (input_buffer) { if (input_data) vip_unmap_buffer(input_buffer); vip_destroy_buffer(input_buffer); input_buffer=nullptr; input_data=nullptr; }
    for (int i=0; i<6; ++i) if (outputs[i]) {
        if (output_data[i]) vip_unmap_buffer(outputs[i]);
        vip_destroy_buffer(outputs[i]); outputs[i]=nullptr; output_data[i]=nullptr;
    }
    if (initialized) { vip_destroy(); initialized=false; }
}

bool YoloViplite::infer(YoloTiming &t) {
    double start=ms();
    if (!ok(vip_flush_buffer(input_buffer,VIP_BUFFER_OPER_TYPE_FLUSH),"flush input")) return false;
    double run=ms();
    if (!ok(vip_run_network(network),"run network")) return false;
    double done=ms();
    for (auto output:outputs) if (!ok(vip_flush_buffer(output,VIP_BUFFER_OPER_TYPE_INVALIDATE),"invalidate output")) return false;
    t.infer_ms=ms()-start; t.npu_run_ms=done-run; t.cache_ms=t.infer_ms-t.npu_run_ms;
    return true;
}

int YoloViplite::process(const unsigned char *y,const unsigned char *vu,int w,int h,int ys,int vs,int full,
                       PersonBox *boxes,YoloTiming &t) {
    if (!network) return -1;
    Letterbox lb; double start=ms();
    int rc=use_g2d?g2d.process(y,vu,w,h,ys,vs,full,input_data,&lb):
        yolo_preprocess_sized(y,vu,w,h,ys,vs,full,input_data,&lb,model_size,preprocess_mode);
    if (rc) return -1;
    t.preprocess_ms=ms()-start;
    if (!infer(t)) return -1;
    start=ms(); int count=yolo_postprocess_model(tensors,&lb,boxes,100,model_size,class_count); t.postprocess_ms=ms()-start;
    return count;
}

bool YoloViplite::dump(const char *prefix) {
    for (int i=0; i<6; ++i) {
        char path[512]; if (std::snprintf(path,sizeof(path),"%s%d.bin",prefix,i)>=(int)sizeof(path)) return false;
        FILE *out=std::fopen(path,"wb"); if (!out) return false;
        size_t size=tensors[i].channels*tensors[i].grid*tensors[i].grid;
        bool good=std::fwrite(output_data[i],1,size,out)==size;
        if (std::fclose(out)) good=false;
        if (!good) return false;
    }
    return true;
}
