/* Read-only AUC snapshots during playback of the existing validated reply.
 * Reuse the proven earpiece and volume lifecycle. Never acquire microphone.
 */
#define module_entry unused_voice_entry
#include "voice.c"
#undef module_entry
typedef struct {App voice;u32 elapsed,count,done;u8 rows[8][304];} PlayTrace;
_Static_assert(sizeof(PlayTrace)<=4096,"Play trace state limit");
static const u32 times[8]={0,250,500,1000,2000,4000,8000,12000};
static void capture(PlayTrace *t){
    u32 i;u8 *p;
    if(t->count>=8)return;
    p=t->rows[t->count];
    ((u32*)p)[0]=t->count;((u32*)p)[1]=t->elapsed;
    ((u32*)p)[2]=t->voice.play_handle;((u32*)p)[3]=t->done;
    for(i=0;i<32;i++)p[16+i]=((const volatile u8*)0x4c04966c)[i];
    for(i=0;i<44;i++)p[48+i]=((const volatile u8*)0x4c04a670)[i];
    p[92]=*(const volatile u8*)0x4c0495c1;
    p[93]=*(const volatile u8*)0x4c0495c2;
    p[94]=*(const volatile u8*)0x4c0495db;
    p[95]=*(const volatile u8*)0x4c04a73e;
    for(i=0;i<200;i++)p[96+i]=((const volatile u8*)0x4c0494f8)[i];
    /* Getter confirms that the playback handle is live; no setter calls. */
    {signed char gain=0;u8 cls=0;int r=SESSION_GAIN(t->voice.play_handle,&gain,&cls);
     ((int*)p)[74]=r;p[300]=(u8)gain;p[301]=cls;}
    t->count++;
}
__attribute__((section(".text.module_entry")))
int module_entry(const RamApi *api,void *state,u32 event,void *data){
    PlayTrace *t=state;App *a=&t->voice;u32 i,n,off;RamMessage *m=data;
    if(api->version<2)return -1;
    if(event==RAM_START){
        u32 size,crc;a->api=api;a->box.upload_fd=-1;
        /* Exact Cove sample delivered and heard in the preceding trace. */
        if(!file_crc(reply_name,REPLY_MAX,&size,&crc) || size!=40401 || crc!=0x911b0d99u){
            status(a,L"Trace reply mismatch");t->done=2;return -1;
        }
        a->audio=AUDIO();
        if(!a->audio || !prepare_volume(a)){
            status(a,L"Trace audio unavailable");t->done=2;return -1;
        }
        if(PLAY(a->audio,0,0x30d6,0,reply_path,0,&a->play_handle)<0){
            stop_playback(a);status(a,L"Trace playback failed");t->done=2;return -1;
        }
        status(a,L"Tracing earpiece");capture(t);api->timer(api->context,250);return 0;
    }
    if(event==RAM_STOP){
        api->timer(api->context,0);stop_playback(a);t->done=1;return 0;
    }
    if(event==RAM_TICK && !t->done){
        t->elapsed+=250;
        if(t->count<8 && t->elapsed>=times[t->count])capture(t);
        if(t->elapsed>=12000){
            stop_playback(a);t->done=1;status(a,L"Earpiece trace done");
        }else api->timer(api->context,250);
        return 0;
    }
    if(event==RAM_MESSAGE && m && m->request_size==12){
        const u32 *q=(const u32*)m->request;m->response_size=0;
        if(q[0]==0){
            ((u32*)m->response)[0]=t->done;((u32*)m->response)[1]=t->count;
            ((u32*)m->response)[2]=t->elapsed;m->response_size=12;return 0;
        }
        n=q[1];off=q[2];
        if(q[0]!=4 || n>=t->count || off>=304)return -1;
        for(i=0;i<128 && off+i<304;i++)m->response[i]=t->rows[n][off+i];
        m->response_size=i;return 0;
    }
    return 0;
}
