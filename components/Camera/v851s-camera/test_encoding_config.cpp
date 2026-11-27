#include "encoding_config.h"
#include <cassert>
#include <fstream>
int main() {
    EncodingConfig defaults;
    assert(defaults.load(15) && defaults.gop==8 && defaults.bitrate_kbps==800);
    setenv("CAMERA_QP_MAX","32",1);
    setenv("CAMERA_PROFILE","high",1);
    setenv("CAMERA_RC_MODE","vbr",1);
    setenv("CAMERA_CONFIG_ID","1234567890abcdef",1);
    EncodingConfig configured;
    assert(configured.load(30) && configured.gop==15 && configured.qp_max==32);
    setenv("CAMERA_GOP","8; reboot",1);
    EncodingConfig invalid;
    assert(!invalid.load(15));
    unsetenv("CAMERA_GOP");
    setenv("CAMERA_QP_MIN","33",1);
    assert(!invalid.load(15));
    unsetenv("CAMERA_QP_MIN");
    setenv("CAMERA_CONFIG_ID","quoted\"revision!",1);
    assert(!invalid.load(15));
    char filename[]="/tmp/camera-encoding-test-XXXXXX";
    int fd=mkstemp(filename);assert(fd>=0);std::fclose(fdopen(fd,"w"));
    uint32_t before=encoding_file_hash(filename);
    {std::ofstream out(filename);out<<"CAMERA_FPS=20\n";}
    assert(before!=encoding_file_hash(filename));
    std::remove(filename);
    assert(encoding_file_hash(filename)==0);
    std::puts("PASS: encoding defaults, limits, safe revision, file change detection");
}
