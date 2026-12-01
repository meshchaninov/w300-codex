#include "bt_sco_event.h"
static u32 word(const u8 *p){return p[0]|(u32)p[1]<<8|(u32)p[2]<<16|(u32)p[3]<<24;}
int bt_sco_event(const void *signal,u32 length,u32 tag,const u8 peer[6],BtScoEvent *out){
    const u8 *b=signal;u32 i,id;u16 handle;
    if(!b || !peer || !out || !tag || length<8)return -1;
    id=word(b);
    if(!((id==0x3e92 && length==32) || (id==0x3e96 && length==20)) || word(b+4)!=tag)return -1;
    for(i=0;i<6;i++)if(peer[i]!=b[8+i])return -1;
    handle=b[14]|(u16)b[15]<<8;
    /* A failed creation has no allocated SCO handle. Stock 4493cd29
     * reports it as 3e96/FFFF with a nonzero reason. Never treat that as
     * a successful connection, but don't lose the completion either. */
    if(handle>0x0eff && !(id==0x3e96 && handle==0xffff && b[16]))return -1;
    for(i=0;i<sizeof(*out);i++)((u8*)out)[i]=0;
    out->signal=id;out->tag=tag;out->handle=handle;
    for(i=0;i<6;i++)out->peer[i]=b[8+i];
    if(id==0x3e92)for(i=0;i<16;i++)out->parameters[i]=b[14+i];
    else out->reason=b[16];
    return 0;
}
