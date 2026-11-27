#include "yolo_core.h"
#include "yolo_g2d.h"
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <time.h>

static double ms(clockid_t clock=CLOCK_MONOTONIC) { timespec t; clock_gettime(clock,&t); return t.tv_sec*1000.0+t.tv_nsec/1e6; }
int main() {
    setvbuf(stdout,nullptr,_IOLBF,0);
    const char *path=std::getenv("PROFILE_NV21"); if (!path) path="/mnt/UDISK/npu/profile-frame.nv21";
    std::vector<unsigned char> frame(460800),reference(307200),out(307200);
    FILE *f=std::fopen(path,"rb"); if (!f) return 1;
    bool valid=std::fread(frame.data(),1,frame.size(),f)==frame.size() && std::fgetc(f)==EOF;
    std::fclose(f); if (!valid) return 2;
    if (std::getenv("PROFILE_RANDOM")) {
        unsigned state=17;
        for (auto &value:frame) { state=1664525*state+1013904223; value=state>>24; }
    }
    Letterbox lb; const unsigned char *y=frame.data(), *vu=y+307200;
    for (int full=0;full<2;++full) {
        if (yolo_preprocess_mode(y,y+76800,320,240,320,320,full,reference.data(),&lb,YOLO_PRE_REFERENCE) ||
            yolo_pack_nv21_320(y,y+76800,full,out.data()) || reference!=out) return 7;
        std::printf("PACK_CHECK full_range=%d exact_match=1\n",full);
    }
    if (std::getenv("PROFILE_PACK_ONLY")) return 0;
    if (std::getenv("PROFILE_COLOR_ONLY")) {
        YoloG2d g2d; if (!g2d.open(true)) return 8;
        const int colors[][3]={{0,128,128},{128,128,128},{100,50,200},{200,200,70}};
        for (int full=0;full<2;++full) for (auto &color:colors) {
            std::fill(frame.begin(),frame.begin()+307200,color[0]);
            for (int i=307200;i<460800;i+=2) { frame[i]=color[2]; frame[i+1]=color[1]; }
            if (yolo_preprocess_mode(y,vu,640,480,640,640,full,reference.data(),&lb,YOLO_PRE_REFERENCE) ||
                g2d.process(y,vu,640,480,640,640,full,out.data(),&lb)) return 9;
            int p=160*320+160;
            std::printf("COLOR full=%d yuv=%d,%d,%d reference_rgb=%u,%u,%u g2d_rgb=%u,%u,%u\n",
                full,color[0],color[1],color[2],reference[p],reference[102400+p],reference[204800+p],out[p],out[102400+p],out[204800+p]);
        }
        return 0;
    }
    const char *names[]={"reference","integer","neon","g2d","g2d-rgb"};
    YoloG2d hardware;
    for (int full=0;full<2;++full) {
        if (yolo_preprocess_mode(y,vu,640,480,640,640,full,reference.data(),&lb,YOLO_PRE_REFERENCE)) return 3;
        for (int mode=0;mode<5;++mode) {
            if (mode>=3 && !hardware.open(mode==4)) { std::puts("G2D_UNAVAILABLE"); continue; }
            double wall=0,cpu=0,minimum=1e9,maximum=0;
            for (int iteration=0;iteration<35;++iteration) {
                double c=ms(CLOCK_THREAD_CPUTIME_ID),t=ms();
                int rc=mode>=3?hardware.process(y,vu,640,480,640,640,full,out.data(),&lb):
                    yolo_preprocess_mode(y,vu,640,480,640,640,full,out.data(),&lb,mode+1);
                double elapsed=ms()-t,used=ms(CLOCK_THREAD_CPUTIME_ID)-c;
                if (rc) { std::printf("BACKEND_FAILED %s\n",names[mode]); return 4; }
                if (iteration>=5) { wall+=elapsed; cpu+=used; minimum=std::min(minimum,elapsed); maximum=std::max(maximum,elapsed); }
            }
            double mae=0; int max_error=0; unsigned over1=0;
            for (size_t i=0;i<out.size();++i) { int error=std::abs(int(out[i])-int(reference[i])); mae+=error; max_error=std::max(max_error,error); over1+=error>1; }
            std::printf("BENCH {\"backend\":\"%s\",\"full_range\":%d,\"samples\":30,\"wall_ms\":%.3f,\"cpu_ms\":%.3f,\"min_ms\":%.3f,\"max_ms\":%.3f,\"mae\":%.6f,\"max_error\":%d,\"over1\":%u}\n",
                names[mode],full,wall/30,cpu/30,minimum,maximum,mae/out.size(),max_error,over1);
            if (mode<3 && max_error) return 5;
            if (mode>=3) {
                const char *dump=std::getenv("G2D_DUMP");
                if (dump && mode==3) { FILE *o=std::fopen(dump,"wb"); if (!o) return 6; bool good=std::fwrite(out.data(),1,out.size(),o)==out.size(); std::fclose(o); if (!good) return 6; }
                hardware.close();
            }
        }
    }
}
