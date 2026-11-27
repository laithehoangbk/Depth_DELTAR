#include "lane_core.h"
#include <algorithm>
#include <cmath>
#include <vector>

namespace {
int bound(int x, int low, int high) { return std::max(low, std::min(high, x)); }
void bgr_row(const uint8_t *y, const uint8_t *vu, int w, int row, int ys, int vs,
             bool full, uint8_t *out) {
    for (int x=0; x<w; ++x) {
        int c=std::max(0, int(y[row*ys+x])-(full?0:16))*(full?256:298);
        int v=int(vu[(row/2)*vs+(x&~1)])-128, u=int(vu[(row/2)*vs+(x&~1)+1])-128;
        out[x*3]=bound((c+(full?454:516)*u+128)>>8,0,255);
        out[x*3+1]=bound((c-(full?88:100)*u-(full?183:208)*v+128)>>8,0,255);
        out[x*3+2]=bound((c+(full?359:409)*v+128)>>8,0,255);
    }
}
void dot(uint8_t *y, uint8_t *vu, int w, int h, int stride, int x, int row) {
    if (x<0 || x>=w || row<0 || row>=h) return;
    y[row*stride+x]=150;
    vu[(row/2)*stride+(x&~1)]=21; vu[(row/2)*stride+(x&~1)+1]=44;
}
}

extern "C" int lane_preprocess(const uint8_t *y,const uint8_t *vu,int w,int h,int ys,int vs,int full,uint8_t *out) {
    if (!y || !vu || !out || w<2 || h<2 || ((w|h)&1) || ys<w || vs<w) return -1;
    int crop=int(std::nearbyint(h*160.0/720));
    std::vector<uint8_t> rows(w*6);
    for (int row=0; row<320; ++row) {
        float sy=std::max(0.f,(row+.5f)*(h-crop)/320-.5f);
        int y0=int(sy)+crop, y1=std::min(y0+1,h-1); float fy=sy-int(sy);
        bgr_row(y,vu,w,y0,ys,vs,full,rows.data());
        bgr_row(y,vu,w,y1,ys,vs,full,rows.data()+w*3);
        for (int col=0; col<800; ++col) {
            float sx=std::max(0.f,(col+.5f)*w/800-.5f);
            int x0=int(sx), x1=std::min(x0+1,w-1); float fx=sx-x0;
            for (int ch=0; ch<3; ++ch) {
                float a=rows[x0*3+ch], b=rows[x1*3+ch];
                float c=rows[w*3+x0*3+ch], d=rows[w*3+x1*3+ch];
                out[ch*256000+row*800+col]=bound(int(std::nearbyint((a+(b-a)*fx)*(1-fy)+(c+(d-c)*fx)*fy)),0,255);
            }
        }
    }
    return 0;
}

extern "C" int lane_decode(const float *p,int w,int h,LaneLine *lanes,int capacity) {
    if (!p || !lanes || w<2 || h<2 || capacity<1) return -1;
    struct Candidate { float score; int prior; };
    std::vector<Candidate> candidates;
    for (int i=0; i<192; ++i) {
        bool valid=true;
        for (int j=0;j<78;++j) valid=valid && std::isfinite(p[i*78+j]);
        if (!valid) continue;
        float delta=p[i*78]-p[i*78+1];
        float score=1.f/(1.f+std::exp(std::max(-80.f,std::min(80.f,delta))));
        if (score>=.40f) candidates.push_back({score,i});
    }
    std::sort(candidates.begin(),candidates.end(),[](const Candidate &a,const Candidate &b) { return a.score>b.score; });
    std::vector<Candidate> keep;
    for (const auto &candidate:candidates) {
        const float *a=p+candidate.prior*78;
        bool suppressed=false;
        for (const auto &selected:keep) {
            const float *b=p+selected.prior*78;
            int sa=bound(int(a[2]*71+.5f),0,71), sb=bound(int(b[2]*71+.5f),0,71);
            int start=std::max(sa,sb);
            int ea=int(sa+a[5]*71-1+.5f-((a[5]*71-1)<0));
            int eb=int(sb+b[5]*71-1+.5f-((b[5]*71-1)<0));
            int end=std::min(71,std::min(ea,eb));
            float distance=0;
            for (int k=start;k<=end;++k) distance+=std::fabs(a[k+6]-b[k+6])*799;
            if (end>=start && distance<50*(end-start+1)) { suppressed=true; break; }
        }
        if (!suppressed) keep.push_back(candidate);
        if (keep.size()==5) break;
    }
    int count=0;
    for (const auto &candidate:keep) {
        const float *a=p+candidate.prior*78;
        int start=bound(int(std::nearbyint(a[2]*71)),0,71);
        int end=std::min(start+int(std::nearbyint(a[5]*71))-1,71);
        int prefix=start;
        while (prefix>0 && a[prefix-1+6]>=0 && a[prefix-1+6]<=1) --prefix;
        LaneLine lane={}; lane.prior=candidate.prior; lane.score=candidate.score;
        for (int k=71;k>=0;--k) {
            float x=a[k+6];
            if (k>end || k<prefix || x<0 || x>1) continue;
            lane.points[lane.count++]={x*w,float(((1.0-k/71.0)*560+160)/720*h)};
        }
        if (lane.count>1) lanes[count++]=lane;
        if (count==capacity) break;
    }
    return count;
}

extern "C" int lane_postprocess(const uint8_t *raw,float scale,int zero,int w,int h,LaneLine *lanes,int capacity) {
    if (!raw || !std::isfinite(scale) || scale<=0 || zero<0 || zero>255) return -1;
    float predictions[192*78];
    for (int i=0;i<192*78;++i) predictions[i]=(int(raw[i])-zero)*scale;
    return lane_decode(predictions,w,h,lanes,capacity);
}

extern "C" void lane_draw_nv21(uint8_t *y,uint8_t *vu,int w,int h,int stride,const LaneLine *lanes,int count) {
    if (!y || !vu || !lanes || w<2 || h<2 || ((w|h)&1) || stride<w) return;
    for (int i=0;i<count;++i) for (int k=1;k<lanes[i].count;++k) {
        int x=bound(int(std::lround(lanes[i].points[k-1].x)),0,w-1);
        int row=bound(int(std::lround(lanes[i].points[k-1].y)),0,h-1);
        int tx=bound(int(std::lround(lanes[i].points[k].x)),0,w-1);
        int ty=bound(int(std::lround(lanes[i].points[k].y)),0,h-1);
        int dx=std::abs(tx-x), dy=-std::abs(ty-row), sx=x<tx?1:-1, sy=row<ty?1:-1, error=dx+dy;
        for (;;) {
            for (int yy=-1;yy<=1;++yy) for (int xx=-1;xx<=1;++xx) dot(y,vu,w,h,stride,x+xx,row+yy);
            if (x==tx && row==ty) break;
            int e=error*2;
            if (e>=dy) { error+=dy; x+=sx; }
            if (e<=dx) { error+=dx; row+=sy; }
        }
    }
}
