#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <sunxi_camera_v2.h>

/* Scalar ISP API declarations from this board SDK's libisp/isp.h.
 * The ISP supplies automatic exposure/white balance for the CSI Bayer sensor. */
extern int media_dev_init(void);
extern void media_dev_exit(void);
extern int isp_init(int);
extern int isp_run(int);
extern int isp_stop(int);
extern int isp_pthread_join(int);
extern int isp_exit(int);

#define BUFFER_COUNT 3
#define MAX_PLANES 2
struct plane { void *data; size_t length; };
static volatile sig_atomic_t interrupted;
static void on_signal(int sig) { (void)sig; interrupted = 1; }

static int env_number(const char *name, int fallback, int low, int high)
{
    const char *value = getenv(name);
    if (!value) return fallback;
    char *end;
    errno = 0;
    long n = strtol(value, &end, 10);
    if (errno || end == value || *end || n < low || n > high) {
        fprintf(stderr, "[ERROR] %s must be in [%d, %d]\n", name, low, high);
        exit(2);
    }
    return (int)n;
}

static int xioctl(int fd, unsigned long request, void *arg)
{
    int rc;
    do { rc = ioctl(fd, request, arg); } while (rc < 0 && errno == EINTR && !interrupted);
    return rc;
}

static double seconds(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

#ifdef CAMERA_RTSP
extern int stream_open(unsigned width, unsigned height, unsigned fps, int full_range);
extern int stream_frame(const unsigned char *y, const unsigned char *vu,
                        unsigned y_stride, unsigned vu_stride, uint64_t pts_us, unsigned timestamp_flags);
extern void stream_close(void);
#else
static unsigned char clip(int value)
{
    return value < 0 ? 0 : value > 255 ? 255 : (unsigned char)value;
}

static int save_image(const char *prefix, const unsigned char *y,
                      const unsigned char *vu, unsigned width, unsigned height,
                      unsigned y_stride, unsigned vu_stride, int full_range)
{
    char path[512];
    if (snprintf(path, sizeof(path), "%s.nv21", prefix) >= (int)sizeof(path)) return -1;
    FILE *out = fopen(path, "wb");
    if (!out) return -1;
    int failed = 0;
    for (unsigned row = 0; row < height; ++row)
        if (fwrite(y + row * y_stride, 1, width, out) != width) failed = 1;
    for (unsigned row = 0; row < height / 2; ++row)
        if (fwrite(vu + row * vu_stride, 1, width, out) != width) failed = 1;
    if (fclose(out)) failed = 1;
    if (failed) return -1;
    printf("[INFO] Saved %s (%ux%u NV21, packed)\n", path, width, height);
    if (snprintf(path, sizeof(path), "%s.ppm", prefix) >= (int)sizeof(path)) return -1;
    out = fopen(path, "wb");
    if (!out) return -1;
    unsigned char rgb[1280 * 3];
    if (fprintf(out, "P6\n%u %u\n255\n", width, height) < 0) failed = 1;
    /* Use the returned colorspace: JPEG = full range, SMPTE170M = limited. */
    for (unsigned row = 0; row < height; ++row) {
        for (unsigned col = 0; col < width; ++col) {
            int c = (int)y[row * y_stride + col] - (full_range ? 0 : 16);
            int v = (int)vu[(row / 2) * vu_stride + (col & ~1u)] - 128;
            int u = (int)vu[(row / 2) * vu_stride + (col & ~1u) + 1] - 128;
            if (c < 0) c = 0;
            if (full_range) {
                rgb[3 * col] = clip((256 * c + 359 * v + 128) >> 8);
                rgb[3 * col + 1] = clip((256 * c - 88 * u - 183 * v + 128) >> 8);
                rgb[3 * col + 2] = clip((256 * c + 454 * u + 128) >> 8);
            } else {
                rgb[3 * col] = clip((298 * c + 409 * v + 128) >> 8);
                rgb[3 * col + 1] = clip((298 * c - 100 * u - 208 * v + 128) >> 8);
                rgb[3 * col + 2] = clip((298 * c + 516 * u + 128) >> 8);
            }
        }
        if (fwrite(rgb, 3, width, out) != width) failed = 1;
    }
    if (fclose(out)) failed = 1;
    if (!failed) printf("[INFO] Saved %s (RGB)\n", path);
    return failed ? -1 : 0;
}
#endif

int main(void)
{
    const char *device = getenv("CAMERA_DEVICE");
    if (!device) device = "/dev/video0";
#ifndef CAMERA_RTSP
    const char *prefix = getenv("CAMERA_OUTPUT");
    if (!prefix) prefix = "/tmp/camera-frame";
#endif
    int width = env_number("CAMERA_WIDTH", 640, 32, 1280);
    int height = env_number("CAMERA_HEIGHT", 480, 32, 720);
    int fps = env_number("CAMERA_FPS", 15, 1, 30);
#ifdef CAMERA_RTSP
    int count = env_number("CAMERA_FRAMES", 0, 0, 1000000);
#else
    int count = env_number("CAMERA_FRAMES", 60, 2, 1000000);
#endif
    int warmup = env_number("CAMERA_WARMUP", 20, 0, 300);
    if ((width | height) & 1) { fprintf(stderr, "[ERROR] NV21 requires even dimensions\n"); return 2; }
    struct sigaction action = {0};
    action.sa_handler = on_signal;
    sigaction(SIGINT, &action, NULL);
    sigaction(SIGTERM, &action, NULL);
    setvbuf(stdout, NULL, _IOLBF, 0);
    int result = 1, fd = -1, media = 0, isp = 0, running = 0, streaming = 0;
    struct plane buffers[BUFFER_COUNT][MAX_PLANES] = {{{0}}};
    enum v4l2_buf_type type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
    struct v4l2_requestbuffers request = { .count = BUFFER_COUNT, .type = type, .memory = V4L2_MEMORY_MMAP };
#define CHECK(call) do { if ((call) < 0) { fprintf(stderr, "[ERROR] %s: %s\n", #call, strerror(errno)); goto cleanup; } } while (0)
#define ISP_CHECK(call) do { int rc = (call); if (rc != 0) { fprintf(stderr, "[ERROR] %s returned %d\n", #call, rc); goto cleanup; } } while (0)
    fd = open(device, O_RDWR | O_NONBLOCK | O_CLOEXEC);
    CHECK(fd);
    struct v4l2_capability capability = {0};
    CHECK(xioctl(fd, VIDIOC_QUERYCAP, &capability));
    unsigned caps = capability.capabilities & V4L2_CAP_DEVICE_CAPS ? capability.device_caps : capability.capabilities;
    /* This Tina sunxi-vin driver sets DEVICE_CAPS but only writes EXT_PIX_FORMAT
     * into device_caps; its actual capture/streaming flags are in capabilities.
     * Keep this compatibility workaround restricted to that driver. */
    if (!strcmp((char *)capability.driver, "sunxi-vin") &&
        !(caps & V4L2_CAP_VIDEO_CAPTURE_MPLANE)) caps = capability.capabilities;
    if (!(caps & V4L2_CAP_VIDEO_CAPTURE_MPLANE) || !(caps & V4L2_CAP_STREAMING)) {
        fprintf(stderr, "[ERROR] Requires V4L2 multiplanar streaming camera (caps=%08x device_caps=%08x)\n", capability.capabilities, capability.device_caps); goto cleanup;
    }
    ISP_CHECK(media_dev_init()); media = 1;
    unsigned input = 0;
    CHECK(xioctl(fd, VIDIOC_S_INPUT, &input));
    /* Explicitly turn off the VI->VENC online path on VIPP0. */
    if (!strcmp(device, "/dev/video0")) {
        struct csi_ve_online_cfg online = {0};
        CHECK(xioctl(fd, VIDIOC_SET_VE_ONLINE, &online));
    }
    struct v4l2_streamparm params = { .type = type };
    params.parm.capture.timeperframe.numerator = 1;
    params.parm.capture.timeperframe.denominator = fps;
    params.parm.capture.capturemode = V4L2_MODE_VIDEO;
    CHECK(xioctl(fd, VIDIOC_S_PARM, &params));
    struct v4l2_format format = { .type = type };
    format.fmt.pix_mp.width = width;
    format.fmt.pix_mp.height = height;
    format.fmt.pix_mp.pixelformat = V4L2_PIX_FMT_NV21M;
    format.fmt.pix_mp.field = V4L2_FIELD_NONE;
    format.fmt.pix_mp.colorspace = V4L2_COLORSPACE_SMPTE170M;
    CHECK(xioctl(fd, VIDIOC_S_FMT, &format));
    CHECK(xioctl(fd, VIDIOC_G_FMT, &format));
    struct v4l2_pix_format_mplane *pix = &format.fmt.pix_mp;
    if (pix->pixelformat != V4L2_PIX_FMT_NV21M || pix->num_planes != 2 ||
        pix->width != (unsigned)width || pix->height != (unsigned)height ||
        (pix->colorspace != V4L2_COLORSPACE_SMPTE170M && pix->colorspace != V4L2_COLORSPACE_JPEG)) {
        fprintf(stderr, "[ERROR] Driver changed NV21M/size/colorspace: %ux%u planes=%u fmt=%08x color=%u\n",
                pix->width, pix->height, pix->num_planes, pix->pixelformat, pix->colorspace);
        goto cleanup;
    }
    /* sunxi-vin computes plane sizes/strides in queue_setup (REQBUFS),
     * rather than S_FMT; query again to avoid a previous owner's layout. */
    CHECK(xioctl(fd, VIDIOC_REQBUFS, &request));
    CHECK(xioctl(fd, VIDIOC_G_FMT, &format));
    unsigned stride[2];
    for (unsigned p = 0; p < 2; ++p) {
        stride[p] = pix->plane_fmt[p].bytesperline;
        if (!stride[p]) stride[p] = width;
        /* The vendor's NV21M depth={8,4} reports width/2 for chroma,
         * accounting for half-height twice. Actual interleaved VU rows
         * have the same byte width as Y. */
        if (p == 1 && !strcmp((char *)capability.driver, "sunxi-vin") && stride[p] == (unsigned)width / 2)
            stride[p] = stride[0];
        if (stride[p] < (unsigned)width) { fprintf(stderr, "[ERROR] Invalid stride\n"); goto cleanup; }
    }
    printf("[INFO] Camera %s: %dx%d NV21M, strides=%u/%u, color=%u, requested=%d FPS\n", device, width, height, stride[0], stride[1], pix->colorspace, fps);
#ifdef CAMERA_RTSP
    if (stream_open(width, height, fps, pix->colorspace == V4L2_COLORSPACE_JPEG)) goto cleanup;
#endif
    ISP_CHECK(isp_init(0)); isp = 1;
    ISP_CHECK(isp_run(0)); running = 1;
    if (request.count < 2 || request.count > BUFFER_COUNT) { fprintf(stderr, "[ERROR] Unexpected buffer count %u\n", request.count); goto cleanup; }
    for (unsigned i = 0; i < request.count; ++i) {
        struct v4l2_plane planes[MAX_PLANES] = {{0}};
        struct v4l2_buffer buffer = { .type = type, .memory = V4L2_MEMORY_MMAP, .index = i, .length = 2, .m.planes = planes };
        CHECK(xioctl(fd, VIDIOC_QUERYBUF, &buffer));
        for (unsigned p = 0; p < 2; ++p) {
            void *data = mmap(NULL, planes[p].length, PROT_READ | PROT_WRITE, MAP_SHARED, fd, planes[p].m.mem_offset);
            if (data == MAP_FAILED) { perror("[ERROR] mmap"); goto cleanup; }
            buffers[i][p].data = data;
            buffers[i][p].length = planes[p].length;
        }
        CHECK(xioctl(fd, VIDIOC_QBUF, &buffer));
    }
    CHECK(xioctl(fd, VIDIOC_STREAMON, &type)); streaming = 1;
#ifndef CAMERA_RTSP
    double start = 0, end = 0;
#endif
    int received = 0, timeouts = 0;
    double deadline = seconds() + 10 + 3.0 * (count + warmup) / fps;
    while (!interrupted && (!count || received < count + warmup)) {
        if (count && seconds() > deadline) { fprintf(stderr, "[ERROR] Capture deadline exceeded\n"); goto cleanup; }
        struct pollfd ready = { .fd = fd, .events = POLLIN };
        int rc = poll(&ready, 1, 3000);
        if (rc < 0 && errno == EINTR) continue;
        CHECK(rc);
        if (!rc) { if (++timeouts < 3) continue; fprintf(stderr, "[ERROR] Camera frame timeout\n"); goto cleanup; }
        if (ready.revents & (POLLERR | POLLHUP | POLLNVAL)) { fprintf(stderr, "[ERROR] Camera poll failure: %x\n", ready.revents); goto cleanup; }
        struct v4l2_plane planes[MAX_PLANES] = {{0}};
        struct v4l2_buffer buffer = { .type = type, .memory = V4L2_MEMORY_MMAP, .length = 2, .m.planes = planes };
        if (xioctl(fd, VIDIOC_DQBUF, &buffer) < 0) { if (errno == EAGAIN) continue; perror("[ERROR] DQBUF"); goto cleanup; }
        timeouts = 0;
        if (buffer.index >= request.count) { fprintf(stderr, "[ERROR] Invalid buffer index\n"); goto cleanup; }
        if (buffer.flags & V4L2_BUF_FLAG_ERROR) { CHECK(xioctl(fd, VIDIOC_QBUF, &buffer)); continue; }
        ++received;
#ifndef CAMERA_RTSP
        if (received == warmup + 1) start = seconds();
        if (received == warmup + count) {
            end = seconds();
#else
        if (received > warmup) {
#endif
            const unsigned char *data[2];
            for (unsigned p = 0; p < 2; ++p) {
                size_t rows = p == 0 ? (unsigned)height : (unsigned)height / 2;
                size_t required = (rows - 1) * stride[p] + width;
                size_t offset = planes[p].data_offset;
                size_t available = buffers[buffer.index][p].length;
                if (planes[p].bytesused && planes[p].bytesused < available) available = planes[p].bytesused;
                if (offset > available || required > available - offset) { fprintf(stderr, "[ERROR] Truncated camera plane %u\n", p); goto cleanup; }
                data[p] = (unsigned char *)buffers[buffer.index][p].data + offset;
            }
#ifdef CAMERA_RTSP
            uint64_t pts = (uint64_t)buffer.timestamp.tv_sec * 1000000 + buffer.timestamp.tv_usec;
            unsigned timestamp_flags = buffer.flags;
            if (!pts) {
                pts = (uint64_t)(seconds() * 1000000);
                /* An arrival-time fallback is not a verified capture timestamp. */
                timestamp_flags &= ~V4L2_BUF_FLAG_TIMESTAMP_MASK;
            }
            int sent = stream_frame(data[0], data[1], stride[0], stride[1], pts, timestamp_flags);
            CHECK(xioctl(fd, VIDIOC_QBUF, &buffer));
            if (sent < 0) { fprintf(stderr, "[ERROR] Stream encode failed\n"); goto cleanup; }
            continue;
#else
            int saved = save_image(prefix, data[0], data[1], width, height, stride[0], stride[1], pix->colorspace == V4L2_COLORSPACE_JPEG);
            CHECK(xioctl(fd, VIDIOC_QBUF, &buffer));
            if (saved) { fprintf(stderr, "[ERROR] Save image failed: %s\n", strerror(errno)); goto cleanup; }
            printf("[INFO] Capture: %d frames, %.3f s, %.2f FPS (warmup %d excluded; excludes image write)\n", count, end - start, (count - 1) / (end - start), warmup);
            result = 0;
            break;
#endif
        }
        CHECK(xioctl(fd, VIDIOC_QBUF, &buffer));
    }
    if (interrupted) result = 130;
#ifdef CAMERA_RTSP
    else result = 0;
#endif
cleanup:
#ifdef CAMERA_RTSP
    stream_close();
#endif
    if (streaming && xioctl(fd, VIDIOC_STREAMOFF, &type) < 0) { perror("[ERROR] STREAMOFF"); result = 1; }
    for (unsigned i = 0; i < BUFFER_COUNT; ++i)
        for (unsigned p = 0; p < MAX_PLANES; ++p)
            if (buffers[i][p].data) munmap(buffers[i][p].data, buffers[i][p].length);
    if (fd >= 0) { request.count = 0; xioctl(fd, VIDIOC_REQBUFS, &request); }
    if (running) { isp_stop(0); isp_pthread_join(0); }
    if (isp) isp_exit(0);
    if (media) media_dev_exit();
    if (fd >= 0) close(fd);
    printf("[INFO] Camera closed, result=%d\n", result);
    return result;
}
