#include "api.h"
#include "firmware.h"
typedef struct Book Book;
#define BARRIER() __asm__ volatile("" ::: "memory")
#include "../voice_files.h"
typedef struct {
    u32 magic;
    volatile u32 version;
    Link state;
    Link ready;
    u32 ready_valid;
    volatile u32 flag; /* 0 idle, 1 submitted, 2 MMI working, 3 completed */
    u32 seq,op,sid,turn,off,count,crc,ms;
    u32 result,size,result_crc;
    int stage,detail;
    int upload_fd;
    u32 upload_size;
    u8 data[128];
} Mailbox;
static void close_upload(Mailbox *b){
    if(b->upload_fd>=0){FCLOSE(b->upload_fd);b->upload_fd=-1;}
    b->upload_size=0;
}
static void publish_box(Mailbox *b,Link *m){
    m->magic=LINK_MAGIC;m->check=~crc_step(~0u,(const u8*)m,28);
    b->version++;BARRIER();b->state=*m;BARRIER();b->version++;BARRIER();
}
/* Called only by the screen timer. Never reached from AT. */
__attribute__((noinline)) static void service_mailbox(Mailbox *b){
    u32 size=0,crc=0;int f,n;
    if(!b || b->flag!=1)return;
    b->flag=2;BARRIER();b->result=0;b->stage=0;b->detail=0;
    if(b->state.state!=LINK_WAITING || b->sid!=b->state.sid || b->turn!=b->state.turn)goto done;
    if(b->op==4){
        if(b->state.size>INPUT_MAX || b->off>b->state.size || b->count>b->state.size-b->off)goto done;
        f=FOPEN(audio_dir,input_name,1,0x180,0);if(f<0)goto done;
        n=FSEEK(f,b->off,0)==(int)b->off?FREAD(f,b->data,b->count):-1;
        if(FCLOSE(f)<0 || n!=(int)b->count)goto done;
        b->result=1;
    }else if(b->op==5){
        b->stage=1;
        if(b->off>REPLY_MAX-b->count)goto done;
        if(!b->off){
            close_upload(b);b->stage=2;
            b->upload_fd=FOPEN(audio_dir,reply_name,0x302,0x180,0);
            b->detail=b->upload_fd;if(b->upload_fd<0)goto done;
        }
        if(b->upload_fd<0 || b->off!=b->upload_size){b->detail=b->upload_size;goto done;}
        b->stage=4;n=FWRITE(b->upload_fd,b->data,b->count);b->detail=n;
        if(n!=(int)b->count){close_upload(b);goto done;}
        b->upload_size+=b->count;
        b->size=b->off+b->count;b->result=1;
    }else if(b->op==6){
        b->stage=6;
        if(b->upload_fd<0 || b->upload_size!=b->off)goto done;
        b->detail=FCLOSE(b->upload_fd);b->upload_fd=-1;
        if(b->detail<0)goto done;
        if(!b->off || !file_crc(reply_name,REPLY_MAX,&size,&crc) || size!=b->off || crc!=b->crc)goto done;
        b->ready=b->state;b->ready.size=size;b->ready.crc=crc;b->ready.ms=b->ms;
        b->ready_valid=1;b->size=size;b->result_crc=crc;b->result=1;
    }
 done:BARRIER();b->flag=3;BARRIER();
}

typedef struct {
    const RamApi *api;
    void *rec, *audio, *mailbox;
    u32 play_handle, session, closing, saved_volume, volume_flags;
    u32 exit_requested, sid, turn, wait_count, reply_ms, done;
    u16 timer, phase;
    Mailbox box;
} App;
#define REC_NEW FN(0x45000bbd,void*(*)(void))
#define REC_FREE FN(0x45000c2d,int(*)(void*))
#define ACQUIRE FN(0x45000939,int(*)(void*))
#define ACQUIRED FN(0x45000971,int(*)(void*,void*))
#define RECORD FN(0x450009c1,int(*)(void*,const u16*,const u16*,u32))
#define REC_STOP FN(0x45000b2d,void(*)(void*))
#define REC_END FN(0x45000b45,void(*)(void*))
#define AUDIO FN(0x450db95d,void*(*)(void))
/* Use the instance's dispatch table, as stock ServiceMenu does. The
 * AudioControl factory can return a proxy for another execution context;
 * fixed implementation addresses bypass that dispatch. Offsets verified
 * against this MAIN's service-test call sites, not a newer public header. */
#define METHOD(o,offset,t) ((t)((*(const u32*const*)(o))[(offset)/4]))
static int PLAY(void *o,const void *observer,int event,int data,const u16 *p,int speaker,u32 *h){
    return METHOD(o,0xa4,int(*)(void*,const void*,int,int,const u16*,int,u32*))(o,observer,event,data,p,speaker,h);
}
static int PLAY_STOP(void *o,u32 h){return METHOD(o,0xa8,int(*)(void*,u32))(o,h);}
static int VOLUME_GET(void *o,int type,u8 *v){return METHOD(o,0xd4,int(*)(void*,int,u8*))(o,type,v);}
static int VOLUME_SET(void *o,int type,u8 v){return METHOD(o,0xd0,int(*)(void*,int,u8))(o,type,v);}
#define VOLUME_CONTROL FN(0x450e2715,void(*)(int))
#define IS_VOLUME_BOOK FN(0x455cba29,int(*)(Book*))
/* Exact MAIN read-only getters. GetGain returns signed dB and class;
 * invalid/finished handles return a negative result, leaving outputs alone. */
#define SESSION_GAIN FN(0x453e0f3d,int(*)(u32,signed char*,u8*))
#define SILENT FN(0x453e4e29,int(*)(void))
#define DELETE_FILE FN(0x451418c5,int(*)(const u16*,const u16*,int*))


enum {OPENING=1,RECORDING,SETTLING,PLAYING,FINISHED,FAILED,STOPPING,WAIT_REPLY};
static const u16 folder[]=L"/usb/audio";
static const u16 filename[]=L"codex-usb-input.amr";
static void tick(u16 timer, void *data);
static void kill_timer(App *a) { a->api->timer(a->api->context,0); a->timer=0; }
static u16 module_timer(App *a,int ms,void (*callback)(u16,void*),void *data) {
    (void)callback; (void)data; a->api->timer(a->api->context,(u32)ms); return 1;
}
static void status(App *a,const u16 *text) { a->api->title(a->api->context,text); }
static void finish_exit(App *a) { a->done=1; a->closing=1; kill_timer(a); }
static int publish(App *a,u32 state,u32 size,u32 crc){
    Link m={LINK_MAGIC,a->sid,a->turn,state,size,crc,0,0};
    if(!a->sid || !a->mailbox)return 0;
    publish_box((Mailbox*)a->mailbox,&m);return 1;
}
static void release_recording(App *a){
    if(!a->rec)return;
    if(a->session){
        if(a->phase==RECORDING)REC_STOP(a->rec);
        REC_END(a->rec);a->session=0;
    }
    REC_FREE(a->rec);a->rec=0;
}
static void restore_volume(App *a){
    /* Stock service test saves/restores media volume (45033ee0/450340e6).
     * Restore on completion, failure and Back, not just normal completion. */
    if(a->volume_flags&1)VOLUME_SET(a->audio,3,(u8)a->saved_volume);
    if(a->volume_flags&2)VOLUME_CONTROL((a->volume_flags>>2)&1);
    a->volume_flags=0;
}
static int prepare_volume(App *a){
    Book *controller;u8 previous=0;
    if(VOLUME_GET(a->audio,3,&previous)<0 || previous<18 || previous>33)return 0;
    a->saved_volume=previous;a->volume_flags=1;
    controller=FIND_BOOK(IS_VOLUME_BOOK);
    if(controller){
        a->volume_flags|=2|((((u8*)controller)[32]!=0)<<2);
        VOLUME_CONTROL(1);
    }
    /* Exact stock service-test initial level:30 = -9 dB, never max33. */
    if(VOLUME_SET(a->audio,3,30)<0){restore_volume(a);return 0;}
    return 1;
}
static void stop_playback(App *a){
    if(a->audio && a->play_handle){PLAY_STOP(a->audio,a->play_handle);a->play_handle=0;}
    restore_volume(a);
}
static void failed(App *a,const u16 *message){
    close_upload(&a->box);
    kill_timer(a);release_recording(a);stop_playback(a);a->phase=FAILED;publish(a,LINK_ERROR,0,0);
    status(a,message);
}
static void request_stop(App *a){
    kill_timer(a);a->phase=STOPPING;status(a,L"Stopping microphone");
    a->timer=module_timer(a,5000,tick,a);
    REC_STOP(a->rec);
    if(!a->timer)failed(a,L"Stop timer failed");
}
static void begin_recording(App *a);
static void tick(u16 timer,void *data){
    App *a=(App*)data;Link m;Mailbox *b=(Mailbox*)a->mailbox;u32 size,crc;(void)timer;a->timer=0;
    if(a->closing)return;
    if(a->phase==OPENING || a->phase==STOPPING){
        status(a,L"Waiting for audio stop");
        return;
    }
    if(a->phase==RECORDING)request_stop(a);
    else if(a->phase==SETTLING){
        if(!file_crc(input_name,INPUT_MAX,&size,&crc) || size<100 || !publish(a,LINK_WAITING,size,crc)){
            failed(a,L"Recording file error");return;
        }
        a->phase=WAIT_REPLY;a->wait_count=0;status(a,L"Waiting for Mac");a->timer=module_timer(a,25,tick,a);
    }else if(a->phase==WAIT_REPLY){
        service_mailbox(b);
        if(++a->wait_count>7200){failed(a,L"Mac reply timeout");return;}
        m=b->ready;
        if(b->ready_valid && m.sid==a->sid && m.turn==a->turn && m.state==LINK_WAITING && m.ms>=500 && m.ms<=45000 && m.size && m.size<=REPLY_MAX){
            if(!publish(a,LINK_PLAYING,0,0) || !file_crc(reply_name,REPLY_MAX,&size,&crc) || size!=m.size || crc!=m.crc){failed(a,L"Reply check failed");return;}
            a->audio=AUDIO();
            if(!a->audio || !prepare_volume(a)){failed(a,L"Volume setup failed");return;}
            if(PLAY(a->audio,0,0x30d6,0,reply_path,0,&a->play_handle)<0){failed(a,L"Playback unavailable");return;}
            a->phase=PLAYING;a->reply_ms=m.ms;status(a,L"Codex speaking");a->timer=module_timer(a,m.ms+750,tick,a);
        }else a->timer=module_timer(a,25,tick,a);
    }else if(a->phase==PLAYING){
        stop_playback(a);
        if(a->turn>=65535){failed(a,L"Session limit");return;}
        a->turn++;begin_recording(a);return;
    }
    if((a->phase==SETTLING || a->phase==WAIT_REPLY || a->phase==PLAYING) && !a->timer)failed(a,L"Timer unavailable");
}
static int acquired(void *event,App *book){
    App *a=book;
    if(a->closing || a->phase!=OPENING || !a->rec)return 1;
    if(ACQUIRED(a->rec,event)){failed(a,L"Microphone unavailable");if(a->exit_requested)finish_exit(a);return 1;}
    kill_timer(a);
    if(a->exit_requested){release_recording(a);finish_exit(a);return 1;}
    if(RECORD(a->rec,filename,folder,65536)){
        /* Stock failed-start wrapper already ends this session. */
        a->session=0;failed(a,L"Cannot start recording");return 1;
    }
    a->phase=RECORDING;status(a,L"Speak now (8 sec)");a->timer=module_timer(a,8000,tick,a);
    if(!a->timer)failed(a,L"Timer unavailable");
    return 1;
}
static int record_stopped(void *event,App *book){
    App *a=book;(void)event;
    if(a->closing || (a->phase!=STOPPING && a->phase!=RECORDING))return 0;
    kill_timer(a);
    /* A natural stop may arrive before our eight-second timer. Either way
     * the stop acknowledgement precedes REC_END, as in stock SoundRecorder. */
    a->phase=STOPPING;release_recording(a);
    if(a->exit_requested){finish_exit(a);return 1;}
    a->phase=SETTLING;status(a,L"Sending to Mac");a->timer=module_timer(a,1000,tick,a);
    if(!a->timer)failed(a,L"Timer unavailable");
    return 1;
}
static int raw_audio_event(void *event,App *book){
    const u16 *header=(const u16*)event;
    if(!header)return 0;
    if(header[0]==0x37ac && header[1]==16)return acquired(event,book);
    if(header[0]==0x37ab && header[1]==3)return record_stopped(event,book);
    return 0;
}
static void begin_recording(App *a){
    int error=0;
    close_upload(&a->box);
    ((Mailbox*)a->mailbox)->ready_valid=0;
    if(!publish(a,LINK_RECORDING,0,0)){failed(a,L"State file error");return;}
    status(a,L"Starting microphone");
    DELETE_FILE(folder,filename,&error);
    a->rec=REC_NEW();if(!a->rec){failed(a,L"Audio unavailable");return;}
    a->phase=OPENING;
    if(ACQUIRE(a->rec)){failed(a,L"Microphone busy");return;}
    a->session=1;a->timer=module_timer(a,5000,tick,a);
    if(!a->timer)failed(a,L"Timer unavailable");
}

static int message(App *a, RamMessage *message) {
    Mailbox *box=&a->box;
    const u8 *data=message->request;
    u32 operation,offset,count,turn,i;
    if(message->request_size<16) return -1;
    operation=((const u32*)data)[0]; turn=((const u32*)data)[1];
    offset=((const u32*)data)[2]; count=((const u32*)data)[3];
    message->response_size=0;
    if(operation==0) {
        for(i=0;i<sizeof(Link);i++) message->response[i]=((u8*)&box->state)[i];
        message->response_size=sizeof(Link); return 0;
    }
    if(box->state.state!=LINK_WAITING || turn!=a->turn) return -1;
    box->sid=a->sid; box->turn=turn; box->off=offset; box->count=count;
    if(operation==1) {
        if(!count || count>128 || offset>box->state.size || count>box->state.size-offset) return -1;
        box->op=4;
    } else if(operation==2) {
        if(!count || count>48 || message->request_size!=16+count || offset>REPLY_MAX-count) return -1;
        box->op=5;
        for(i=0;i<count;i++) box->data[i]=data[16+i];
    } else if(operation==3) {
        if(message->request_size!=20 || !offset || offset>REPLY_MAX) return -1;
        box->op=6; box->crc=count; box->ms=((const u32*)data)[4];
        if(box->ms<500 || box->ms>45000) return -1;
    } else return -1;
    box->flag=1; service_mailbox(box);
    if(!box->result) {
        ((int*)message->response)[0]=box->stage;
        ((int*)message->response)[1]=box->detail;
        message->response_size=8;return 0;
    }
    if(operation==1) {
        for(i=0;i<count;i++) message->response[i]=box->data[i];
        message->response_size=count;
    }
    box->flag=0; return 0;
}
__attribute__((section(".text.module_entry")))
int module_entry(const RamApi *api,void *state,u32 event,void *data) {
    App *a=state;
    if(api->version<2) return -1;
    if(event==RAM_START) {
        a->api=api; a->mailbox=&a->box; a->sid=api->session; a->turn=1;a->box.upload_fd=-1;
        begin_recording(a); return a->phase==FAILED?-1:0;
    }
    if(event==RAM_MESSAGE) return message(a,data);
    if(event==RAM_STOP) {
        close_upload(&a->box);
        a->exit_requested=1; publish(a,LINK_CLOSED,0,0);
        if(a->phase==RECORDING) request_stop(a);
        if(a->phase==OPENING || a->phase==STOPPING) return 1;
        release_recording(a); stop_playback(a); finish_exit(a); return 0;
    }
    if(event==RAM_TICK) tick(0,a);
    else if(event==0x37b3) acquired(data,a);
    else if(event==0x37b0) record_stopped(data,a);
    else if(event==0x37ac || event==0x37ab) raw_audio_event(data,a);
    return a->exit_requested && !a->done ? 1 : 0;
}
