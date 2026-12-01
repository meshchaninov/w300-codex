#include "bt_sco_session.h"
static u32 word(const u8*p){return p[0]|(u32)p[1]<<8|(u32)p[2]<<16|(u32)p[3]<<24;}
int bt_sco_releasable(const BtScoSession*s){return s && (s->phase==SCO_IDLE || s->phase==SCO_FAILED);}
int bt_sco_begin(BtScoSession*s,u32 tag,const u8 peer[6],int ready){
    u32 i;int r;
    if(!s || !tag || !peer || !ready || !bt_sco_releasable(s))return -1;
    for(i=0;i<6;i++)s->peer.bytes[i]=peer[i];
    s->tag=tag;s->status=0;s->cancel=0;s->handle=0xffff;
    s->phase=SCO_CONNECTING;
    r=bt_sync_connect(tag,0xffff,&s->peer);
    if(r!=BT_PENDING){s->status=(u32)r;s->phase=SCO_FAILED;}
    return r;
}
void bt_sco_stop(BtScoSession*s){
    int r;
    if(!s)return;
    s->cancel=1;
    /* Pending requests retain ownership until completion. A late successful
     * connect is closed, even if the GUI/module has already disappeared. */
    if(s->phase!=SCO_OPEN)return;
    r=bt_sync_disconnect(s->tag,&s->peer);
    if(r==BT_PENDING)s->phase=SCO_CLOSING;
    else s->status=(u32)r;
}
int bt_sco_accept_owned(BtScoSession*s,u32 tag,const u8 peer[6],u32 reply_owner){
    int r;if(!s || !tag || !peer || !reply_owner || !bt_sco_releasable(s))return -1;
    for(u32 i=0;i<6;i++)s->peer.bytes[i]=peer[i];
    s->tag=tag;s->status=0;s->cancel=0;s->handle=0xffff;s->phase=SCO_CONNECTING;
    r=bt_sync_accept_as(tag,&s->peer,reply_owner);
    if(r!=BT_PENDING){s->status=(u32)r;s->phase=SCO_FAILED;}
    return r;
}
int bt_sco_feed(BtScoSession*s,const void*signal,u32 size){
    const u8*p=signal;BtScoEvent e;u32 id;
    if(!s || !p || size<8 || !s->tag || word(p+4)!=s->tag)return -1;
    id=word(p);
    if((id==0x3e8f || id==0x3e90) && size==12){
        if(s->phase!=SCO_CONNECTING)return -1;
        s->events++;s->status=(u32)p[8]<<8|p[9];
        if(s->status)s->phase=SCO_FAILED;
        return 0;
    }
    if(id==0x3e95 && size==12){
        if(s->phase!=SCO_CLOSING)return -1;
        s->events++;s->status=p[8];
        /* Ack alone cannot release the link; await DISCONNECTED. */
        return 0;
    }
    if(bt_sco_event(signal,size,s->tag,s->peer.bytes,&e))return -1;
    if(e.signal==0x3e92){
        if(s->phase!=SCO_CONNECTING)return -1;
        s->handle=e.handle;s->phase=SCO_OPEN;s->status=0;s->events++;
        if(s->cancel)bt_sco_stop(s);
        return 0;
    }
    if(bt_sco_releasable(s))return -1;
    if(s->phase!=SCO_CONNECTING && e.handle!=s->handle)return -1;
    s->events++;s->status=e.reason;s->phase=SCO_IDLE;s->handle=0xffff;
    return 0;
}
