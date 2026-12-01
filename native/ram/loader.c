#include "api.h"
#ifdef CODEX_BT_OWNER
#include "bt_owner.h"
#endif
typedef struct Book Book;typedef struct Page Page;
struct Book {void *xbook;void (*close)(Book*);int id;const Page *page,*base;void *guis;};
typedef struct {int event;int(*handler)(void*,Book*);} Event;
struct Page {const char *name;void *sub;const Event *events;};
#include "firmware.h"
#define GET_ENV FN(0x44149d27,u32(*)(u32,const char*))
#define SET_ENV FN(0x44149d3b,u32(*)(u32,const char*,u32))
#define CURRENT_PROCESS FN(0x4418fdf0,u32(*)(void))
#define GET_BID FN(0x4418fe28,u32(*)(u32))
#define BARRIER() __asm__ volatile("" ::: "memory")
#define MAGIC 0x314d4152u
#define MAX_PACKAGE 24576u
#define MAX_IMAGE 16384u
#define MAX_STATE 4096u
#define PARSE FN(0x44926339,u32(*)(void*,u32*,u32,u32))
#define AT_END FN(0x44926185,u32(*)(void*))
#define CHANNEL FN(0x449263d5,u32(*)(void*))
#define SEND FN(0x4492cad9,u32(*)(const char*,u16,u32,u32))
/* Exact stock cache functions. Executed only after checking CPU privilege,
 * never from AT or in User mode. No SWI patch or boot-area change required. */
#define CACHE_CLEAN FN(0x441419ec,void(*)(u32,u32))
#define CACHE_DRAIN FN(0x441419e0,void(*)(void))
#define CACHE_INVALIDATE FN(0x44141a1c,void(*)(u32,u32))
extern u32 ram_cpu_mode(void);
void *memcpy(void *dst,const void *src,u32 n){u32 i;for(i=0;i<n;i++)((u8*)dst)[i]=((const u8*)src)[i];return dst;}
enum {IDLE=0,READY=1,RUNNING=2,STOPPING=3};
enum {OK=0,BAD_STATE=1,BAD_RANGE=2,BAD_CRC=3,BAD_PACKAGE=4,UNPRIVILEGED=5,MODULE_FAILED=6};
typedef struct {
 u32 magic;volatile u32 open,sid,mode,tag,received,total,error;
 volatile u32 flag;u32 seq,request_sid,op,a,b,count;u8 bytes[64];u32 result,value;
 u32 active,valid,staging,uploading,expected_crc,entry[2],state_size[2],tags[2],image_size[2];
 u8 banks[2][MAX_PACKAGE+32];u8 state[MAX_STATE];RamMessage message;
#ifdef CODEX_BT_OWNER
 BtOwner bluetooth;
#endif
} Shared;
#ifdef CODEX_LOCAL_APP
const u32 local_state_offset=__builtin_offsetof(Shared,state);
#include "local_manifest.h"
#include "local_ring.h"
#include "local_prime.h"
#endif
typedef struct {Book book;void *gui;Shared *shared;u16 timer;u16 closing;u32 exiting,due;RamApi api;
#ifdef CODEX_LOCAL_APP
 u32 local_step;LocalRing ring;LocalPrime prime;
#endif
} Host;
#ifdef CODEX_BT_OWNER
static const char env_key[]="codex_ram_host_v4";
#else
static const char env_key[]="codex_ram_host_v3";
#endif
const char codex_at_name[]="*ECODEX=";
const u16 conversation_menu_id[]=L"CodexLoop";
static u8 *bank(Shared *s,u32 n){return (u8*)(((u32)&s->banks[n][0]+31)&~31u);}
/* Match ElfPack's environment scope: the OSE block owning the caller.
 * PID_MMI is a separate firmware identifier and is not used here. */
static u32 environment_owner(void) {
    return GET_BID(CURRENT_PROCESS());
}
static Shared *shared(void) {
    u32 owner = environment_owner();
    u32 address;
    if (!owner || owner == ~0u) return 0;
    address = GET_ENV(owner, env_key);
    if (!address || address == ~0u || (address & 3)) return 0;
    Shared *state = (Shared *)address;
    return state->magic == MAGIC ? state : 0;
}
__attribute__((noinline)) static Shared *create_shared(void) {
    Shared *state = shared();
    u32 owner, i;
    if (state) return state;
    owner = environment_owner();
    if (!owner || owner == ~0u) return 0;
    state = ALLOC(sizeof(*state), 1, 5);
    if (!state) return 0;
    for (i = 0; i < sizeof(*state); i++) ((u8 *)state)[i] = 0;
    state->magic = MAGIC;
    BARRIER();
    if (!SET_ENV(owner, env_key, (u32)state)) {
        FREE(state);
        return 0;
    }
    /* Keep a successfully published allocation alive even if lookup fails. */
    return shared() == state ? state : 0;
}
static u32 crc32(const u8 *p,u32 n){u32 c=~0u,i,j;for(i=0;i<n;i++){c^=p[i];for(j=0;j<8;j++)c=(c>>1)^((0u-(c&1))&0xedb88320u);}return ~c;}
static void label(Host *h,const u16 *s){u32 id=TEXT(s,0,65535);TITLE(h->gui,id);}
static void api_title(void *ctx,const u16 *s){label(ctx,s);}
static void api_timer(void *ctx,u32 ms){Host *h=ctx;h->due=ms>=25 && ms<=60000?ms:0;}
#ifdef CODEX_BT_OWNER
static int api_bt_probe(void *ctx,u32 native_service){Host *h=ctx;return bt_owner_probe(&h->shared->bluetooth,native_service);}
static int api_bt_snapshot(void *ctx,u32 *out){Host *h=ctx;return bt_owner_snapshot(&h->shared->bluetooth,out);}
static void api_bt_cancel(void *ctx){Host *h=ctx;bt_owner_cancel(&h->shared->bluetooth);}
#endif
static int module(Host *h,u32 event,void *data){
 Shared *s=h->shared;u32 p=(u32)(bank(s,s->active)+32)+s->entry[s->active];
 return ((RamEntry)p)(&h->api,s->state,event,data);
}
/* All verification precedes relocation. The previous committed bank is
 * untouched until the candidate has passed all checks and cache maintenance. */
__attribute__((noinline)) static u32 commit(Shared *s){
 u8 *p=bank(s,s->staging),*image=p+32;u32 *h=(u32*)p,*r,n,i,off,v,previous=0,mode;
 if(!s->uploading || s->received!=s->total)return BAD_STATE;
 if(crc32(p,s->total)!=s->expected_crc)return BAD_CRC;
 if(s->total<32 || h[0]!=MAGIC || h[1]!=1 || !h[2] || h[2]>MAX_IMAGE || (h[2]&3) || !(h[3]&1) || h[3]>=h[2] || h[4]>512 || h[5]>MAX_STATE || !h[6] || h[7] || s->total!=32+h[2]+4*h[4])return BAD_PACKAGE;
 n=h[4];r=(u32*)(image+h[2]);
 for(i=0;i<n;i++){
  off=r[i];if((off&3) || off>h[2]-4 || (i && off<=previous))return BAD_PACKAGE;
  v=*(u32*)(image+off);if(v>=h[2])return BAD_PACKAGE;previous=off;
 }
 mode=ram_cpu_mode();if(mode!=0x1f && mode!=0x13)return UNPRIVILEGED;
 for(i=0;i<n;i++)*(u32*)(image+r[i])+=(u32)image;
 CACHE_CLEAN((u32)image,(u32)image+h[2]-1);CACHE_DRAIN();
 CACHE_INVALIDATE((u32)image,(u32)image+h[2]-1);CACHE_DRAIN();
 s->entry[s->staging]=h[3];s->state_size[s->staging]=h[5];s->tags[s->staging]=h[6];s->image_size[s->staging]=h[2];
 s->active=s->staging;s->valid=1;s->uploading=0;s->tag=h[6];s->mode=READY;return OK;
}
static void stopped(Host *h){h->shared->mode=READY;h->due=0;label(h,
#ifdef CODEX_LOCAL_APP
 L"Call ended"
#else
 L"RAM app stopped"
#endif
 );}
static void stop(Host *h){
 Shared *s=h->shared;if(s->mode==RUNNING){s->mode=STOPPING;h->due=0;if(module(h,RAM_STOP,0)==0)stopped(h);else label(h,L"Stopping RAM app");}
}
#ifdef CODEX_LOCAL_APP
#include "local_app.h"
#endif
__attribute__((noinline)) static void service(Host *h){
 Shared *s=h->shared;u32 i,res=BAD_STATE,val=0;
 if(s->flag!=1)return;
#ifdef CODEX_LOCAL_APP
 /* Drain the local tone BEFORE creating any Bluetooth/audio worker. This
  * stays on MMI ticks; AT only queues requests and never calls audio/FS. */
 if(s->open && !h->exiting && s->request_sid==s->sid && s->op==5 && s->mode==READY && s->tag==LOCAL_SCREEN_TAG){
  int ready=local_ring_stop(&h->ring);
  if(!ready)return;
  if(ready<0){s->result=MODULE_FAILED;s->error=MODULE_FAILED;s->value=0;s->flag=3;return;}
  ready=local_prime_ready(&h->prime);
  if(!ready)return;
  if(ready<0){s->result=MODULE_FAILED;s->error=MODULE_FAILED;s->value=0;s->flag=3;label(h,L"Microphone unavailable");return;}
 }
#endif
 s->flag=2;BARRIER();
 if(!s->open || s->request_sid!=s->sid)goto done;
 if(s->op==2){
  if(s->mode==RUNNING || s->mode==STOPPING)goto done;
  if(s->a<32 || s->a>MAX_PACKAGE){res=BAD_RANGE;goto done;}
  s->staging=s->valid?1-s->active:0;s->total=s->a;s->received=0;s->expected_crc=s->b;s->uploading=1;res=OK;
  label(h,L"Receiving RAM app");
 }else if(s->op==3){
  if(s->mode==RUNNING || s->mode==STOPPING || !s->uploading)goto done;
  if(s->a!=s->received || s->count>s->total-s->received){res=BAD_RANGE;goto done;}
  for(i=0;i<s->count;i++)bank(s,s->staging)[s->a+i]=s->bytes[i];
  s->received+=s->count;val=s->received;res=OK;
 }else if(s->op==4){
  if(s->mode==RUNNING || s->mode==STOPPING)goto done;
  res=commit(s);val=s->tag;label(h,res==OK?L"RAM app ready":res==UNPRIVILEGED?L"RAM cache unavailable":L"RAM package rejected");
 }else if(s->op==5){
  if(s->mode==RUNNING || s->mode==STOPPING || !s->valid || s->uploading)goto done;
  for(i=0;i<MAX_STATE;i++)s->state[i]=0;
  s->mode=RUNNING;h->due=0;
  if(module(h,RAM_START,0)<0){stop(h);res=MODULE_FAILED;}else res=OK;
  val=s->tag;
 }else if(s->op==8){
  if(s->mode!=RUNNING || !s->valid)goto done;
  s->message.request_size=s->count;
  s->message.response_size=0;
  for(i=0;i<s->count;i++)s->message.request[i]=s->bytes[i];
  if(module(h,RAM_MESSAGE,&s->message)<0 || s->message.response_size>128){res=MODULE_FAILED;s->message.response_size=0;}
  else {res=OK;val=s->message.response_size;}
 }else if(s->op==6){
  if(s->mode==RUNNING)stop(h);
  if(s->mode!=STOPPING)s->uploading=0;
  res=OK;val=s->mode;
 }
 done:s->error=res;s->result=res;s->value=val;BARRIER();s->flag=3;BARRIER();
}
static void tick(u16,void*);
static void on_close(Book *book){
 Host *h=(Host*)book;if(h->closing)return;h->closing=1;
#ifdef CODEX_LOCAL_APP
 (void)local_prime_cancel(&h->prime);
 local_ring_force_stop(&h->ring);
#endif
 if(h->shared){h->shared->open=0;stop(h);h->shared->uploading=0;}
#ifdef CODEX_BT_OWNER
 if(h->shared)bt_owner_cancel(&h->shared->bluetooth);
#endif
 if(h->timer){KILL(&h->timer);h->timer=0;}
 if(h->gui){GUI_FREE(h->gui);h->gui=0;}
}
static void request_exit(Book *book){
 Host *h=(Host*)book;h->exiting=1;
 if(h->shared){h->shared->open=0;stop(h);if(h->shared->mode==STOPPING)return;}
#ifdef CODEX_LOCAL_APP
 int prime_done=local_prime_cancel(&h->prime);
 if(local_ring_stop(&h->ring)<=0 || !prime_done)return;
#endif
 CLOSE_BOOK(book);
}
static void end_key(Book *book,void *gui){(void)gui;request_exit(book);}
static int end_event(void *data,Book *book){(void)data;request_exit(book);return 1;}
static int is_ours(Book *book){return book->close==on_close;}
static void tick(u16 timer,void *data){
 Host *h=data;Shared *s=h->shared;(void)timer;h->timer=0;if(h->closing)return;
#ifdef CODEX_LOCAL_APP
 local_prime_tick(&h->prime);
 if(!h->exiting && s->mode==4 && !s->error)local_prepare(h);
 if(!h->exiting && !h->ring.stopping)local_ring_tick(&h->ring);
 if(s->error && h->ring.stopping)(void)local_ring_stop(&h->ring);
#endif
 service(h);
 if((s->mode==RUNNING || s->mode==STOPPING) && h->due){
  if(h->due<=25){
   int result;h->due=0;result=module(h,RAM_TICK,0);
   if(s->mode==STOPPING && result==0)stopped(h);
  }else h->due-=25;
 }
 if(h->exiting && s->mode!=STOPPING){
#ifdef CODEX_LOCAL_APP
  if(local_ring_stop(&h->ring)<=0 || !local_prime_cancel(&h->prime))goto again;
#endif
  CLOSE_BOOK(&h->book);return;
 }
#ifdef CODEX_LOCAL_APP
 again:
#endif
 h->timer=TIMER(25,tick,h);
 if(!h->timer){s->open=0;stop(h);label(h,L"RAM timer unavailable");}
}
static int forward_audio(u32 event,void *data,Book *book){
 Host *h=(Host*)book;Shared *s=h->shared;
#ifdef CODEX_LOCAL_APP
 if(local_prime_event(&h->prime,event,data))return 1;
#endif
 if(s && (s->mode==RUNNING || s->mode==STOPPING)){
  int r=module(h,event,data);if(s->mode==STOPPING && r==0){stopped(h);if(h->exiting)CLOSE_BOOK(book);}
 }
 return 1;
}
static int acquired_event(void *data,Book *book){return forward_audio(0x37b3,data,book);}
static int stopped_event(void *data,Book *book){return forward_audio(0x37b0,data,book);}
static int raw_event(void *data,Book *book){return forward_audio(data?*(u16*)data:0,data,book);}
static int enter(void *data,Book *book){
 Host *h=(Host*)book;Shared *s;(void)data;
 h->gui=LIST(book,0);if(!h->gui){CLOSE_BOOK(book);return 1;}
 LIST_COUNT(h->gui,0);KEY(h->gui,0xfc0,end_key);KEY(h->gui,0xfaf,end_key);
 label(h,L"Codex RAM loader");SHOW(h->gui);
 s=create_shared();h->shared=s;if(!s){label(h,L"RAM allocation failed");return 1;}
 if(s->mode==RUNNING || s->mode==STOPPING || s->sid>=65535){label(h,L"RAM session unavailable");return 1;}
 s->sid++;s->flag=0;s->seq=0;s->open=1;s->uploading=0;s->error=0;
 h->api.version=2;h->api.session=s->sid;h->api.context=h;h->api.title=api_title;h->api.timer=api_timer;
#ifdef CODEX_BT_OWNER
 h->api.version=3;h->api.bt_probe=api_bt_probe;h->api.bt_snapshot=api_bt_snapshot;h->api.bt_cancel=api_bt_cancel;
#endif
#ifdef CODEX_LOCAL_APP
 /* A completed pinned screen survives Back. After power-off it is read
  * locally once along with its providers, never downloaded from the Mac. */
 if(!s->valid || s->tag!=LOCAL_SCREEN_TAG){s->mode=4;h->local_step=0;}
 label(h,L"Calling Codex");local_ring_begin(&h->ring);
#else
 label(h,s->valid?L"RAM app ready":L"Waiting for Mac app");
#endif
 h->timer=TIMER(25,tick,h);
 if(!h->timer){s->open=0;label(h,L"RAM timer unavailable");}
 return 1;
}
static const Event base_events[]={{0x37b3,acquired_event},{0x37ac,raw_event},{0x37b0,stopped_event},{0x37ab,raw_event},{0x7b2,end_event},{17,end_event},{0,0}};
static const Event main_events[]={{5,enter},{0,0}};
static const Page base_page={"CodexRAMBase",0,base_events};
static const Page main_page={"CodexRAMMain",0,main_events};
__attribute__((section(".text.host_entry")))
int conversation_entry(void *menu){
 Host *h;Book *existing;u32 i;u8 *p=menu;
 if(!p)return 0;
 if(p[10]==2){p[20]=1;return 0;}if(p[10]!=0)return 0;
 existing=FIND_BOOK(is_ours);if(existing){FOCUS(existing,0);return 0;}
 h=ALLOC(sizeof(*h),1,5);if(!h)return 0;for(i=0;i<sizeof(*h);i++)((u8*)h)[i]=0;
 if(!CREATE_BOOK(&h->book,on_close,&base_page,"CodexRAM",-1,0)){FREE(h);return 0;}
 GOTO(&h->book,&main_page);return 0;
}
#include "transport.h"
