#ifndef CAMERA_SYNC_METADATA_H
#define CAMERA_SYNC_METADATA_H
#include <cstdio>
#include <cstring>
#include <cstdint>
#include <vector>
#include <time.h>

inline uint64_t sync_monotonic_us() {
    timespec t; clock_gettime(CLOCK_MONOTONIC,&t);
    return uint64_t(t.tv_sec)*1000000+t.tv_nsec/1000;
}
inline void sync_boot_id(char (&id)[40]) {
    FILE *f=std::fopen("/proc/sys/kernel/random/boot_id","r");
    if(f){if(std::fscanf(f,"%39s",id)!=1)id[0]=0;std::fclose(f);}
}
inline void append_sync_sei(std::vector<unsigned char>& out,uint64_t camera_us,
                            uint64_t pts_us,uint64_t frame,unsigned flags,uint64_t epoch_us) {
    static char boot[40]={};if(!boot[0])sync_boot_id(boot);
    char tof[4096]="null";
    FILE *f=std::fopen("/run/tof-sync.json","r");
    if(f){size_t n=std::fread(tof,1,sizeof(tof)-1,f);std::fclose(f);tof[n]=0;
        if(!n||n==sizeof(tof)-1)std::strcpy(tof,"null");}
    uint64_t dequeue_us=sync_monotonic_us();
    // V4L2 timestamp flag MONOTONIC (0x2000) plus a runtime sanity check.
    bool clock_ok=(flags&0xe000)==0x2000 && camera_us<=dequeue_us && dequeue_us-camera_us<1000000;
    char json[4800];
    int n=std::snprintf(json,sizeof(json),
        "{\"v\":1,\"boot_id\":\"%s\",\"camera_epoch_us\":%llu,\"frame\":%llu,\"camera_us\":%llu,\"dequeue_us\":%llu,\"pts_us\":%llu,\"clock_ok\":%s,\"v4l2_flags\":%u,\"tof\":%s}",
        boot,(unsigned long long)epoch_us,(unsigned long long)frame,(unsigned long long)camera_us,
        (unsigned long long)dequeue_us,(unsigned long long)pts_us,clock_ok?"true":"false",flags,tof);
    if(n<=0||size_t(n)>=sizeof(json))return;
    std::vector<unsigned char> rbsp;
    rbsp.push_back(5); // user_data_unregistered
    size_t size=16+size_t(n);while(size>=255){rbsp.push_back(255);size-=255;}rbsp.push_back(size);
    const char uuid[]="LUMI_TOF_SYNC_V1";
    rbsp.insert(rbsp.end(),uuid,uuid+16);rbsp.insert(rbsp.end(),json,json+n);rbsp.push_back(0x80);
    const unsigned char start[]={0,0,0,1,6};out.insert(out.end(),start,start+5);
    unsigned zeros=0;
    for(unsigned char c:rbsp){if(zeros>=2&&c<=3){out.push_back(3);zeros=0;}out.push_back(c);zeros=c==0?zeros+1:0;}
}
#endif
