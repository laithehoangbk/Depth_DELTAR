#include "lane_viplite.h"
#include <cmath>
#include <cstdio>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <time.h>

namespace {
double ms() { timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return t.tv_sec*1000.0+t.tv_nsec/1e6; }
bool ok(vip_status_e result,const char *operation) {
    if (result==VIP_SUCCESS) return true;
    std::fprintf(stderr,"[ERROR] CLRNet VIPLite %s: %d\n",operation,int(result)); return false;
}
}
bool LaneViplite::buffer(bool output) {
    int i=output?1:0;
    vip_buffer_create_params_t p={};
    auto query=[&](vip_buffer_property_e key,void *value) {
        return ok(output?vip_query_output(network,0,key,value):vip_query_input(network,0,key,value),"query IO");
    };
    if (!query(VIP_BUFFER_PROP_NUM_OF_DIMENSION,&p.num_of_dims) ||
        !query(VIP_BUFFER_PROP_DATA_FORMAT,&p.data_format) ||
        !query(VIP_BUFFER_PROP_QUANT_FORMAT,&p.quant_format) ||
        !query(VIP_BUFFER_PROP_SIZES_OF_DIMENSION,p.sizes) ||
        !query(VIP_BUFFER_PROP_TF_SCALE,&p.quant_data.affine.scale) ||
        !query(VIP_BUFFER_PROP_TF_ZERO_POINT,&p.quant_data.affine.zeroPoint)) return false;
    if (p.data_format!=VIP_BUFFER_FORMAT_UINT8 || p.quant_format!=VIP_BUFFER_QUANTIZE_TF_ASYMM ||
        !std::isfinite(p.quant_data.affine.scale) || p.quant_data.affine.scale<=0 ||
        p.quant_data.affine.zeroPoint<0 || p.quant_data.affine.zeroPoint>255) return false;
    if (!output && (p.num_of_dims!=4 || p.sizes[0]!=800 || p.sizes[1]!=320 || p.sizes[2]!=3 || p.sizes[3]!=1 ||
        p.quant_data.affine.zeroPoint!=0 || std::fabs(p.quant_data.affine.scale-1.f/255)>1e-8)) return false;
    if (output && (p.num_of_dims!=3 || p.sizes[0]!=78 || p.sizes[1]!=192 || p.sizes[2]!=1)) return false;
    if (!ok(vip_create_buffer(&p,sizeof(p),&buffers[i]),"create buffer")) return false;
    data[i]=static_cast<unsigned char *>(vip_map_buffer(buffers[i]));
    if (output) { scale=p.quant_data.affine.scale; zero=p.quant_data.affine.zeroPoint; }
    return data[i]!=nullptr;
}
bool LaneViplite::open(const char *path) {
    close();
    // NBInfo: 14,258,688 video bytes. Reserve up front to avoid the board's
    // faulty dynamic ION allocation path. Only one detector is loaded at once.
    if (!ok(vip_init(15*1024*1024),"init")) return false;
    initialized=true;
    // FROM_FILE mallocs another ~10 MiB source blob while the NPU heap is
    // resident. A read-only file mapping lets Linux reclaim source pages.
    int fd=::open(path,O_RDONLY);
    struct stat st={};
    if (fd<0) { close(); return false; }
    if (fstat(fd,&st) || st.st_size<=0 || st.st_size>0x7fffffff) { ::close(fd); close(); return false; }
    mapped_size=st.st_size;
    mapped_model=mmap(nullptr,mapped_size,PROT_READ,MAP_PRIVATE,fd,0);
    ::close(fd);
    if (mapped_model==MAP_FAILED) { mapped_model=nullptr; close(); return false; }
    vip_uint32_t ni=0,no=0;
    if (!ok(vip_create_network(mapped_model,mapped_size,VIP_CREATE_NETWORK_FROM_MEMORY,&network),"create network") ||
        !ok(vip_query_network(network,VIP_NETWORK_PROP_INPUT_COUNT,&ni),"input count") ||
        !ok(vip_query_network(network,VIP_NETWORK_PROP_OUTPUT_COUNT,&no),"output count") || ni!=1 || no!=1 ||
        !buffer(false) || !buffer(true) || !ok(vip_prepare_network(network),"prepare")) { close(); return false; }
    prepared=true;
    if (!ok(vip_set_input(network,0,buffers[0]),"bind input") ||
        !ok(vip_set_output(network,0,buffers[1]),"bind output")) { close(); return false; }
    std::fprintf(stderr,"[INFO] CLRNet ready: %s, output scale=%.10g zero=%d\n",path,scale,zero);
    return true;
}
void LaneViplite::close() {
    if (network) {
        if (prepared) vip_finish_network(network);
        vip_destroy_network(network); network=nullptr; prepared=false;
    }
    for (int i=0;i<2;++i) if (buffers[i]) {
        if (data[i]) vip_unmap_buffer(buffers[i]);
        vip_destroy_buffer(buffers[i]); buffers[i]=nullptr; data[i]=nullptr;
    }
    if (initialized) { vip_destroy(); initialized=false; }
    if (mapped_model) { munmap(mapped_model,mapped_size); mapped_model=nullptr; mapped_size=0; }
}
int LaneViplite::process(const unsigned char *y,const unsigned char *vu,int w,int h,int ys,int vs,int full,LaneLine *lanes,YoloTiming &t) {
    if (!network) return -1;
    double start=ms();
    if (lane_preprocess(y,vu,w,h,ys,vs,full,data[0])) return -1;
    t.preprocess_ms=ms()-start;
    start=ms();
    if (!ok(vip_flush_buffer(buffers[0],VIP_BUFFER_OPER_TYPE_FLUSH),"flush")) return -1;
    double run=ms();
    if (!ok(vip_run_network(network),"run")) return -1;
    double done=ms();
    if (!ok(vip_flush_buffer(buffers[1],VIP_BUFFER_OPER_TYPE_INVALIDATE),"invalidate")) return -1;
    t.infer_ms=ms()-start; t.npu_run_ms=done-run; t.cache_ms=t.infer_ms-t.npu_run_ms;
    start=ms(); int count=lane_postprocess(data[1],scale,zero,w,h,lanes,5);
    t.postprocess_ms=ms()-start;
    return count;
}
