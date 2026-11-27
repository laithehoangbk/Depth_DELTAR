#include "pinet_viplite.h"
#include <arpa/inet.h>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>

namespace {
constexpr uint16_t kPort=8556;
constexpr size_t kFrameBytes=3u*512u*256u;
volatile sig_atomic_t stopping=0;
void stop_server(int) { stopping=1; }

bool receive_exact(int fd,unsigned char *data,size_t length) {
    size_t received=0;
    while (received<length) {
        ssize_t count=recv(fd,data+received,length-received,0);
        if (count==0) return received==0 ? false : false;
        if (count<0) return false;
        received+=size_t(count);
    }
    return true;
}
bool send_exact(int fd,const void *data,size_t length) {
    const unsigned char *bytes=static_cast<const unsigned char *>(data); size_t sent=0;
    while (sent<length) {
        ssize_t count=send(fd,bytes+sent,length-sent,0);
        if (count<=0) return false;
        sent+=size_t(count);
    }
    return true;
}
uint32_t wire_int(uint32_t value) { return htonl(value); }
uint32_t micros(double milliseconds) { return wire_int(uint32_t(milliseconds*1000.0+0.5)); }
}

int main() {
    std::signal(SIGTERM,stop_server); std::signal(SIGINT,stop_server);
    PinetViplite model;
    if (!model.open("/mnt/UDISK/npu/pinet_3h.nb")) {
        std::fprintf(stderr,"[ERROR] PiNet stream server: %s\n",model.error()); return 2;
    }
    int listener=socket(AF_INET,SOCK_STREAM,0);
    if (listener<0) { std::perror("socket"); return 3; }
    int reuse=1; setsockopt(listener,SOL_SOCKET,SO_REUSEADDR,&reuse,sizeof(reuse));
    sockaddr_in address={}; address.sin_family=AF_INET; address.sin_addr.s_addr=htonl(INADDR_ANY); address.sin_port=htons(kPort);
    if (bind(listener,reinterpret_cast<sockaddr *>(&address),sizeof(address)) || listen(listener,1)) {
        std::perror("bind/listen"); close(listener); return 4;
    }
    std::fprintf(stderr,"[INFO] PiNet video NPU server listening on %u\n",kPort);
    unsigned char input[kFrameBytes];
    int client=accept(listener,nullptr,nullptr);
    if (client>=0) {
        std::fprintf(stderr,"[INFO] PiNet video client connected\n");
        while (!stopping && receive_exact(client,input,sizeof(input))) {
            YoloTiming timing={}; int lanes=model.process_chw(input,timing);
            uint32_t header[5]={wire_int(lanes<0?1:0),wire_int(lanes<0?0:uint32_t(lanes)),
                                micros(timing.infer_ms),micros(timing.npu_run_ms),
                                micros(timing.postprocess_ms)};
            if (!send_exact(client,header,sizeof(header)) || lanes<0) break;
            const PinetLane *results=model.lanes();
            for (int i=0;i<lanes;++i) {
                uint32_t count=wire_int(uint32_t(results[i].count));
                if (!send_exact(client,&count,sizeof(count))) { stopping=1; break; }
                for (int p=0;p<results[i].count;++p) {
                    uint32_t point[2]={wire_int(uint32_t(results[i].points[p].x)),wire_int(uint32_t(results[i].points[p].y))};
                    if (!send_exact(client,point,sizeof(point))) { stopping=1; break; }
                }
            }
        }
        close(client); std::fprintf(stderr,"[INFO] PiNet video client disconnected\n");
    }
    close(listener); return 0;
}
