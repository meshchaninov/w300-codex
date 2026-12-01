/* Persistent allocation registered under the MMI process, not an arbitrary RAM
 * address. Only the MMI thread allocates. It remains valid until phone reboot.
 * AT has no file, UI, Book or audio access. Single producer/single consumer.
 * ARM7 is single-core; aligned word stores and compiler barriers publish data. */
#define GET_ENV FN(0x44149d27,u32(*)(u32,const char*))
#define SET_ENV FN(0x44149d3b,u32(*)(u32,const char*,u32))
#define MMI_PID (*(const volatile u32*)0x4c0dd954)
#define BARRIER() __asm__ volatile("" ::: "memory")
#define BOX_MAGIC 0x33564243u
static const char box_key[]="codex_usb_voice_v3";
typedef struct {
    u32 magic;
    volatile u32 version;
    Link state;
    Link ready;
    u32 ready_valid;
    volatile u32 flag; /* 0 idle, 1 submitted, 2 MMI working, 3 completed */
    u32 seq,op,sid,turn,off,count,crc,ms;
    u32 result,size,result_crc;
    u8 data[128];
} Mailbox;
static Mailbox *mailbox(void){
    Mailbox *b;u32 pid=MMI_PID;if(!pid)return 0;
    b=(Mailbox*)GET_ENV(pid,box_key);return b && b->magic==BOX_MAGIC?b:0;
}
__attribute__((noinline)) static Mailbox *create_mailbox(void){
    Mailbox *b=mailbox();u32 i;if(b)return b;
    if(!MMI_PID)return 0;
    b=ALLOC(sizeof(*b),1,5);if(!b)return 0;
    for(i=0;i<sizeof(*b);i++)((u8*)b)[i]=0;
    b->magic=BOX_MAGIC;BARRIER();SET_ENV(MMI_PID,box_key,(u32)b);
    if(mailbox()!=b){FREE(b);return 0;}return b;
}
static void publish_box(Mailbox *b,Link *m){
    m->magic=LINK_MAGIC;m->check=~crc_step(~0u,(const u8*)m,28);
    b->version++;BARRIER();b->state=*m;BARRIER();b->version++;BARRIER();
}
static int snapshot(Mailbox *b,Link *m){
    u32 version;if(!b)return 0;version=b->version;if(version&1)return 0;
    BARRIER();*m=b->state;BARRIER();
    return b->version==version && m->magic==LINK_MAGIC && m->sid && m->turn;
}
/* Called only by the screen timer. Never reached from AT. */
__attribute__((noinline)) static void service_mailbox(Mailbox *b){
    u32 size=0,crc=0;int f,n;
    if(!b || b->flag!=1)return;
    b->flag=2;BARRIER();b->result=0;
    if(b->state.state!=LINK_WAITING || b->sid!=b->state.sid || b->turn!=b->state.turn)goto done;
    if(b->op==4){
        if(b->state.size>INPUT_MAX || b->off>b->state.size || b->count>b->state.size-b->off)goto done;
        f=FOPEN(audio_dir,input_name,1,0x180,0);if(f<0)goto done;
        n=FSEEK(f,b->off,0)==(int)b->off?FREAD(f,b->data,b->count):-1;
        if(FCLOSE(f)<0 || n!=(int)b->count)goto done;
        b->result=1;
    }else if(b->op==5){
        if(b->off>REPLY_MAX-b->count || (b->off && file_size(audio_dir,reply_name)!=(int)b->off))goto done;
        f=FOPEN(audio_dir,reply_name,b->off?2:0x302,0x180,0);if(f<0)goto done;
        n=FSEEK(f,b->off,0)==(int)b->off?FWRITE(f,b->data,b->count):-1;
        if(FCLOSE(f)<0 || n!=(int)b->count)goto done;
        b->size=b->off+b->count;b->result=1;
    }else if(b->op==6){
        if(!b->off || !file_crc(reply_name,REPLY_MAX,&size,&crc) || size!=b->off || crc!=b->crc)goto done;
        b->ready=b->state;b->ready.size=size;b->ready.crc=crc;b->ready.ms=b->ms;
        b->ready_valid=1;b->size=size;b->result_crc=crc;b->result=1;
    }
 done:BARRIER();b->flag=3;BARRIER();
}
