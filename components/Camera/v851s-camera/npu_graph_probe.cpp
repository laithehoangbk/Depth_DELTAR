// Diagnostic only: one UINT8-input NBG, arbitrary UINT8 output count.
#include <vip_lite.h>
#include <cstdio>
#include <cstring>
#include <vector>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/mman.h>
#include <unistd.h>
#include <time.h>

static double ms() { timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1000.0+t.tv_nsec/1e6; }
static bool check(vip_status_e status,const char *op) {
    if (status==VIP_SUCCESS) return true;
    std::printf("[ERROR] %s: %d\n",op,int(status));return false;
}
int main() {
    setvbuf(stdout,nullptr,_IONBF,0);
    // VIPLite writes large hang dumps in cwd; keep diagnostics off flash/RAM.
    if (chdir("/proc")) return 1;
    int fd=open("/mnt/UDISK/npu/clrnet-backbone-probe.nb",O_RDONLY);struct stat st={};
    if (fd<0 || fstat(fd,&st) || st.st_size<=0) return 1;
    void *mapping=mmap(nullptr,st.st_size,PROT_READ,MAP_PRIVATE,fd,0);close(fd);
    if (mapping==MAP_FAILED) return 1;
    vip_network net=nullptr;
    if (!check(vip_init(15*1024*1024),"init")) return 2;
    if (!check(vip_create_network(mapping,st.st_size,VIP_CREATE_NETWORK_FROM_MEMORY,&net),"create")) return 2;
    vip_uint32_t ni=0,no=0;
    if (!check(vip_query_network(net,VIP_NETWORK_PROP_INPUT_COUNT,&ni),"inputs") ||
        !check(vip_query_network(net,VIP_NETWORK_PROP_OUTPUT_COUNT,&no),"outputs") || ni!=1 || no>16) return 2;
    std::printf("[INFO] NBG inputs=%u outputs=%u\n",ni,no);
    std::vector<vip_buffer> buffers(ni+no,nullptr);
    std::vector<void *> data(ni+no,nullptr);
    for (unsigned i=0;i<ni+no;++i) {
        vip_buffer_create_params_t p={};unsigned index=i?i-1:0;
        auto query=[&](vip_buffer_property_e key,void *v) {
            return check(i?vip_query_output(net,index,key,v):vip_query_input(net,index,key,v),"query IO");
        };
        if (!query(VIP_BUFFER_PROP_NUM_OF_DIMENSION,&p.num_of_dims) ||
            !query(VIP_BUFFER_PROP_DATA_FORMAT,&p.data_format) || !query(VIP_BUFFER_PROP_QUANT_FORMAT,&p.quant_format) ||
            !query(VIP_BUFFER_PROP_SIZES_OF_DIMENSION,p.sizes) ||
            !query(VIP_BUFFER_PROP_TF_SCALE,&p.quant_data.affine.scale) ||
            !query(VIP_BUFFER_PROP_TF_ZERO_POINT,&p.quant_data.affine.zeroPoint) || p.data_format!=VIP_BUFFER_FORMAT_UINT8) return 2;
        if (!check(vip_create_buffer(&p,sizeof(p),&buffers[i]),"buffer")) return 2;
        data[i]=vip_map_buffer(buffers[i]);if (!data[i]) return 2;
        size_t bytes=1;for (unsigned j=0;j<p.num_of_dims;++j) bytes*=p.sizes[j];
        std::printf("[INFO] %s %u bytes=%zu scale=%g zero=%d\n",i?"output":"input",index,bytes,p.quant_data.affine.scale,p.quant_data.affine.zeroPoint);
        if (!i) { // Deterministic nonuniform input; checks execution, not lane accuracy.
            auto pixels=static_cast<unsigned char *>(data[i]);
            for (size_t j=0;j<bytes;++j) pixels[j]=static_cast<unsigned char>((j*17+j/800)%256);
        }
    }
    if (!check(vip_prepare_network(net),"prepare")) return 2;
    if (!check(vip_set_input(net,0,buffers[0]),"set input")) return 2;
    for (unsigned i=0;i<no;++i) if (!check(vip_set_output(net,i,buffers[i+1]),"set output")) return 2;
    if (!check(vip_flush_buffer(buffers[0],VIP_BUFFER_OPER_TYPE_FLUSH),"flush")) return 2;
    std::puts("[INFO] Prepared; running");double start=ms();
    vip_status_e status=vip_run_network(net);
    std::printf("[RESULT] status=%d elapsed_ms=%.3f\n",int(status),ms()-start);
    if (status==VIP_SUCCESS) {
        for (unsigned i=1;i<ni+no;++i) {
            if (!check(vip_flush_buffer(buffers[i],VIP_BUFFER_OPER_TYPE_INVALIDATE),"invalidate")) return 3;
            auto b=static_cast<unsigned char *>(data[i]);std::printf("[OUTPUT] %u first bytes %u %u %u %u\n",i-1,b[0],b[1],b[2],b[3]);
        }
    }
    vip_finish_network(net);vip_destroy_network(net);
    for (unsigned i=0;i<ni+no;++i) { vip_unmap_buffer(buffers[i]);vip_destroy_buffer(buffers[i]); }
    vip_destroy();munmap(mapping,st.st_size);
    return status==VIP_SUCCESS?0:3;
}
