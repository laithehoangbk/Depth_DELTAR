#include <cassert>
#include <vector>
#include "sync_metadata.h"
int main(){
 std::vector<unsigned char> packet;
 append_sync_sei(packet,sync_monotonic_us(),0,1,0x2000,1);
 assert(packet.size()>100 && packet[4]==6);
 std::vector<unsigned char> rbsp;
 for(size_t i=5;i<packet.size();++i){
  if(i>=7&&packet[i]==3&&packet[i-1]==0&&packet[i-2]==0)continue;
  rbsp.push_back(packet[i]);
 }
 assert(rbsp[0]==5);size_t pos=1,size=0;
 while(rbsp[pos]==255){size+=255;++pos;}size+=rbsp[pos++];
 assert(pos+size+1==rbsp.size());assert(rbsp.back()==0x80);
 assert(!std::memcmp(rbsp.data()+pos,"LUMI_TOF_SYNC_V1",16));
 return 0;
}
