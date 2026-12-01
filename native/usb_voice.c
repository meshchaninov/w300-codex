/* W300 R4EA031: automatic half-duplex USB voice client.
 * MMI owns recorder, playback and every file operation; AT uses a RAM mailbox.
 * No mutable static storage or cross-thread Book access. Back closes locally. */
typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;
void *memcpy(void *dst,const void *src,unsigned int n){
    u8 *d=(u8*)dst;const u8 *s=(const u8*)src;u32 i;for(i=0;i<n;i++)d[i]=s[i];return dst;
}
typedef struct Book Book;
typedef struct Page Page;
struct Book {void *xbook;void (*close)(Book*);int id;const Page *page,*base;void *guis;};
typedef struct {int event;int (*handler)(void*,Book*);} Event;
struct Page {const char *name;void *sub;const Event *events;};
typedef struct {Book book;void *gui,*rec,*audio;u32 status,title,play_handle;u16 timer,phase;u32 session,closing;u32 saved_volume,volume_flags;
    int gain_min,gain_max;u32 samples,poll_count,media_min,media_max,exit_requested;u32 sid,turn,wait_count,reply_ms;void *mailbox;} App;

#define FN(a,t) ((t)(a))
#define ALLOC FN(0x453dc169,void*(*)(u32,int,int))
#define FREE FN(0x453dce9d,void(*)(void*))
#define CREATE_BOOK FN(0x45227cbd,int(*)(Book*,void(*)(Book*),const Page*,const char*,int,void*))
#define CLOSE_BOOK FN(0x452281e5,void(*)(Book*))
#define FIND_BOOK FN(0x454b8a55,Book*(*)(int(*)(Book*)))
#define FOCUS FN(0x45227f01,void(*)(Book*,int))
#define GOTO FN(0x45227a39,void(*)(Book*,const Page*))
#define TIMER FN(0x45227055,u16(*)(int,void(*)(u16,void*),void*))
#define KILL FN(0x452270a5,void(*)(u16*))
#define TEXT FN(0x45286a45,u32(*)(const u16*,int,int))
#define TEXT_FREE FN(0x45286c15,void(*)(u32))
#define LIST FN(0x450f7e39,void*(*)(Book*,int))
#define LIST_COUNT FN(0x450f8061,void(*)(void*,int))
/* The public W300 library mislabels 450f8221 as SetNoItemText.
 * Exact MAIN follows 452646c4 -> 45272494 and stores a byte option,
 * not a TEXTID. Use the hardware-tested title setter for all phases. */
#define TITLE FN(0x4511b749,void(*)(void*,u32))
#define SHOW FN(0x4511b631,void(*)(void*))
#define GUI_FREE FN(0x4511b3b1,void(*)(void*))
#define KEY FN(0x45122f99,void(*)(void*,u16,void(*)(Book*,void*)))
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

#include "voice_files.h"
#include "voice_mailbox.h"
#include "voice_at_queue.h"

enum {OPENING=1,RECORDING,SETTLING,PLAYING,FINISHED,FAILED,STOPPING,WAIT_REPLY};
const u16 conversation_menu_id[]=L"CodexLoop";
static const u16 folder[]=L"/usb/audio";
static const u16 filename[]=L"codex-usb-input.amr";

static void kill_timer(App *a){if(a->timer){KILL(&a->timer);a->timer=0;}}
static void status(App *a,const u16 *s){
    /* 4528ce64 consumes the new TEXTID and destroys the previous one.
     * GUI destruction owns the last title; do not free these twice. */
    a->status=TEXT(s,0,65535);TITLE(a->gui,a->status);
}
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
    kill_timer(a);release_recording(a);stop_playback(a);a->phase=FAILED;publish(a,LINK_ERROR,0,0);
    if(a->gui)status(a,message);
}
static void on_close(Book *book){
    App *a=(App*)book;if(a->closing)return;a->closing=1;
    publish(a,LINK_CLOSED,0,0);kill_timer(a);release_recording(a);stop_playback(a);
    if(a->gui){GUI_FREE(a->gui);a->gui=0;}
    a->status=0;a->title=0;
    /* FreeBook frees the Book allocation AFTER invoking on_close. */
}
static void tick(u16 timer,void *data);
static void request_stop(App *a){
    kill_timer(a);a->phase=STOPPING;status(a,L"Stopping microphone");
    a->timer=TIMER(5000,tick,a);
    REC_STOP(a->rec);
    if(!a->timer)failed(a,L"Stop timer failed");
}
static void request_exit(Book *book){
    App *a=(App*)book;
    a->exit_requested=1;publish(a,LINK_CLOSED,0,0);
    if(a->phase==RECORDING)request_stop(a);
    else if(a->phase!=STOPPING && a->phase!=OPENING)CLOSE_BOOK(book);
}
static void end_key(Book *book,void *gui){(void)gui;request_exit(book);}
static int end_event(void *data,Book *book){(void)data;request_exit(book);return 1;}
static int is_ours(Book *book){return book->close==on_close;}
static void begin_recording(App *a);
static void tick(u16 timer,void *data){
    App *a=(App*)data;Link m;Mailbox *b=(Mailbox*)a->mailbox;u32 size,crc;(void)timer;a->timer=0;
    if(a->closing)return;
    if(a->phase==OPENING || a->phase==STOPPING){
        failed(a,a->phase==OPENING?L"Microphone timeout":L"Recorder stop timeout");
        if(a->exit_requested)CLOSE_BOOK(&a->book);
        return;
    }
    if(a->phase==RECORDING)request_stop(a);
    else if(a->phase==SETTLING){
        if(!file_crc(input_name,INPUT_MAX,&size,&crc) || size<100 || !publish(a,LINK_WAITING,size,crc)){
            failed(a,L"Recording file error");return;
        }
        a->phase=WAIT_REPLY;a->wait_count=0;status(a,L"Waiting for Mac");a->timer=TIMER(25,tick,a);
    }else if(a->phase==WAIT_REPLY){
        service_mailbox(b);
        if(++a->wait_count>7200){failed(a,L"Mac reply timeout");return;}
        m=b->ready;
        if(b->ready_valid && m.sid==a->sid && m.turn==a->turn && m.state==LINK_WAITING && m.ms>=500 && m.ms<=45000 && m.size && m.size<=REPLY_MAX){
            if(!publish(a,LINK_PLAYING,0,0) || !file_crc(reply_name,REPLY_MAX,&size,&crc) || size!=m.size || crc!=m.crc){failed(a,L"Reply check failed");return;}
            a->audio=AUDIO();
            if(!a->audio || !prepare_volume(a)){failed(a,L"Volume setup failed");return;}
            if(PLAY(a->audio,0,0x30d6,0,reply_path,0,&a->play_handle)<0){failed(a,L"Playback unavailable");return;}
            a->phase=PLAYING;a->reply_ms=m.ms;status(a,L"Codex speaking");a->timer=TIMER(m.ms+750,tick,a);
        }else a->timer=TIMER(25,tick,a);
    }else if(a->phase==PLAYING){
        stop_playback(a);
        if(a->turn>=65535){failed(a,L"Session limit");return;}
        a->turn++;begin_recording(a);return;
    }
    if((a->phase==SETTLING || a->phase==WAIT_REPLY || a->phase==PLAYING) && !a->timer)failed(a,L"Timer unavailable");
}
static int acquired(void *event,Book *book){
    App *a=(App*)book;
    if(a->closing || a->phase!=OPENING || !a->rec)return 1;
    if(ACQUIRED(a->rec,event)){failed(a,L"Microphone unavailable");if(a->exit_requested)CLOSE_BOOK(book);return 1;}
    kill_timer(a);
    if(a->exit_requested){release_recording(a);CLOSE_BOOK(book);return 1;}
    if(RECORD(a->rec,filename,folder,65536)){
        /* Stock failed-start wrapper already ends this session. */
        a->session=0;failed(a,L"Cannot start recording");return 1;
    }
    a->phase=RECORDING;status(a,L"Speak now (8 sec)");a->timer=TIMER(8000,tick,a);
    if(!a->timer)failed(a,L"Timer unavailable");
    return 1;
}
static int record_stopped(void *event,Book *book){
    App *a=(App*)book;(void)event;
    if(a->closing || (a->phase!=STOPPING && a->phase!=RECORDING))return 0;
    kill_timer(a);
    /* A natural stop may arrive before our eight-second timer. Either way
     * the stop acknowledgement precedes REC_END, as in stock SoundRecorder. */
    a->phase=STOPPING;release_recording(a);
    if(a->exit_requested){CLOSE_BOOK(book);return 1;}
    a->phase=SETTLING;status(a,L"Sending to Mac");a->timer=TIMER(1000,tick,a);
    if(!a->timer)failed(a,L"Timer unavailable");
    return 1;
}
static int raw_audio_event(void *event,Book *book){
    const u16 *header=(const u16*)event;
    if(!header)return 0;
    if(header[0]==0x37ac && header[1]==16)return acquired(event,book);
    if(header[0]==0x37ab && header[1]==3)return record_stopped(event,book);
    return 0;
}
static void begin_recording(App *a){
    int error=0;
    ((Mailbox*)a->mailbox)->ready_valid=0;
    if(!publish(a,LINK_RECORDING,0,0)){failed(a,L"State file error");return;}
    status(a,L"Starting microphone");
    DELETE_FILE(folder,filename,&error);
    a->rec=REC_NEW();if(!a->rec){failed(a,L"Audio unavailable");return;}
    a->phase=OPENING;
    if(ACQUIRE(a->rec)){failed(a,L"Microphone busy");return;}
    a->session=1;a->timer=TIMER(5000,tick,a);
    if(!a->timer)failed(a,L"Timer unavailable");
}
static int enter(void *event,Book *book){
    App *a=(App*)book;Mailbox *b;(void)event;
    a->gui=LIST(book,0);if(!a->gui){CLOSE_BOOK(book);return 1;}
    LIST_COUNT(a->gui,0);KEY(a->gui,0xfc0,end_key);KEY(a->gui,0xfaf,end_key);
    status(a,L"Codex USB voice");SHOW(a->gui);
    b=create_mailbox();a->mailbox=b;
    if(!b){failed(a,L"Mailbox unavailable");return 1;}
    if(b->state.sid>=65535){failed(a,L"Session limit");return 1;}
    a->sid=b->state.sid+1;
    a->turn=1;begin_recording(a);return 1;
}
static const Event base_events[]={{0x37b3,acquired},{0x37ac,raw_audio_event},{0x37b0,record_stopped},{0x37ab,raw_audio_event},{0x7b2,end_event},{17,end_event},{0,0}};
static const Event main_events[]={{5,enter},{0,0}};
static const Page base_page={"CodexLoopBase",0,base_events};
static const Page main_page={"CodexLoopMain",0,main_events};

__attribute__((section(".text.voice_entry")))
int conversation_entry(void *menu){
    App *a;Book *existing;u32 i;u8 *p=(u8*)menu;
    if(!p)return 0;
    if(p[10]==2){p[20]=1;return 0;}
    if(p[10]!=0)return 0;
    existing=FIND_BOOK(is_ours);if(existing){FOCUS(existing,0);return 0;}
    a=ALLOC(sizeof(App),1,5);if(!a)return 0;
    for(i=0;i<sizeof(App);i++)((u8*)a)[i]=0;
    if(!CREATE_BOOK(&a->book,on_close,&base_page,"CodexLoop",-1,0)){FREE(a);return 0;}
    GOTO(&a->book,&main_page);return 0;
}
