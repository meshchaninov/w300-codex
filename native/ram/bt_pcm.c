#include "bt_pcm.h"
#define ROM(a,t) ((t)(a))
typedef struct {u32 asynchronous,tag;} Request;
static u32 word(const u8 *p){return p[0]|(u32)p[1]<<8|(u32)p[2]<<16|(u32)p[3]<<24;}
int bt_pcm_request(u32 tag,const BtPcmConfig *c){
    Request r={1,tag};u32 lo;
    if(!tag || !c || c->bytes[0]>2)return -1;
    if(*(const volatile u32*)0x44c06918!=0xb533b406 ||
       *(const volatile u32*)0x44c06968!=0x3dff ||
       *(const volatile u32*)0x4442eb08!=0x3ea3)return -2;
    lo=word(c->bytes);
    /* Native wrapper takes a five-byte structure BY VALUE in r1/r2. */
    return ROM(0x44c06919,int(*)(const Request*,u32,u32))(&r,lo,c->bytes[4]);
}
static int restore(BtPcm *p){
    int r;p->phase=PCM_RESTORING;
    r=bt_pcm_request(p->tag+1,&p->saved);
    if(r!=1){p->restore_error=(u32)r;p->phase=PCM_HELD;}
    return r;
}
int bt_pcm_begin(BtPcm *p,u32 tag,const BtPcmConfig *saved,const BtPcmConfig *desired){
    int r;u32 i;
    if(!p || p->phase!=PCM_IDLE || !tag || tag==~0u || !saved || !desired ||
       saved->bytes[0]>2 || desired->bytes[0]>2)return -1;
    p->tag=tag;p->cancel=0;p->error=0;p->restore_error=0;
    for(i=0;i<5;i++)p->saved.bytes[i]=saved->bytes[i];
    p->phase=PCM_SETTING;r=bt_pcm_request(tag,desired);
    if(r!=1){p->error=(u32)r;p->phase=PCM_IDLE;}
    return r;
}
int bt_pcm_stop(BtPcm *p){
    if(!p)return -1;
    p->cancel=1;
    if(p->phase==PCM_SET)return restore(p);
    return p->phase==PCM_IDLE?0:1;
}
int bt_pcm_feed(BtPcm *p,const void *signal,u32 length){
    const u8 *b=signal;u32 tag;
    if(!p || !b || length<12 || word(b)!=0x3ea3)return -1;
    tag=word(b+4);
    if(p->phase==PCM_SETTING && tag==p->tag){
        p->error=b[8];
        /* The stock handler saves configuration BEFORE the controller call.
         * Therefore failure also requires restoration of the saved bytes. */
        if(p->cancel || p->error)return restore(p);
        p->phase=PCM_SET;return 0;
    }
    if(p->phase==PCM_RESTORING && tag==p->tag+1){
        p->restore_error=b[8];
        p->phase=p->restore_error?PCM_HELD:PCM_IDLE;return 0;
    }
    return -1;
}
