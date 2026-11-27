// One-frame diagnostic without capture, ISP, encoder or RTSP allocations.
#include "lane_viplite.h"
#include <cstdio>
#include <vector>
int main() {
    setvbuf(stdout,nullptr,_IONBF,0);
    const int width=320,height=240;
    std::vector<unsigned char> frame(width*height*3/2);
    FILE *f=std::fopen("/tmp/lane-probe.nv21","rb");
    if (!f) { std::perror("frame"); return 1; }
    const size_t bytes=std::fread(frame.data(),1,frame.size(),f);
    std::fclose(f);
    if (bytes!=frame.size()) { std::puts("[ERROR] Truncated NV21 frame"); return 1; }
    std::puts("[INFO] Standalone CLRNet: opening model, camera/encoder disabled");
    LaneViplite model;
    if (!model.open("/mnt/UDISK/npu/clrnet.nb")) return 2;
    std::puts("[INFO] Model ready; beginning one inference");
    LaneLine lanes[5]={}; YoloTiming timing={};
    int count=model.process(frame.data(),frame.data()+width*height,width,height,width,width,0,lanes,timing);
    std::printf("[RESULT] lanes=%d pre=%.3f run=%.3f cache=%.3f post=%.3f ms\n",count,timing.preprocess_ms,timing.npu_run_ms,timing.cache_ms,timing.postprocess_ms);
    return count<0?3:0;
}
