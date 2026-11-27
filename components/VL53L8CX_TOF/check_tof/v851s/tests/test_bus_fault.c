#include <assert.h>
#include <stdarg.h>

#define main tof_application_main
#define ioctl fake_ioctl
#include "../main.c"
#undef main
#undef ioctl

static unsigned calls;
static int fail = 1;
static int failure_errno = EREMOTEIO;

int fake_ioctl(int fd, unsigned long request, ...)
{
    (void)fd;
    assert(request == I2C_RDWR);
    ++calls;
    if (fail) { errno = failure_errno; return -1; }
    va_list args;
    va_start(args, request);
    struct i2c_rdwr_ioctl_data *transaction = va_arg(args, struct i2c_rdwr_ioctl_data *);
    va_end(args);
    return transaction->nmsgs;
}

int main(void)
{
    int fd = -1;
    uint8_t data[512];
    memset(data, 0xaa, sizeof(data));
    assert(read_registers(&fd, 0, data, sizeof(data)) == 255);
    assert(bus_failed && calls == 1);
    for (unsigned i = 0; i < sizeof(data); ++i) assert(data[i] == 0);
    for (unsigned i = 0; i < 1000; ++i)
        assert(write_registers(&fd, 0, data, sizeof(data)) == 255);
    assert(calls == 1); // ULD retries cannot cause a kernel/log storm.
    fail = 0;
    bus_failed = 0; // A later restart may probe the recovered sensor.
    assert(write_registers(&fd, 0, data, sizeof(data)) == 0);
    assert(calls == 5); // Four 128-byte chunks, preserving normal transfers.
    interrupted = 1;
    fail = 1;
    failure_errno = EINTR;
    assert(read_registers(&fd, 0, data, sizeof(data)) == 255);
    assert(calls == 6); // Do not retry an interrupted ioctl during shutdown.
    puts("PASS: fail-fast I2C, zeroed failed reads, 1000 suppressed retries, recovery, shutdown");
    return 0;
}
