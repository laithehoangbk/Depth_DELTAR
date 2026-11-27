#include "yolo_viplite.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

int main() {
    setvbuf(stdout,nullptr,_IOLBF,0);
    const char *model=std::getenv("NPU_MODEL");
    if (!model) model="/mnt/UDISK/npu/yolov8s.nb";
    YoloViplite npu;
    bool sign=std::getenv("NPU_TEST_SIGN")!=nullptr;
    if (!npu.open(model,sign)) return 1;
    size_t input_bytes=3*npu.input_size()*npu.input_size();
    const char *path=std::getenv("NPU_TEST_INPUT");
    if (path) {
        FILE *in=std::fopen(path,"rb");
        if (!in) return 2;
        bool good=std::fread(npu.input(),1,input_bytes,in)==input_bytes && std::fgetc(in)==EOF;
        std::fclose(in); if (!good) return 2;
    } else std::memset(npu.input(),114,input_bytes);
    const char *nv21=std::getenv("NPU_TEST_NV21");
    std::vector<unsigned char> image;
    if (nv21) {
        image.resize(460800); FILE *in=std::fopen(nv21,"rb"); if (!in) return 2;
        bool good=std::fread(image.data(),1,image.size(),in)==image.size() && std::fgetc(in)==EOF;
        std::fclose(in); if (!good) return 2;
    }
    for (int i=0; i<10; ++i) {
        YoloTiming t={};
        if (nv21) {
            PersonBox boxes[100];
            int count=npu.process(image.data(),image.data()+307200,640,480,640,640,1,boxes,t);
            if (count<0) return 3;
            std::printf("NPU_FRAME {\"backend\":\"%s\",\"iteration\":%d,\"persons\":%d,\"preprocess_ms\":%.3f,\"npu_infer_ms\":%.3f,\"postprocess_ms\":%.3f}\n",npu.preprocessing(),i,count,t.preprocess_ms,t.infer_ms,t.postprocess_ms);
            if (i==9) for (int b=0;b<count;++b)
                std::printf("NPU_PERSON {\"backend\":\"%s\",\"score\":%.6f,\"box\":[%.3f,%.3f,%.3f,%.3f]}\n",npu.preprocessing(),boxes[b].score,boxes[b].x1,boxes[b].y1,boxes[b].x2,boxes[b].y2);
        } else if (!npu.infer(t)) return 3;
        std::printf("{\"iteration\":%d,\"npu_infer_ms\":%.3f,\"vip_run_ms\":%.3f,\"cache_ms\":%.3f}\n",
                    i,t.infer_ms,t.npu_run_ms,t.cache_ms);
    }
    const char *prefix=std::getenv("NPU_DUMP_PREFIX");
    if (std::getenv("NPU_DUMP") && !npu.dump(prefix?prefix:"/mnt/UDISK/npu/output")) return 4;
    return 0;
}
