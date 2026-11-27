// Diagnostic only: production preprocessing stays unchanged.
#include "yolo_core.cpp"
#include <time.h>

static double now_ms(clockid_t clock = CLOCK_MONOTONIC) {
    timespec t; clock_gettime(clock,&t); return t.tv_sec*1000.0+t.tv_nsec/1e6;
}
struct Coordinate { int x0,x1; float fx; };
int main() {
    const char *path=std::getenv("PROFILE_NV21");
    if (!path) path="/mnt/UDISK/npu/profile-frame.nv21";
    const char *size=std::getenv("PROFILE_WIDTH"); int w=size?std::atoi(size):640;
    size=std::getenv("PROFILE_HEIGHT"); int h=size?std::atoi(size):480;
    bool full=std::getenv("PROFILE_LIMITED")==nullptr;
    if (w<2 || h<2 || (w|h)&1) return 2;
    float ratio=std::min(320.f/w,320.f/h);
    int rw=std::lround(w*ratio), rh=std::lround(h*ratio);
    std::vector<uint8_t> image(w*h*3/2), normal(320*320*3), split(normal.size());
    FILE *f=std::fopen(path,"rb");
    if (!f) return 1;
    bool valid=std::fread(image.data(),1,image.size(),f)==image.size() && std::fgetc(f)==EOF;
    std::fclose(f); if (!valid) return 2;
    const uint8_t *y=image.data(), *vu=y+w*h;
    std::setvbuf(stdout,nullptr,_IOLBF,0);
    for (int iteration=0; iteration<12; ++iteration) {
        Letterbox lb; double cpu=now_ms(CLOCK_THREAD_CPUTIME_ID), start=now_ms();
        if (yolo_preprocess_mode(y,vu,w,h,w,w,full,normal.data(),&lb,YOLO_PRE_REFERENCE)) return 3;
        double normal_wall=now_ms()-start, normal_cpu=now_ms(CLOCK_THREAD_CPUTIME_ID)-cpu;
        Coordinate coords[320]; float samples[320][4][3];
        double coordinate=0, conversion=0, interpolation=0;
        cpu=now_ms(CLOCK_THREAD_CPUTIME_ID); start=now_ms();
        double pad_start=now_ms(CLOCK_THREAD_CPUTIME_ID);
        std::memset(split.data(),114,split.size()); double pad=now_ms(CLOCK_THREAD_CPUTIME_ID)-pad_start;
        for (int row=0; row<rh; ++row) {
            double tick=now_ms(CLOCK_THREAD_CPUTIME_ID);
            float sy=std::max(0.f,(row+0.5f)*h/rh-0.5f);
            int y0=int(sy), y1=std::min(y0+1,h-1); float fy=sy-y0;
            for (int col=0; col<rw; ++col) {
                float sx=std::max(0.f,(col+0.5f)*w/rw-0.5f);
                coords[col]={int(sx),std::min(int(sx)+1,w-1),sx-int(sx)};
            }
            coordinate+=now_ms(CLOCK_THREAD_CPUTIME_ID)-tick; tick=now_ms(CLOCK_THREAD_CPUTIME_ID);
            for (int col=0; col<rw; ++col) {
                auto &q=coords[col]; auto &s=samples[col];
                rgb(y,vu,q.x0,y0,w,w,full,s[0]); rgb(y,vu,q.x1,y0,w,w,full,s[1]);
                rgb(y,vu,q.x0,y1,w,w,full,s[2]); rgb(y,vu,q.x1,y1,w,w,full,s[3]);
            }
            conversion+=now_ms(CLOCK_THREAD_CPUTIME_ID)-tick; tick=now_ms(CLOCK_THREAD_CPUTIME_ID);
            for (int col=0; col<rw; ++col) {
                auto &s=samples[col]; float fx=coords[col].fx;
                for (int ch=0; ch<3; ++ch)
                    split[ch*320*320+(row+lb.top)*320+col+lb.left]=clip(std::lround(
                        (s[0][ch]+(s[1][ch]-s[0][ch])*fx)*(1-fy)+(s[2][ch]+(s[3][ch]-s[2][ch])*fx)*fy));
            }
            interpolation+=now_ms(CLOCK_THREAD_CPUTIME_ID)-tick;
        }
        double split_wall=now_ms()-start, split_cpu=now_ms(CLOCK_THREAD_CPUTIME_ID)-cpu;
        int error=0; for (size_t i=0;i<normal.size();++i) error=std::max(error,std::abs(int(normal[i])-int(split[i])));
        std::printf("PROFILE {\"iteration\":%d,\"original_wall_ms\":%.3f,\"original_cpu_ms\":%.3f,\"padding_cpu_ms\":%.3f,\"coordinates_cpu_ms\":%.3f,\"nv21_rgb_cpu_ms\":%.3f,\"bilinear_round_nchw_cpu_ms\":%.3f,\"split_wall_ms\":%.3f,\"split_cpu_ms\":%.3f,\"max_difference\":%d}\n",
            iteration,normal_wall,normal_cpu,pad,coordinate,conversion,interpolation,split_wall,split_cpu,error);
        if (error) return 4;
    }
}
