"""Exercise the generated vendor queue under wraparound and a slow reader."""
from pathlib import Path
import subprocess
HERE = Path(__file__).resolve().parent
source = (HERE / 'build/TinySource_bounded.cpp').read_text()
start = source.index('class MediaBufferList {')
end = source.index('TinySource *TinySource::createNew', start)
methods = source[source.index('MediaBufferList::MediaBufferList'):]
prefix = '''#include <atomic>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <list>
#include <pthread.h>
#include <string>
#include <sys/time.h>
#include <thread>
#include <unistd.h>
#include <vector>
using namespace std;
'''
main = r'''
int main() {
    MediaBufferList queue(8192, 1);
    uint8_t output[4096]; uint64_t pts;
    auto nal = [&](uint8_t type, uint64_t time) {
        MediaBufferList::MediaBuffer b = {};
        b.data = &type; b.size = 1; b.pts = time;
        gettimeofday(&b.in, nullptr);
        queue.pushBuffer(b);
    };
    nal(0x65, 0); nal(0x41, 66667); nal(0x41, 333334);
    assert(queue.popBuffer(output, sizeof(output), pts) == -1);
    nal(0x41, 400000); // No P frames until the next keyframe.
    assert(queue.popBuffer(output, sizeof(output), pts) == -1);
    nal(0x67, 533333); nal(0x68, 533333); nal(0x65, 533333);
    for (int type : {0x67, 0x68, 0x65}) {
        assert(queue.popBuffer(output, sizeof(output), pts) == 1);
        assert(output[0] == type && pts == 533333);
    }
    queue.clear();
    auto push = [&](uint64_t id) {
        vector<uint8_t> data(32 + id % 3900, (uint8_t)(id % 251));
        data[0] = 0x65;
        memcpy(data.data() + 1, &id, sizeof(id));
        MediaBufferList::MediaBuffer buffer = {};
        buffer.data = data.data(); buffer.size = data.size(); buffer.pts = id;
        gettimeofday(&buffer.in, nullptr);
        queue.pushBuffer(buffer);
    };
    for (uint64_t id = 1; id <= 20000; ++id) push(id);
    uint64_t last = 0;
    int count;
    auto verify = [&]() {
        uint64_t id; memcpy(&id, output + 1, sizeof(id));
        assert(id > last && pts == id); last = id;
        for (int i = 9; i < count; ++i) assert(output[i] == id % 251);
    };
    while ((count = queue.popBuffer(output, sizeof(output), pts)) >= 0) verify();
    assert(last == 20000);
    std::atomic<bool> done{false};
    thread producer([&]() { for (uint64_t id = 20001; id <= 100000; ++id) push(id); done = true; });
    while (!done) {
        count = queue.popBuffer(output, sizeof(output), pts);
        if (count >= 0) verify(); else std::this_thread::yield();
    }
    producer.join();
    while ((count = queue.popBuffer(output, sizeof(output), pts)) >= 0) verify();
    assert(last == 100000);
    queue.clear();
    puts("PASS: 250ms limit, IDR recovery, 100000 NAL buffers, wraparound, concurrent producer/consumer");
}
'''
unit = HERE / 'build/test_rtsp_queue.cpp'
unit.write_text(prefix + source[start:end] + methods + main)
binary = HERE / 'build/test_rtsp_queue'
subprocess.run(['g++', '-std=c++11', '-O1', '-g', '-fsanitize=address,undefined', '-pthread', str(unit), '-o', str(binary)], check=True)
subprocess.run([str(binary)], check=True, timeout=15)
