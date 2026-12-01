#include "bt_incoming.h"
static u32 word(const u8*p){return p[0]|(u32)p[1]<<8|(u32)p[2]<<16|(u32)p[3]<<24;}
static int request(BtIncoming*s,u32 remove){
    u32 r[2]={1,s->tag};
    if(*(const volatile u32*)0x44c10230!=0x3dcb)return -1;
    return ((int(*)(const u32*,u32,u32))0x44c101e1)(r,remove,0xa5);
}
int bt_incoming_released(const BtIncoming*s){return s->phase==BTI_OFF || s->phase==BTI_FAILED;}
int bt_incoming_begin(BtIncoming*s,u32 tag){
    int r;if(!s || !tag || !bt_incoming_released(s))return -1;
    for(u32 i=0;i<sizeof(*s);i++)((u8*)s)[i]=0;
    s->tag=tag;s->phase=BTI_STARTING;r=request(s,0);
    if(r!=BT_PENDING){s->phase=BTI_FAILED;s->error=(u32)r;}
    return r;
}
void bt_incoming_stop(BtIncoming*s){
    int r;s->stop=1;if(s->phase!=BTI_ON)return;
    r=request(s,1);
    if(r==BT_PENDING)s->phase=BTI_STOPPING;
    else s->error=(u32)r; /* Still subscribed: retain ownership for retry. */
}
int bt_incoming_feed(BtIncoming*s,const void*signal,u32 size,const u8*peer,u32 owner){
    const u8*p=signal;u32 id,i;if(!s || !p || size<8 || word(p+4)!=s->tag)return -1;
    id=word(p);
    if(id==0x3dd1 && size==12){
        if(s->phase!=BTI_STARTING && s->phase!=BTI_STOPPING)return -1;
        s->error=p[8];
        if(s->phase==BTI_STARTING){s->phase=s->error?BTI_FAILED:BTI_ON;if(s->stop)bt_incoming_stop(s);}
        else if(!s->error)s->phase=BTI_OFF;
        else s->phase=BTI_STUCK; /* Retain ownership; no unbounded retries. */
        return 0;
    }
    if(id!=0x3e91 || size!=16 || s->phase!=BTI_ON || !peer || s->stop)return -1;
    s->events++;s->last_type=p[14];s->peer_matches=1;
    for(i=0;i<6;i++)if(p[8+i]!=peer[i])s->peer_matches=0;
    /* Observation only. The stock accept handler consumes a global pending
     * request without checking its peer. Never invoke it from this probe. */
    const volatile u32*sub=*(const volatile u32*const volatile*)(0x4c0ab0cc+0xa5*4);
    s->exclusive=sub && sub[0]==owner && sub[1]==s->tag && sub[2]==0;
    return 0;
}
