#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <linux/i2c.h>
#include <linux/i2c-dev.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
#include "vl53l8cx_api.h"

#define DEFAULT_DEVICE "/dev/i2c-2"
#define ADDRESS_7BIT 0x29
#define TRANSFER_SIZE 128
#define RANGING_HZ 15
#define FRAME_TIMEOUT_MS 1000

static volatile sig_atomic_t interrupted;
static int bus_failed;
static VL53L8CX_Configuration sensor;
static VL53L8CX_ResultsData results;

static void stop_requested(int signal_number)
{
    (void)signal_number;
    interrupted = 1;
}

static uint8_t wait_ms(void *handle, uint32_t milliseconds)
{
    (void)handle;
    struct timespec delay = {
        .tv_sec = milliseconds / 1000,
        .tv_nsec = (long)(milliseconds % 1000) * 1000000L
    };
    while (nanosleep(&delay, &delay) < 0) {
        if (errno != EINTR || interrupted)
            return 255;
    }
    return 0;
}

static int transfer(int fd, struct i2c_msg *messages, unsigned int count)
{
    /* ULD may keep polling after an error. Do not flood a failed adapter. */
    if (bus_failed)
        return -1;
    struct i2c_rdwr_ioctl_data transaction = {messages, count};
    int status;
    do {
        status = ioctl(fd, I2C_RDWR, &transaction);
    } while (status < 0 && errno == EINTR && !interrupted);
    if (status != (int)count) {
        if (status >= 0)
            errno = EIO;
        perror("[ERROR] I2C transaction at address 0x29");
        bus_failed = 1;
        return -1;
    }
    return 0;
}

/* ULD firmware writes exceed one Linux I2C message: split into register chunks. */
static uint8_t write_registers(void *handle, uint16_t reg,
                               uint8_t *data, uint32_t size)
{
    int fd = *(int *)handle;
    while (size) {
        uint16_t count = size > TRANSFER_SIZE ? TRANSFER_SIZE : (uint16_t)size;
        uint8_t buffer[TRANSFER_SIZE + 2];
        buffer[0] = reg >> 8;
        buffer[1] = reg & 0xff;
        memcpy(buffer + 2, data, count);
        struct i2c_msg message = {
            .addr = ADDRESS_7BIT, .flags = 0, .len = count + 2, .buf = buffer
        };
        if (transfer(fd, &message, 1))
            return 255;
        reg += count;
        data += count;
        size -= count;
    }
    return 0;
}

static uint8_t read_registers(void *handle, uint16_t reg,
                              uint8_t *data, uint32_t size)
{
    int fd = *(int *)handle;
    memset(data, 0, size);
    while (size) {
        uint16_t count = size > TRANSFER_SIZE ? TRANSFER_SIZE : (uint16_t)size;
        uint8_t address[] = {reg >> 8, reg & 0xff};
        /* One ioctl preserves the repeated START between address and data. */
        struct i2c_msg messages[] = {
            {.addr = ADDRESS_7BIT, .flags = 0, .len = 2, .buf = address},
            {.addr = ADDRESS_7BIT, .flags = I2C_M_RD, .len = count, .buf = data}
        };
        if (transfer(fd, messages, 2))
            return 255;
        reg += count;
        data += count;
        size -= count;
    }
    return 0;
}

static int check(uint8_t status, const char *operation)
{
    if (status)
        fprintf(stderr, "[ERROR] %s: ULD status %u\n", operation, status);
    return status != 0;
}

static int64_t monotonic_us(void)
{
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (int64_t)now.tv_sec * 1000000 + now.tv_nsec / 1000;
}

/* RAM-only atomic snapshots: camera reads these without owning I2C or UART. */
static char sync_boot[40];
static char sync_samples[3][1024];
static unsigned sync_count;
static int64_t sync_epoch;

static void publish_sync(unsigned frame, int64_t poll_start, int64_t ready, int64_t done)
{
    char *sample = sync_samples[sync_count % 3];
    int used = snprintf(sample, 1024,
        "{\"n\":%u,\"stream\":%u,\"poll_start_us\":%lld,\"ready_us\":%lld,\"read_done_us\":%lld,\"d\":[",
        frame, sensor.streamcount, (long long)poll_start, (long long)ready, (long long)done);
    for (unsigned zone=0; zone<64; ++zone) {
        unsigned target=zone*VL53L8CX_NB_TARGET_PER_ZONE;
        uint8_t quality=results.target_status[target];
        int valid=results.nb_target_detected[zone] && (quality==5 || quality==9) && results.distance_mm[target]>0;
        used += snprintf(sample+used, 1024-used, "%s%d", zone?",":"", valid?results.distance_mm[target]:0);
    }
    snprintf(sample+used, 1024-used, "]}");
    ++sync_count;
    FILE *f=fopen("/run/tof-sync.json.new","w");
    if (!f) return;
    fprintf(f,"{\"boot_id\":\"%s\",\"epoch_us\":%lld,\"samples\":[", sync_boot, (long long)sync_epoch);
    unsigned start=sync_count>3?sync_count-3:0;
    for(unsigned i=start;i<sync_count;++i) fprintf(f,"%s%s",i==start?"":",",sync_samples[i%3]);
    fputs("]}",f);
    int failed=ferror(f);
    if(fclose(f) || failed) unlink("/run/tof-sync.json.new");
    else if(rename("/run/tof-sync.json.new","/run/tof-sync.json")) unlink("/run/tof-sync.json.new");
}

int main(int argc, char **argv)
{
    if (argc > 3 || (argc == 3 && strcmp(argv[2], "probe"))) {
        fprintf(stderr, "Usage: %s [/dev/i2c-2 [probe]]\n", argv[0]);
        return 2;
    }
    const char *device = argc > 1 ? argv[1] : DEFAULT_DEVICE;
    int fd = open(device, O_RDWR);
    if (fd < 0) {
        perror(device);
        return 1;
    }
    FILE *boot_file=fopen("/proc/sys/kernel/random/boot_id","r");
    if(boot_file){if(fscanf(boot_file,"%39s",sync_boot)!=1)sync_boot[0]=0;fclose(boot_file);}
    int result = 1;
    unsigned int retry_seconds = 2;
    unsigned long capabilities = 0;
    if (ioctl(fd, I2C_FUNCS, &capabilities) < 0) {
        perror("I2C_FUNCS");
        goto cleanup;
    }
    if (!(capabilities & I2C_FUNC_I2C)) {
        fprintf(stderr, "[ERROR] Adapter lacks native I2C transfers\n");
        goto cleanup;
    }
    /* Claim address without I2C_SLAVE_FORCE: respect any bound kernel driver. */
    if (ioctl(fd, I2C_SLAVE, ADDRESS_7BIT) < 0) {
        perror("I2C_SLAVE 0x29");
        goto cleanup;
    }
    sensor.platform.address = VL53L8CX_DEFAULT_I2C_ADDRESS;
    sensor.platform.handle = &fd;
    sensor.platform.Write = write_registers;
    sensor.platform.Read = read_registers;
    sensor.platform.Wait = wait_ms;
    signal(SIGINT, stop_requested);
    signal(SIGTERM, stop_requested);
    setvbuf(stdout, NULL, _IOLBF, 0);

restart:
    unlink("/run/tof-sync.json");
    sync_count=0; sync_epoch=monotonic_us();
    if (interrupted) { result = 0; goto cleanup; }
    bus_failed = 0;
    /* Read IDs directly, so a missing sensor fails after one transaction. */
    uint8_t page = 0, ids[2];
    if (write_registers(&fd, 0x7fff, &page, 1) ||
        read_registers(&fd, 0, ids, sizeof(ids)))
        goto retry;
    printf("[INFO] %s address 0x29: device=0x%02x revision=0x%02x\n",
           device, ids[0], ids[1]);
    if (ids[0] != 0xf0 || ids[1] != 0x0c) {
        fprintf(stderr, "[ERROR] IDs do not match VL53L8CX\n");
        goto retry;
    }
    if (argc == 3) {
        result = 0;
        goto cleanup;
    }
    puts("[INFO] Loading sensor firmware using ST ULD; please wait...");
    if (check(vl53l8cx_init(&sensor), "init") ||
        check(vl53l8cx_set_resolution(&sensor, VL53L8CX_RESOLUTION_8X8), "8x8") ||
        check(vl53l8cx_set_ranging_frequency_hz(&sensor, RANGING_HZ), "15 Hz") ||
        check(vl53l8cx_set_ranging_mode(&sensor, VL53L8CX_RANGING_MODE_CONTINUOUS), "continuous") ||
        check(vl53l8cx_set_sharpener_percent(&sensor, 20), "sharpener") ||
        check(vl53l8cx_set_target_order(&sensor, VL53L8CX_TARGET_ORDER_CLOSEST), "closest"))
        goto retry;
    uint8_t resolution = 0, frequency = 0;
    if (check(vl53l8cx_get_resolution(&sensor, &resolution), "get resolution") ||
        check(vl53l8cx_get_ranging_frequency_hz(&sensor, &frequency), "get frequency") ||
        resolution != 64 || frequency != RANGING_HZ) {
        fprintf(stderr, "[ERROR] Configuration readback: zones=%u hz=%u\n", resolution, frequency);
        goto retry;
    }
    if (check(vl53l8cx_start_ranging(&sensor), "start"))
        goto retry;
    printf("[INFO] V851S ready: %u zones @ %u Hz, continuous, ULD %s\n",
           resolution, frequency, VL53L8CX_API_REVISION);
    retry_seconds = 2;

    int64_t last_frame = monotonic_us();
    unsigned int frame = 0;
    unsigned int errors = 0;
    while (!interrupted) {
        int64_t poll_start=monotonic_us();
        uint8_t ready = 0;
        uint8_t status = vl53l8cx_check_data_ready(&sensor, &ready);
        int64_t ready_us=monotonic_us();
        if (!status && ready) {
            status = vl53l8cx_get_ranging_data(&sensor, &results);
            if (!status) {
                last_frame = monotonic_us();
                /* CSV stays compatible with the original viewer; metadata follows 64 zones. */
                printf("F,%u", ++frame);
                for (unsigned int zone = 0; zone < 64; ++zone) {
                    unsigned int target = zone * VL53L8CX_NB_TARGET_PER_ZONE;
                    uint8_t quality = results.target_status[target];
                    int valid = results.nb_target_detected[zone] &&
                        (quality == 5 || quality == 9) && results.distance_mm[target] > 0;
                    printf(",%d", valid ? results.distance_mm[target] : 0);
                }
                printf(",%lld,%u\n", (long long)last_frame, sensor.streamcount);
                publish_sync(frame, poll_start, ready_us, last_frame);
                if (ferror(stdout)) { interrupted = 1; break; }
            }
        }
        errors = status ? errors + 1 : 0;
        if (bus_failed || errors >= 10 || monotonic_us() - last_frame > FRAME_TIMEOUT_MS * 1000LL) {
            fprintf(stderr, "[ERROR] Frame watchdog; restarting sensor\n");
            break;
        }
        wait_ms(NULL, 2);
    }
    if (!bus_failed)
        (void)check(vl53l8cx_stop_ranging(&sensor), "stop");
    if (!interrupted)
        goto retry;
    result = 0;
    goto cleanup;
retry:
    if (argc == 3)
        goto cleanup;
    fprintf(stderr, "[WARNING] Sensor unavailable; retry in %u seconds\n", retry_seconds);
    wait_ms(NULL, retry_seconds * 1000);
    if (retry_seconds < 30)
        retry_seconds = retry_seconds > 15 ? 30 : retry_seconds * 2;
    goto restart;
cleanup:
    close(fd);
    return result;
}
