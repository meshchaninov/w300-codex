#include "bt_peer.h"
static u32 word(const u8 *p){return p[0]|(u32)p[1]<<8|(u32)p[2]<<16|(u32)p[3]<<24;}
int bt_peer_feed(BtPeer *s,const void *signal,u32 length,u32 tag,u32 service){
    const u8 *p=signal;u32 id,connection,i,any=0,all=255;
    if(!s || !p || !tag || !service || service==~0u || length<8)return -1;
    id=word(p);if(word(p+4)!=tag)return -1;
    if(id==0x3e8e){
        if(length!=32 || word(p+8)!=service || p[23]!=33)return -1;
        connection=word(p+12);
        if((connection&0xffff0000)!=0x00220000)return -1;
        for(i=0;i<6;i++){any|=p[16+i];all&=p[16+i];}
        if(!any || all==255)return -1;
        if(s->connection){
            if(s->connection!=connection)return -1;
            for(i=0;i<6;i++)if(s->address[i]!=p[16+i])return -1;
            return 0;
        }
        s->connection=connection;s->opens++;s->mapped_type=p[22];s->reason=0;
        for(i=0;i<6;i++)s->address[i]=p[16+i];
        return 1;
    }
    if(id==0x3e94){
        if(length!=16 || !s->connection || word(p+8)!=s->connection)return -1;
        s->connection=0;s->closes++;s->reason=p[14];
        return 1;
    }
    return -1;
}
