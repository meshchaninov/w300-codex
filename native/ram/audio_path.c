#include "audio_path.h"
#define ROM(a,t) ((t)(a))
typedef struct {u32 async,tag;} Request;
static u32 word(const u8 *p){return p[0]|(u32)p[1]<<8|(u32)p[2]<<16|(u32)p[3]<<24;}
static int matches(void){
    return *(const volatile u32*)0x44c02440==0xb082b5ff &&
      *(const volatile u32*)0x44c02508==0x3c58 &&
      *(const volatile u32*)0x44c02634==0x3c59;
}
int audio_path_open(u32 tag,const AudioPathConfig *c){
    Request request={1,tag};
    if(!tag || !c || c->priority<0 || c->priority>2 || c->source< -4 || c->source>6 ||
       c->sink< -3 || c->sink>4 || c->frequency<0 || c->frequency>5 || c->frequency==4 ||
       c->flag<0 || c->flag>1 || c->gain< -96 || c->gain>6)return -1;
    if(!matches())return -2;
    /* Last parameter is used only by the synchronous wrapper. */
    return ROM(0x44c02441,int(*)(const Request*,int,int,int,int,int,int,void*))
      (&request,c->priority,c->source,c->sink,c->frequency,c->flag,c->gain,0);
}
int audio_path_close(u32 tag,const AudioPathHandle *handle){
    Request request={1,tag};
    if(!tag || !handle || !handle->bytes[0])return -1;
    if(!matches())return -2;
    return ROM(0x44c02595,int(*)(const Request*,const AudioPathHandle*))(&request,handle);
}
static int close_owned(AudioPath *p){
    int r;p->phase=AP_CLOSING;
    r=audio_path_close(p->tag,&p->handle);
    if(r!=1){p->phase=AP_HELD;p->error=(u32)r;}
    return r;
}
int audio_path_begin(AudioPath *p,u32 tag,const AudioPathConfig *c){
    int r;
    if(!p || p->phase!=AP_IDLE || p->handle.bytes[0])return -1;
    p->tag=tag;p->cancel=0;p->error=0;p->phase=AP_OPENING;
    r=audio_path_open(tag,c);
    if(r!=1){p->phase=AP_IDLE;p->error=(u32)r;}
    return r;
}
int audio_path_stop(AudioPath *p){
    if(!p)return -1;
    p->cancel=1;
    if(p->phase==AP_OPEN)return close_owned(p);
    /* No retry after close failure; ownership remains pinned. */
    return p->phase==AP_IDLE?0:1;
}
int audio_path_feed(AudioPath *p,const void *signal,u32 length){
    const u8 *b=signal;u32 id,i;
    if(!p || !b || length<9 || word(b+4)!=p->tag)return -1;
    id=word(b);
    if(p->phase==AP_OPENING && id==0x3c8f){
        if(length<24)return -1;
        p->error=b[8];
        if(p->error){p->phase=AP_IDLE;return 0;}
        if(!b[15]){p->phase=AP_HELD;p->error=(u32)-1;return -1;}
        for(i=0;i<6;i++)p->handle.bytes[i]=b[15+i];
        p->phase=AP_OPEN;
        return p->cancel?close_owned(p):0;
    }
    if(p->phase==AP_CLOSING && id==0x3c90){
        p->error=b[8];
        if(p->error)p->phase=AP_HELD;
        else {for(i=0;i<6;i++)p->handle.bytes[i]=0;p->phase=AP_IDLE;}
        return 0;
    }
    return -1;
}
