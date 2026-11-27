#ifndef CAMERA_ENCODING_CONFIG_H
#define CAMERA_ENCODING_CONFIG_H
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cerrno>
#include <cstdint>

inline uint32_t encoding_file_hash(const char *path="/etc/camera-rtsp.conf") {
    FILE *f=std::fopen(path,"rb");
    if (!f) return 0;
    uint32_t hash=2166136261u; int c;
    while ((c=std::fgetc(f))!=EOF) hash=(hash^uint32_t(c))*16777619u;
    std::fclose(f); return hash;
}
struct EncodingConfig {
    int bitrate_kbps=800, gop=8, qp_min=20, qp_max=45, qp_init=28, vbr_quality=15;
    const char *profile="baseline", *rc_mode="cbr", *revision="default";
    bool number(const char *key,int &value,int low,int high) {
        const char *s=std::getenv(key);
        if (!s) return true;
        char *end=nullptr; errno=0; long n=std::strtol(s,&end,10);
        if (errno || end==s || *end || n<low || n>high) {
            std::fprintf(stderr,"[ERROR] %s must be in [%d,%d]\n",key,low,high); return false;
        }
        value=int(n);return true;
    }
    bool load(unsigned fps) {
        gop=int((fps+1)/2);
        if (!number("CAMERA_BITRATE_KBPS",bitrate_kbps,200,4000) ||
            !number("CAMERA_GOP",gop,1,150) || !number("CAMERA_QP_MIN",qp_min,10,45) ||
            !number("CAMERA_QP_MAX",qp_max,10,45) || !number("CAMERA_QP_INIT",qp_init,10,45) ||
            !number("CAMERA_VBR_QUALITY",vbr_quality,1,20)) return false;
        if (qp_min>qp_init || qp_init>qp_max) return false;
        const char *s=std::getenv("CAMERA_PROFILE"); if(s)profile=s;
        if (std::strcmp(profile,"baseline") && std::strcmp(profile,"main") && std::strcmp(profile,"high")) return false;
        s=std::getenv("CAMERA_RC_MODE"); if(s)rc_mode=s;
        if (std::strcmp(rc_mode,"cbr") && std::strcmp(rc_mode,"vbr") && std::strcmp(rc_mode,"fixqp")) return false;
        s=std::getenv("CAMERA_CONFIG_ID"); if(s)revision=s;
        if (std::strcmp(revision,"default")) {
            if (std::strlen(revision)!=16) return false;
            for (const char *p=revision;*p;++p) if (!(*p>='0'&&*p<='9') && !(*p>='a'&&*p<='f')) return false;
        }
        return true;
    }
};
#endif
