"""Generate local vendor compatibility units, leaving SDK sources untouched."""
from pathlib import Path
import os
root = Path(os.environ['RTSP_SOURCE'])
out = Path(__file__).resolve().parent / 'build'
source = (root / 'IPCProgram/interface/MediaStream.cpp').read_text()
audio = '    sms->addSubsession(UnicastAudioMediaSubsession::createNew(self->_server.getRTSPServer()->envir()\n            , *self->_audioSource));'
assert audio in source, 'Vendor RTSP source changed; review video-only patch'
source = source.replace(audio, '    // Video-only camera: no phantom AAC track.')
source = source.replace('    self->_audioSource = self->createAudioSource();', '    self->_audioSource = NULL;')
(out / 'MediaStream_video.cpp').write_text(source)
source = (root / 'IPCProgram/interface/UnicastVideoMediaSubsession.cpp').read_text()
assert 'estBitrate = 1024*1024;' in source
source = source.replace('estBitrate = 1024*1024;', 'estBitrate = 800; // kbps')
assert '  sink->setComm(_tinySource.getComm());' in source
source = source.replace('  sink->setComm(_tinySource.getComm());',
                        '  sink->setPacketSizes(1000, 1200); // avoid IP fragmentation on UDP\n  sink->setComm(_tinySource.getComm());')
(out / 'UnicastVideo_bounded.cpp').write_text(source)
source = (root / 'IPCProgram/interface/TinySource.cpp').read_text()
source = source.replace('    bool _writing;', '    bool _writing;\n    bool _waitingForIdr = true;')
source = source.replace('_memSize = (bitrate + 7) / 8 * delayTime * 10;',
                        '_memSize = 256 * 1024; // bounded memory; time limit enforced in pushBuffer')
source = source.replace('        return _bufferList.size();', '''        pthread_mutex_lock(&_lock);
        int count = _bufferList.size();
        pthread_mutex_unlock(&_lock);
        return count;''')
source = source.replace('eventfd(0, 0)', 'eventfd(0, EFD_NONBLOCK)')
source = source.replace('    _bufferList.clear();\n    _readIndex',
                        '    _bufferList.clear();\n    _waitingForIdr = true;\n    _readIndex')
a = source.index('void MediaBufferList::pushBuffer(MediaBuffer buffer) {')
b = source.index('int MediaBufferList::popBuffer', a)
source = source[:a] + '''void MediaBufferList::pushBuffer(MediaBuffer buffer) {
    if (!_memStart || !buffer.size || buffer.size >= _memSize) return;
    pthread_mutex_lock(&_lock);
    // Bound queued video by media time. Resume at an IDR, keeping its SPS/PPS.
    if (!_bufferList.empty() && buffer.pts >= _bufferList.front().pts &&
            buffer.pts - _bufferList.front().pts > 250000) {
        _bufferList.clear();
        _readIndex = _writeIndex = _memStart;
        _waitingForIdr = true;
    }
    unsigned nal = buffer.data[0] & 31;
    if (_waitingForIdr && nal != 7 && nal != 8 && nal != 5) {
        pthread_mutex_unlock(&_lock); return;
    }
    if (nal == 5) _waitingForIdr = false;
    // A slow TCP reader must not stall camera capture.
    for (;;) {
        if (_bufferList.empty()) _readIndex = _writeIndex = _memStart;
        if (_writeIndex >= _readIndex) {
            if (buffer.size < (uint32_t)(_memStart + _memSize - _writeIndex)) break;
            if (buffer.size < (uint32_t)(_readIndex - _memStart)) {
                _writeIndex = _memStart; break;
            }
        } else if (buffer.size < (uint32_t)(_readIndex - _writeIndex)) break;
        _bufferList.clear();
        _readIndex = _writeIndex = _memStart;
        _waitingForIdr = nal != 5;
        if (nal != 7 && nal != 8 && nal != 5) {
            pthread_mutex_unlock(&_lock); return;
        }
    }
    saveBuffer(buffer);
    pthread_mutex_unlock(&_lock);
}

''' + source[b:]
old = '''    if (_bufferList.size() == 0) {
        return -1;
    }

    int ret = 0;
    pthread_mutex_lock(&_lock);'''
assert old in source
source = source.replace(old, '''    int ret = 0;
    pthread_mutex_lock(&_lock);
    if (_bufferList.empty()) {
        pthread_mutex_unlock(&_lock); return -1;
    }''')
(out / 'TinySource_bounded.cpp').write_text(source)

# live555's multicast/DNS address discovery blocks five seconds when the
# board has no multicast loopback or hostname DNS entry. Read wlan0 directly.
source = (root / 'groupsock/GroupsockHelper.cpp').read_text()
a = source.index('netAddressBits ourIPAddress(UsageEnvironment& env) {')
b = source.index('netAddressBits chooseRandomIPv4SSMAddress', a)
source = '#include <sys/ioctl.h>\n#include <net/if.h>\n' + source[:a] + '''netAddressBits ourIPAddress(UsageEnvironment& env) {
    (void)env;
    if (ReceivingInterfaceAddr != INADDR_ANY) return ReceivingInterfaceAddr;
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    struct ifreq request;
    memset(&request, 0, sizeof(request));
    strncpy(request.ifr_name, "wlan0", sizeof(request.ifr_name) - 1);
    netAddressBits address = htonl(INADDR_LOOPBACK);
    if (fd >= 0) {
        if (ioctl(fd, SIOCGIFADDR, &request) == 0)
            address = ((struct sockaddr_in*)&request.ifr_addr)->sin_addr.s_addr;
        close(fd);
    }
    static bool seeded = false;
    if (!seeded) {
        struct timeval timeNow; gettimeofday(&timeNow, NULL);
        our_srandom(address ^ timeNow.tv_sec ^ timeNow.tv_usec); seeded = true;
    }
    return address;
}

''' + source[b:]
(out / 'GroupsockHelper_local.cpp').write_text(source)
