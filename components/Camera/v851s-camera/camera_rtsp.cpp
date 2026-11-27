#include <atomic>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <semaphore.h>
#include <time.h>
#include <ctime>
#include <vector>
#include <fcntl.h>
#include <net/if.h>
#include <netinet/in.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <unistd.h>
#include "vencoder.h"
#include "TinyServer.h"
#include "yolo_viplite.h"
#include "lane_viplite.h"
#include "trilitenet_viplite.h"
#include "pinet_viplite.h"
#include "encoding_config.h"
#include "sync_metadata.h"

namespace {
VideoEncoder *encoder = nullptr;
TinyServer *server = nullptr;
MediaStream *stream = nullptr;
VencInputBuffer input = {};
VencCbType callbacks = {};
sem_t input_done;
bool semaphore_ready = false;
std::atomic<int> input_result{0};
std::atomic<bool> request_keyframe{false};
std::vector<unsigned char> headers, packet;
unsigned width, height, fps;
uint64_t origin = 0, frames = 0, bytes = 0;
int64_t last_slot = -1;
double started = 0;
YoloViplite detector;
LaneViplite lane_detector;
TriLiteViplite trilite_detector;
PinetViplite pinet_detector;
LaneLine lane_lines[5];
int lane_count=0;
int lane_pixels=0;
int pinet_lane_count=0;
const char *active_mode="stream";
char requested_mode[16]="stream";
const char *detection_error="";
const char *detection_phase="idle";
double model_load_ms=0;
bool detection_allowed=false;
double last_mode_check=0;
double copy_ms=0,draw_ms=0,encode_ms=0,publish_ms=0,pipeline_ms=0;
double sum_run=0,sum_cache=0,sum_copy=0,sum_draw=0,sum_encode=0,sum_publish=0,sum_pipeline=0;

bool detection_enabled=false;
int camera_full_range=1, person_count=0;
PersonBox person_boxes[100];
YoloTiming last_timing={};
uint64_t detection_frames=0, measured_frames=0;
double sum_pre=0,sum_infer=0,sum_post=0,last_status=0;
FILE *benchmark=nullptr;
EncodingConfig encoding;
uint32_t loaded_encoding_hash=0;

double now() {
    timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}
int parameter(VENC_INDEXTYPE index, void *value) {
    int result = VencSetParameter(encoder, index, value);
    if (result) std::fprintf(stderr, "[ERROR] Venc parameter %d: %d\n", index, result);
    return result;
}
int event(VideoEncoder *, void *, VencEventType, unsigned, unsigned, void *) { return 0; }
int done(VideoEncoder *, void *, VencCbInputBufferDoneInfo *info) {
    input_result.store(info->nResult);
    sem_post(&input_done);
    return 0;
}
void new_client(void *) { request_keyframe.store(true); }
void status();
const char *model_path(const char *mode) {
    bool lane=!std::strcmp(mode,"lane"), trilite=!std::strcmp(mode,"trilitenet"), pinet=!std::strcmp(mode,"pinet"), sign=!std::strcmp(mode,"sign");
    const char *override_path=std::getenv(lane?"NPU_LANE_MODEL":trilite?"NPU_TRILITENET_MODEL":pinet?"NPU_PINET_MODEL":sign?"NPU_SIGN_MODEL":"NPU_MODEL");
    return override_path?override_path:(lane?"/mnt/UDISK/npu/clrnet.nb":trilite?"/mnt/UDISK/npu/trilitenet_base.nb":pinet?"/mnt/UDISK/npu/pinet_3h.nb":sign?"/mnt/UDISK/npu/yolo8n_sign.nb":"/mnt/UDISK/npu/yolov8s.nb");
}
void switch_detector(const char *mode) {
    std::snprintf(requested_mode,sizeof(requested_mode),"%s",mode);
    detector.close(); lane_detector.close(); trilite_detector.close(); pinet_detector.close();
    detection_enabled=false; detection_error="";
    person_count=lane_count=lane_pixels=pinet_lane_count=0;
    last_timing={}; detection_frames=measured_frames=0;
    sum_pre=sum_infer=sum_post=sum_run=sum_cache=sum_copy=sum_draw=sum_encode=sum_publish=sum_pipeline=0;
    copy_ms=draw_ms=encode_ms=publish_ms=pipeline_ms=0;
    if (benchmark) { std::fclose(benchmark); benchmark=nullptr; }
    if (!std::strcmp(mode,"stream")) {
        active_mode="stream";
        detection_phase="disabled";
        model_load_ms=0;
        request_keyframe.store(true);
        std::fprintf(stderr,"[INFO] Stream only: model loading and inference disabled\n");
        return;
    }
    bool lane=!std::strcmp(mode,"lane"), trilite=!std::strcmp(mode,"trilitenet"), pinet=!std::strcmp(mode,"pinet");
    active_mode=lane?"lane":trilite?"trilitenet":pinet?"pinet":!std::strcmp(mode,"sign")?"sign":"person";
    detection_phase="loading"; status();
    double load_start=now();
    detection_enabled=lane?lane_detector.open(model_path("lane")):trilite?trilite_detector.open(model_path("trilitenet")):pinet?pinet_detector.open(model_path("pinet")):detector.open(model_path(active_mode),!std::strcmp(active_mode,"sign"));
    if (!detection_enabled && (lane || trilite || pinet || !std::strcmp(mode,"sign"))) {
        lane_detector.close(); trilite_detector.close(); pinet_detector.close(); active_mode="person";
        detection_error=lane?"CLRNet initialization failed; returned to person":trilite?"TriLiteNet initialization failed; returned to person":pinet?pinet_detector.error():"Sign initialization failed; returned to person";
        detection_enabled=detector.open(model_path("person"));
    }
    if (!detection_enabled) detection_error="Detector initialization failed; video only";
    model_load_ms=(now()-load_start)*1000;
    detection_phase=detection_enabled?"ready":"failed";
    if (!std::strcmp(active_mode,"person") && access("/run/camera-rtsp.lane-error",F_OK)==0)
        detection_error="Previous CLRNet NPU run failed; returned to person";
    if (!std::strcmp(active_mode,"person") && access("/run/camera-rtsp.trilitenet-error",F_OK)==0)
        detection_error="Previous TriLiteNet NPU run failed; returned to person";
    if (!std::strcmp(active_mode,"person") && access("/run/camera-rtsp.pinet-error",F_OK)==0)
        detection_error="Previous PiNet NPU run failed; returned to person";
    benchmark=std::fopen("/run/npu-benchmark.jsonl","w");
    request_keyframe.store(true);
    std::fprintf(stderr,"[INFO] Detector requested=%s active=%s enabled=%d error=%s\n",requested_mode,active_mode,detection_enabled,detection_error);
}
bool check_detector() {
    if (now()-last_mode_check<1) return false;
    last_mode_check=now();
    if (encoding_file_hash()!=loaded_encoding_hash) return true;
    char mode[16]={};
    FILE *file=std::fopen("/etc/camera-rtsp.detector","r");
    if (!file) return false;
    bool valid=std::fscanf(file,"%15s",mode)==1 && (!std::strcmp(mode,"stream") || !std::strcmp(mode,"person") || !std::strcmp(mode,"lane") || !std::strcmp(mode,"sign") || !std::strcmp(mode,"trilitenet") || !std::strcmp(mode,"pinet"));
    std::fclose(file);
    // Exit normally through stream_close. The supervisor starts the selected
    // model in a fresh process, after the old VIPLite heap has been released.
    bool allowed=std::getenv("NPU_MODEL") || access("/etc/camera-rtsp.npu-enabled",F_OK)==0;
    return valid && (!std::strcmp(mode,"stream") || allowed) && std::strcmp(mode,requested_mode);
}

unsigned memory_kb(const char *path, const char *key) {
    FILE *file = std::fopen(path, "r");
    if (!file) return 0;
    char line[256], name[64]; unsigned value = 0, result = 0;
    while (std::fgets(line, sizeof(line), file)) {
        if (std::sscanf(line, "%63s %u", name, &value) == 2 && !std::strcmp(name, key)) { result = value; break; }
    }
    std::fclose(file); return result;
}
void status() {
    double wall = now(), elapsed = wall - started;
    static double previous_wall = 0, previous_cpu = 0;
    double cpu = (double)std::clock() / CLOCKS_PER_SEC;
    double cpu_percent = previous_wall > 0 && wall > previous_wall ? 100 * (cpu - previous_cpu) / (wall - previous_wall) : 0;
    previous_wall = wall; previous_cpu = cpu;
    FILE *out = std::fopen("/run/camera-rtsp.json.new", "w");
    if (!out) return;
    std::fprintf(out, "{\"codec\":\"h264\",\"width\":%u,\"height\":%u,\"target_fps\":%u,\"frames\":%llu,\"fps\":%.3f,\"kbps\":%.1f,\"uptime_s\":%.1f,\"cpu_percent\":%.1f,\"rss_kb\":%u,\"available_kb\":%u,",
        width, height, fps, (unsigned long long)frames, frames > 1 ? (frames - 1) / elapsed : 0,
        elapsed > 0.1 ? bytes * 8 / elapsed / 1000 : 0, elapsed, cpu_percent,
        memory_kb("/proc/self/status", "VmRSS:"), memory_kb("/proc/meminfo", "MemAvailable:"));
    std::fprintf(out,"\"encoding\":{\"revision\":\"%s\",\"bitrate_kbps\":%d,\"gop\":%d,\"profile\":\"%s\",\"rc_mode\":\"%s\",\"qp_min\":%d,\"qp_max\":%d,\"qp_init\":%d,\"vbr_quality\":%d,\"rollback\":%s},",
        encoding.revision,encoding.bitrate_kbps,encoding.gop,encoding.profile,encoding.rc_mode,
        encoding.qp_min,encoding.qp_max,encoding.qp_init,encoding.vbr_quality,
        access("/run/camera-rtsp.encoding-error",F_OK)==0?"true":"false");
    std::fprintf(out,"\"detection\":{\"enabled\":%s,\"mode\":\"%s\",\"requested_mode\":\"%s\",\"phase\":\"%s\",\"model_load_ms\":%.3f,\"error\":\"%s\",\"score_threshold\":%.2f,\"preprocessing\":\"%s\",\"persons\":%d,\"lanes\":%d,\"frames\":%llu,\"measured_frames\":%llu,\"warmup_frames\":5,\"preprocess_ms\":%.3f,\"npu_infer_ms\":%.3f,\"postprocess_ms\":%.3f,\"vip_run_ms\":%.3f,\"cache_ms\":%.3f,\"mean_preprocess_ms\":%.3f,\"mean_npu_infer_ms\":%.3f,\"mean_postprocess_ms\":%.3f,",
        detection_enabled?"true":"false",active_mode,requested_mode,detection_phase,model_load_ms,detection_error,
        !std::strcmp(active_mode,"stream")?0:!std::strcmp(active_mode,"lane")?.40:.25,
        !std::strcmp(active_mode,"stream")?"none":!std::strcmp(active_mode,"lane")?"cpu-bgr-bilinear":(!std::strcmp(active_mode,"trilitenet")||!std::strcmp(active_mode,"pinet"))?"nv21-to-bgr-planar":detector.preprocessing(),!std::strcmp(active_mode,"person")?person_count:0,!std::strcmp(active_mode,"trilitenet")?(lane_pixels?1:0):!std::strcmp(active_mode,"pinet")?pinet_lane_count:lane_count,
        (unsigned long long)detection_frames,(unsigned long long)measured_frames,
        last_timing.preprocess_ms,last_timing.infer_ms,last_timing.postprocess_ms,last_timing.npu_run_ms,last_timing.cache_ms,
        measured_frames?sum_pre/measured_frames:0,measured_frames?sum_infer/measured_frames:0,measured_frames?sum_post/measured_frames:0);
    std::fprintf(out,"\"signs\":%d,\"lane_pixels\":%d,\"input_width\":%d,\"input_height\":%d,\"padding_value\":114,",
        !std::strcmp(active_mode,"sign")?person_count:0,
        !std::strcmp(active_mode,"trilitenet")?lane_pixels:0,
        !std::strcmp(active_mode,"stream")?0:!std::strcmp(active_mode,"lane")?800:!std::strcmp(active_mode,"trilitenet")?640:!std::strcmp(active_mode,"pinet")?512:detector.input_size(),
        !std::strcmp(active_mode,"stream")?0:!std::strcmp(active_mode,"lane")?320:!std::strcmp(active_mode,"trilitenet")?480:!std::strcmp(active_mode,"pinet")?256:detector.input_size());
    double denominator=measured_frames?measured_frames:1;
    std::fprintf(out,"\"copy_ms\":%.3f,\"draw_ms\":%.3f,\"encode_ms\":%.3f,\"publish_ms\":%.3f,\"pipeline_ms\":%.3f,\"mean_vip_run_ms\":%.3f,\"mean_cache_ms\":%.3f,\"mean_copy_ms\":%.3f,\"mean_draw_ms\":%.3f,\"mean_encode_ms\":%.3f,\"mean_publish_ms\":%.3f,\"mean_pipeline_ms\":%.3f}}\n",
        copy_ms,draw_ms,encode_ms,publish_ms,pipeline_ms,sum_run/denominator,sum_cache/denominator,
        sum_copy/denominator,sum_draw/denominator,sum_encode/denominator,sum_publish/denominator,sum_pipeline/denominator);
    std::fclose(out);
    std::rename("/run/camera-rtsp.json.new", "/run/camera-rtsp.json");
    // Camera discovery/health travels over Wi-Fi, independently of the ToF UART.
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_NONBLOCK, 0);
    if (fd < 0) return;
    int enabled = 1;
    setsockopt(fd, SOL_SOCKET, SO_BROADCAST, &enabled, sizeof(enabled));
    ifreq request = {};
    std::strncpy(request.ifr_name, "wlan0", sizeof(request.ifr_name) - 1);
    if (ioctl(fd, SIOCGIFBRDADDR, &request) == 0) {
        sockaddr_in destination = *reinterpret_cast<sockaddr_in *>(&request.ifr_broadaddr);
        destination.sin_port = htons(8516);
        char message[4096];
        FILE *file = std::fopen("/run/camera-rtsp.json", "r");
        if (file) {
            size_t length = std::fread(message, 1, sizeof(message), file);
            std::fclose(file);
            sendto(fd, message, length, MSG_DONTWAIT, reinterpret_cast<sockaddr *>(&destination), sizeof(destination));
        }
    }
    close(fd);
}
}

extern "C" void stream_close() {
    if (server) server->stop();
    if (encoder) { VencPause(encoder); VencDestroy(encoder); encoder = nullptr; }
    if (semaphore_ready) { sem_destroy(&input_done); semaphore_ready = false; }
    delete stream; stream = nullptr;
    delete server; server = nullptr;
    if (benchmark) { std::fclose(benchmark); benchmark=nullptr; }
    detector.close(); lane_detector.close(); trilite_detector.close(); pinet_detector.close(); detection_enabled=false;
}

extern "C" int stream_open(unsigned w, unsigned h, unsigned rate, int full_range) {
    width = w; height = h; fps = rate;
    started=now();
    camera_full_range=full_range;
    loaded_encoding_hash=encoding_file_hash();
    if (!encoding.load(fps)) { std::fprintf(stderr,"[ERROR] Invalid encoding configuration\n"); return -1; }
    detection_allowed=std::getenv("NPU_MODEL") || access("/etc/camera-rtsp.npu-enabled",F_OK)==0;
    {
        char mode[16]="stream";
        if (detection_allowed) std::strcpy(mode,"person");
        FILE *file=std::fopen("/etc/camera-rtsp.detector","r");
        if (file) { if (std::fscanf(file,"%15s",mode)!=1) std::strcpy(mode,"person"); std::fclose(file); }
        switch_detector(!detection_allowed || !std::strcmp(mode,"stream")?"stream":!std::strcmp(mode,"lane")?"lane":!std::strcmp(mode,"trilitenet")?"trilitenet":!std::strcmp(mode,"pinet")?"pinet":!std::strcmp(mode,"sign")?"sign":"person");
    }
    if (sem_init(&input_done, 0, 0)) return -1;
    semaphore_ready = true;
    encoder = VencCreate(VENC_CODEC_H264);
    if (!encoder) { std::fprintf(stderr, "[ERROR] VencCreate H264 failed\n"); return -1; }
    VencH264Param h264 = {};
    h264.sProfileLevel.nProfile = !std::strcmp(encoding.profile,"main")?VENC_H264ProfileMain:
        !std::strcmp(encoding.profile,"high")?VENC_H264ProfileHigh:VENC_H264ProfileBaseline;
    h264.sProfileLevel.nLevel = width>640 || height>480?VENC_H264Level31:VENC_H264Level3;
    h264.nFramerate = h264.nSrcFramerate = fps;
    h264.nBitrate = encoding.bitrate_kbps*1000;
    h264.nMaxKeyInterval = encoding.gop;
    h264.nCodingMode = VENC_FRAME_CODING;
    h264.sGopParam.eGopMode = AW_NORMALP;
    h264.sRcParam.eRcMode = !std::strcmp(encoding.rc_mode,"vbr")?AW_VBR:
        !std::strcmp(encoding.rc_mode,"fixqp")?AW_FIXQP:AW_CBR;
    h264.sRcParam.uStatTime=1;
    if (h264.sRcParam.eRcMode==AW_VBR) {
        h264.sRcParam.sVbrParam.uMaxBitRate=encoding.bitrate_kbps*1000;
        h264.sRcParam.sVbrParam.nMovingTh=20;
        h264.sRcParam.sVbrParam.nQuality=encoding.vbr_quality;
        h264.sRcParam.sVbrParam.nIFrmBitsCoef=10;
        h264.sRcParam.sVbrParam.nPFrmBitsCoef=10;
    }
    if (h264.sRcParam.eRcMode==AW_FIXQP) {
        h264.sRcParam.sFixQp.bEnable=1;
        h264.sRcParam.sFixQp.nIQp=h264.sRcParam.sFixQp.nPQp=encoding.qp_init;
    }
    h264.sQPRange.nMinqp = h264.sQPRange.nMinPqp = encoding.qp_min;
    h264.sQPRange.nMaxqp = h264.sQPRange.nMaxPqp = encoding.qp_max;
    h264.sQPRange.nQpInit = encoding.qp_init;
    h264.sQPRange.bEnMbQpLimit=1;
    if (parameter(VENC_IndexParamH264Param, &h264)) return -1;
    int vbv = (width<=320?128:512) * 1024;
    if (parameter(VENC_IndexParamSetVbvSize, &vbv)) return -1;
    int frame_limit = (width>640?256:128) * 1024;
    if (parameter(VENC_IndexParamSetFrameLenThreshold, &frame_limit)) return -1;
    VencH264VideoSignal signal = {};
    signal.video_format = DEFAULT;
    signal.full_range_flag = full_range;
    signal.src_colour_primaries = signal.dst_colour_primaries = VENC_YCC;
    if (parameter(VENC_IndexParamH264VideoSignal, &signal)) return -1;
    VencBaseConfig base = {};
    base.nInputWidth = base.nDstWidth = width;
    base.nInputHeight = base.nDstHeight = height;
    base.nStride = (width + 15) & ~15u;
    base.eInputFormat = VENC_PIXEL_YVU420SP;
    base.bIsVbvNoCache = 1;
    if (VencInit(encoder, &base)) { std::fprintf(stderr, "[ERROR] VencInit failed\n"); return -1; }
    VencAllocateBufferParam allocation = {};
    allocation.nSizeY = base.nStride * ((height + 15) & ~15u);
    allocation.nSizeC = allocation.nSizeY / 2;
    if (VencAllocateInputBuf(encoder, &allocation, &input)) return -1;
    callbacks.EventHandler = event; callbacks.InputBufferDone = done;
    if (VencSetCallbacks(encoder, &callbacks, nullptr)) return -1;
    VencHeaderData info = {};
    if (VencGetParameter(encoder, VENC_IndexParamH264SPSPPS, &info) || info.nLength <= 0) return -1;
    headers.assign(info.pBuffer, info.pBuffer + info.nLength);
    server = TinyServer::createServer("0.0.0.0", 8554);
    if (!server) return -1;
    MediaStream::MediaStreamAttr attr = {};
    attr.videoType = MediaStream::MediaStreamAttr::VIDEO_TYPE_H264;
    attr.streamType = MediaStream::MediaStreamAttr::STREAM_TYPE_UNICAST;
    stream = server->createMediaStream("camera", attr);
    if (!stream) return -1;
    stream->setVideoFrameRate(fps);
    // Cache SPS/PPS before DESCRIBE, including clients joining after boot.
    stream->appendVideoData(headers.data(), headers.size(), 0, MediaStream::FRAME_DATA_TYPE_HEADER);
    stream->setNewClientCallback(new_client, nullptr);
    if (server->runWithNewThread() || VencStart(encoder)) return -1;
    std::fprintf(stderr, "[INFO] RTSP ready: rtsp://<board-ip>:8554/camera H264 Baseline %ux%u %u FPS 800 kbps\n", width, height, fps);
    return 0;
}

extern "C" int stream_frame(const unsigned char *y, const unsigned char *vu,
                              unsigned y_stride, unsigned vu_stride, uint64_t pts_us, unsigned timestamp_flags) {
    if (!origin) origin = pts_us;
    if (pts_us < origin) return -1;
    int64_t slot = (pts_us - origin) * fps / 1000000;
    if (slot <= last_slot) return 0;
    last_slot = slot;
    if (check_detector()) { std::fprintf(stderr,"[INFO] Restarting camera for detector selection\n"); return -1; }
    double pipeline_start=now();
    if (detection_enabled) {
        if (!detection_frames) { detection_phase="first_inference"; status(); }
        if (!std::strcmp(active_mode,"lane")) {
            lane_count=lane_detector.process(y,vu,width,height,y_stride,vu_stride,camera_full_range,lane_lines,last_timing);
            if (lane_count<0) {
                detection_enabled=false; detection_phase="failed";
                detection_error="CLRNet NPU run failed; returning to person";
                status();
                FILE *error=std::fopen("/run/camera-rtsp.lane-error","w");
                if (error) { std::fputs("NPU run failed\n",error); std::fclose(error); }
                FILE *mode=std::fopen("/etc/camera-rtsp.detector","w");
                if (mode) { std::fputs("person\n",mode); std::fclose(mode); }
                return -1;
            }
        } else if (!std::strcmp(active_mode,"trilitenet")) {
            lane_pixels=trilite_detector.process(y,vu,width,height,y_stride,vu_stride,camera_full_range,last_timing);
            if (lane_pixels<0) {
                detection_enabled=false; detection_phase="failed";
                detection_error="TriLiteNet NPU run failed; returning to person";
                status();
                FILE *error=std::fopen("/run/camera-rtsp.trilitenet-error","w");
                if (error) { std::fputs("NPU run failed\n",error); std::fclose(error); }
                FILE *mode=std::fopen("/etc/camera-rtsp.detector","w");
                if (mode) { std::fputs("person\n",mode); std::fclose(mode); }
                return -1;
            }
        } else if (!std::strcmp(active_mode,"pinet")) {
            pinet_lane_count=pinet_detector.process(y,vu,width,height,y_stride,vu_stride,camera_full_range,last_timing);
            if (pinet_lane_count<0) {
                detection_enabled=false; detection_phase="failed";
                detection_error="PiNet-3H NPU run failed; returning to person";
                status();
                FILE *error=std::fopen("/run/camera-rtsp.pinet-error","w");
                if (error) { std::fputs("NPU run failed\n",error); std::fclose(error); }
                FILE *mode=std::fopen("/etc/camera-rtsp.detector","w");
                if (mode) { std::fputs("person\n",mode); std::fclose(mode); }
                return -1;
            }
        } else {
            person_count=detector.process(y,vu,width,height,y_stride,vu_stride,camera_full_range,person_boxes,last_timing);
            if (person_count<0) { std::fprintf(stderr,"[ERROR] YOLO frame failed\n"); return -1; }
        }
        ++detection_frames;
        detection_phase="running";
    }
    if (request_keyframe.exchange(false)) { int force = 1; parameter(VENC_IndexParamForceKeyFrame, &force); }
    double stage_start=now();
    unsigned stride = (width + 15) & ~15u;
    for (unsigned row = 0; row < height; ++row) std::memcpy(input.pAddrVirY + row * stride, y + row * y_stride, width);
    for (unsigned row = 0; row < height / 2; ++row) std::memcpy(input.pAddrVirC + row * stride, vu + row * vu_stride, width);
    copy_ms=(now()-stage_start)*1000; stage_start=now();
    if (detection_enabled) {
        if (!std::strcmp(active_mode,"lane")) lane_draw_nv21(input.pAddrVirY,input.pAddrVirC,width,height,stride,lane_lines,lane_count);
        else if (!std::strcmp(active_mode,"trilitenet")) trilite_detector.draw_nv21(input.pAddrVirY,input.pAddrVirC,width,height,stride);
        else if (!std::strcmp(active_mode,"pinet")) pinet_detector.draw_nv21(input.pAddrVirY,input.pAddrVirC,width,height,stride);
        else yolo_draw_nv21_label(input.pAddrVirY,input.pAddrVirC,width,height,stride,person_boxes,person_count,!std::strcmp(active_mode,"sign"));
    }
    draw_ms=(now()-stage_start)*1000; stage_start=now();
    input.nPts = slot * 1000000 / fps;
    input.bNeedFlushCache = 1;
    if (VencQueueInputBuf(encoder, &input)) return -1;
    timespec deadline; clock_gettime(CLOCK_REALTIME, &deadline); deadline.tv_sec += 3;
    int result;
    do { result = sem_timedwait(&input_done, &deadline); } while (result && errno == EINTR);
    if (result || input_result.load()) { std::fprintf(stderr, "[ERROR] Hardware encode: wait=%d result=%d\n", result, input_result.load()); return -1; }
    VencOutputBuffer output = {};
    if (VencDequeueOutputBuf(encoder, &output)) return -1;
    encode_ms=(now()-stage_start)*1000; stage_start=now();
    bool key = output.nFlag & VENC_BUFFERFLAG_KEYFRAME;
    packet.clear();
    if (key) packet.insert(packet.end(), headers.begin(), headers.end());
    append_sync_sei(packet,pts_us,output.nPts,frames+1,timestamp_flags,origin);
    if (output.nSize0) packet.insert(packet.end(), output.pData0, output.pData0 + output.nSize0);
    if (output.nSize1) packet.insert(packet.end(), output.pData1, output.pData1 + output.nSize1);
    if (output.nSize2) packet.insert(packet.end(), output.pData2, output.pData2 + output.nSize2);
    stream->appendVideoData(packet.data(), packet.size(), output.nPts,
                           key ? MediaStream::FRAME_DATA_TYPE_I : MediaStream::FRAME_DATA_TYPE_P);
    bytes += packet.size();
    VencQueueOutputBuf(encoder, &output);
    publish_ms=(now()-stage_start)*1000;
    pipeline_ms=(now()-pipeline_start)*1000;
    if (detection_enabled && detection_frames>5) {
        ++measured_frames;
        sum_pre+=last_timing.preprocess_ms; sum_infer+=last_timing.infer_ms; sum_post+=last_timing.postprocess_ms;
        sum_run+=last_timing.npu_run_ms; sum_cache+=last_timing.cache_ms;
        sum_copy+=copy_ms; sum_draw+=draw_ms; sum_encode+=encode_ms; sum_publish+=publish_ms; sum_pipeline+=pipeline_ms;
    }
    if (benchmark && detection_enabled && detection_frames<=125) {
        std::fprintf(benchmark,"{\"mode\":\"%s\",\"frame\":%llu,\"camera_pts_us\":%llu,\"warmup\":%s,\"persons\":%d,\"signs\":%d,\"lanes\":%d,\"preprocess_ms\":%.3f,\"npu_infer_ms\":%.3f,\"postprocess_ms\":%.3f,\"vip_run_ms\":%.3f,\"cache_ms\":%.3f,\"copy_ms\":%.3f,\"draw_ms\":%.3f,\"encode_ms\":%.3f,\"publish_ms\":%.3f,\"pipeline_ms\":%.3f}\n",
            active_mode,(unsigned long long)detection_frames,(unsigned long long)pts_us,detection_frames<=5?"true":"false",!std::strcmp(active_mode,"person")?person_count:0,!std::strcmp(active_mode,"sign")?person_count:0,!std::strcmp(active_mode,"trilitenet")?(lane_pixels?1:0):!std::strcmp(active_mode,"pinet")?pinet_lane_count:lane_count,
            last_timing.preprocess_ms,last_timing.infer_ms,last_timing.postprocess_ms,last_timing.npu_run_ms,last_timing.cache_ms,
            copy_ms,draw_ms,encode_ms,publish_ms,pipeline_ms);
        std::fflush(benchmark);
    }
    if (!frames) started = now();
    ++frames;
    if (frames == 1 || now()-last_status>=5) { status(); last_status=now(); }
    return 1;
}
