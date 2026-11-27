#include "trilitenet_viplite.h"
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

namespace {
double ms() {
    timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000.0 + t.tv_nsec / 1e6;
}

bool ok(vip_status_e result, const char *operation) {
    if (result == VIP_SUCCESS) return true;
    std::fprintf(stderr, "[ERROR] TriLiteNet VIPLite %s: %d\n", operation, int(result));
    return false;
}

float half_to_float(uint16_t value) {
    const uint32_t sign = uint32_t(value & 0x8000) << 16;
    int exponent = (value >> 10) & 0x1f;
    uint32_t mantissa = value & 0x3ff;
    uint32_t bits;
    if (!exponent) {
        if (!mantissa) bits = sign;
        else {
            exponent = -14;
            while (!(mantissa & 0x400)) { mantissa <<= 1; --exponent; }
            mantissa &= 0x3ff;
            bits = sign | (uint32_t(exponent + 127) << 23) | (mantissa << 13);
        }
    } else if (exponent == 31) bits = sign | 0x7f800000 | (mantissa << 13);
    else bits = sign | (uint32_t(exponent + 112) << 23) | (mantissa << 13);
    float result;
    std::memcpy(&result, &bits, sizeof(result));
    return result;
}

int bound(int value, int low, int high) {
    return std::max(low, std::min(high, value));
}

void yuv_to_bgr(const uint8_t *y, const uint8_t *vu, int x, int row, int ys, int vs,
                bool full, uint8_t *bgr) {
    int c = std::max(0, int(y[row * ys + x]) - (full ? 0 : 16)) * (full ? 256 : 298);
    int v = int(vu[(row / 2) * vs + (x & ~1)]) - 128;
    int u = int(vu[(row / 2) * vs + (x & ~1) + 1]) - 128;
    bgr[0] = uint8_t(bound((c + (full ? 454 : 516) * u + 128) >> 8, 0, 255));
    bgr[1] = uint8_t(bound((c - (full ? 88 : 100) * u - (full ? 183 : 208) * v + 128) >> 8, 0, 255));
    bgr[2] = uint8_t(bound((c + (full ? 359 : 409) * v + 128) >> 8, 0, 255));
}
}

bool TriLiteViplite::create_buffer(unsigned index) {
    vip_buffer_create_params_t params = {};
    auto query = [&](vip_buffer_property_e property, void *value) {
        vip_status_e result = index ? vip_query_output(network_, index - 1, property, value)
                                    : vip_query_input(network_, 0, property, value);
        return ok(result, "query tensor");
    };
    if (!query(VIP_BUFFER_PROP_NUM_OF_DIMENSION, &params.num_of_dims) ||
        !query(VIP_BUFFER_PROP_DATA_FORMAT, &params.data_format) ||
        !query(VIP_BUFFER_PROP_QUANT_FORMAT, &params.quant_format) ||
        !query(VIP_BUFFER_PROP_SIZES_OF_DIMENSION, params.sizes) ||
        !query(VIP_BUFFER_PROP_TF_SCALE, &params.quant_data.affine.scale) ||
        !query(VIP_BUFFER_PROP_TF_ZERO_POINT, &params.quant_data.affine.zeroPoint)) return false;

    const bool shape_ok = index == 0
        ? params.num_of_dims == 4 && params.sizes[0] == 640 && params.sizes[1] == 480 && params.sizes[2] == 3 && params.sizes[3] == 1
        : params.num_of_dims == 4 && params.sizes[0] == 640 && params.sizes[1] == 480 && params.sizes[2] == 2 && params.sizes[3] == 1;
    const vip_enum expected = index == 0 ? VIP_BUFFER_FORMAT_UINT8 : VIP_BUFFER_FORMAT_FP16;
    if (!shape_ok || params.data_format != expected) {
        std::fprintf(stderr, "[ERROR] TriLiteNet tensor %u format/shape mismatch\n", index);
        return false;
    }
    if (index == 0 && params.quant_format == VIP_BUFFER_QUANTIZE_TF_ASYMM &&
        (std::fabs(params.quant_data.affine.scale - 1.f) > 1e-6 || params.quant_data.affine.zeroPoint != 0)) {
        std::fprintf(stderr, "[ERROR] TriLiteNet input is not raw UINT8 pixels\n");
        return false;
    }
    std::fprintf(stderr, "[INFO] TriLiteNet buffer %u: rank=%u format=%u qformat=%u\n",
                 index, params.num_of_dims, params.data_format, params.quant_format);
    if (!ok(vip_create_buffer(&params, sizeof(params), &buffers_[index]), "create buffer")) return false;
    data_[index] = static_cast<unsigned char *>(vip_map_buffer(buffers_[index]));
    if (data_[index]) std::fprintf(stderr, "[INFO] TriLiteNet buffer %u mapped\n", index);
    return data_[index] != nullptr;
}

bool TriLiteViplite::open(const char *path) {
    close();
    std::fprintf(stderr, "[INFO] TriLiteNet lane-only opening %s (NBG memory pool 10122240 bytes)\n", path);
    if (!ok(vip_init(11 * 1024 * 1024), "init")) return false;
    initialized_ = true;
    std::fprintf(stderr, "[INFO] TriLiteNet VIP heap initialized\n");
    int fd = ::open(path, O_RDONLY);
    struct stat st = {};
    if (fd < 0) { close(); return false; }
    if (fstat(fd, &st) || st.st_size <= 0 || st.st_size > 0x7fffffff) {
        ::close(fd); close(); return false;
    }
    mapped_size_ = size_t(st.st_size);
    mapped_model_ = mmap(nullptr, mapped_size_, PROT_READ, MAP_PRIVATE, fd, 0);
    ::close(fd);
    if (mapped_model_ == MAP_FAILED) { mapped_model_ = nullptr; close(); return false; }
    vip_uint32_t input_count = 0, output_count = 0;
    if (!ok(vip_create_network(mapped_model_, mapped_size_, VIP_CREATE_NETWORK_FROM_MEMORY, &network_), "create network") ||
        !ok(vip_query_network(network_, VIP_NETWORK_PROP_INPUT_COUNT, &input_count), "input count") ||
        !ok(vip_query_network(network_, VIP_NETWORK_PROP_OUTPUT_COUNT, &output_count), "output count") ||
        input_count != 1 || output_count != 1) { close(); return false; }
    std::fprintf(stderr, "[INFO] TriLiteNet network created\n");
    if (!create_buffer(0) || !create_buffer(1)) { close(); return false; }
    std::fprintf(stderr, "[INFO] TriLiteNet buffers created\n");
    if (!ok(vip_prepare_network(network_), "prepare")) { close(); return false; }
    prepared_ = true;
    if (!ok(vip_set_input(network_, 0, buffers_[0]), "bind input")) { close(); return false; }
    if (!ok(vip_set_output(network_, 0, buffers_[1]), "bind lane output")) { close(); return false; }
    std::fprintf(stderr, "[INFO] TriLiteNet lane-only ready: %s, lane mask FP16\n", path);
    return true;
}

void TriLiteViplite::close() {
    if (network_) {
        if (prepared_) vip_finish_network(network_);
        vip_destroy_network(network_);
        network_ = nullptr;
        prepared_ = false;
    }
    for (unsigned i = 0; i < 4; ++i) if (buffers_[i]) {
        if (data_[i]) vip_unmap_buffer(buffers_[i]);
        vip_destroy_buffer(buffers_[i]);
        buffers_[i] = nullptr;
        data_[i] = nullptr;
    }
    if (initialized_) { vip_destroy(); initialized_ = false; }
    if (mapped_model_) { munmap(mapped_model_, mapped_size_); mapped_model_ = nullptr; mapped_size_ = 0; }
    lane_pixels_ = 0;
}

int TriLiteViplite::process(const unsigned char *y, const unsigned char *vu, int w, int h,
                            int ys, int vs, int full, YoloTiming &timing) {
    if (!network_ || !y || !vu || (w != 640 && w != 320) || (h != 480 && h != 240) || ys < w || vs < w) return -1;
    double start = ms();
    if (w == 640 && h == 480) {
        for (int row = 0; row < h; ++row) for (int x = 0; x < w; ++x) {
            uint8_t bgr[3];
            yuv_to_bgr(y, vu, x, row, ys, vs, full, bgr);
            for (int channel = 0; channel < 3; ++channel) data_[0][channel * 480 * 640 + row * 640 + x] = bgr[channel];
        }
    } else {
        for (int row = 0; row < 480; ++row) {
            float sy = std::max(0.f, (row + .5f) * h / 480.f - .5f);
            int y0 = int(sy), y1 = std::min(y0 + 1, h - 1);
            float fy = sy - y0;
            for (int x = 0; x < 640; ++x) {
                float sx = std::max(0.f, (x + .5f) * w / 640.f - .5f);
                int x0 = int(sx), x1 = std::min(x0 + 1, w - 1);
                float fx = sx - x0;
                uint8_t p00[3], p01[3], p10[3], p11[3];
                yuv_to_bgr(y, vu, x0, y0, ys, vs, full, p00);
                yuv_to_bgr(y, vu, x1, y0, ys, vs, full, p01);
                yuv_to_bgr(y, vu, x0, y1, ys, vs, full, p10);
                yuv_to_bgr(y, vu, x1, y1, ys, vs, full, p11);
                for (int channel = 0; channel < 3; ++channel) {
                    float top = p00[channel] + (p01[channel] - p00[channel]) * fx;
                    float bottom = p10[channel] + (p11[channel] - p10[channel]) * fx;
                    data_[0][channel * 480 * 640 + row * 640 + x] = uint8_t(bound(int(std::nearbyint(top + (bottom - top) * fy)), 0, 255));
                }
            }
        }
    }
    timing.preprocess_ms = ms() - start;
    start = ms();
    if (!ok(vip_flush_buffer(buffers_[0], VIP_BUFFER_OPER_TYPE_FLUSH), "flush input")) return -1;
    const double run_start = ms();
    if (!ok(vip_run_network(network_), "run")) return -1;
    const double run_end = ms();
    for (unsigned i = 1; i < 2; ++i)
        if (!ok(vip_flush_buffer(buffers_[i], VIP_BUFFER_OPER_TYPE_INVALIDATE), "invalidate output")) return -1;
    timing.infer_ms = ms() - start;
    timing.npu_run_ms = run_end - run_start;
    timing.cache_ms = timing.infer_ms - timing.npu_run_ms;
    start = ms();
    const uint16_t *lane = reinterpret_cast<const uint16_t *>(data_[1]);
    lane_pixels_ = 0;
    for (int i = 0; i < 640 * 480; ++i) {
        const bool lane_positive = half_to_float(lane[640 * 480 + i]) > half_to_float(lane[i]);
        lane_mask_[i] = lane_positive;
        lane_pixels_ += lane_positive;
    }
    timing.postprocess_ms = ms() - start;
    return lane_pixels_;
}

void TriLiteViplite::draw_nv21(unsigned char *y, unsigned char *vu, int w, int h, int stride) const {
    if (!y || !vu || (w != 640 && w != 320) || (h != 480 && h != 240) || stride < w) return;
    for (int row = 0; row < h; row += 2) for (int x = 0; x < w; x += 2) {
        bool lane = false;
        for (int dy = 0; dy < 2; ++dy) for (int dx = 0; dx < 2; ++dx) {
            int mx = (x + dx) * 640 / w, my = (row + dy) * 480 / h;
            int i = my * 640 + mx;
            lane = lane || lane_mask_[i];
            if (lane_mask_[i]) y[(row + dy) * stride + x + dx] = uint8_t((int(y[(row + dy) * stride + x + dx]) * 65 + 77 * 35) / 100);
        }
        if (lane) {
            vu[(row / 2) * stride + x] = uint8_t((int(vu[(row / 2) * stride + x]) * 65 + 255 * 35) / 100);
            vu[(row / 2) * stride + x + 1] = uint8_t((int(vu[(row / 2) * stride + x + 1]) * 65 + 85 * 35) / 100);
        }
    }
}
