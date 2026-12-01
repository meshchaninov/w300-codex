/* Observe one existing AUC configuration callback in its own process.
 * Reassert only AccessoryType=0 when it is already 0 and BT route is off.
 * The default observer adds no hardware writes. CODEX_DSP_READ additionally
 * performs a bounded read-window transaction and restores the temporary gate.
 * CODEX_DSP_SAME_VALUE is a distinct single-use, guarded same-value write.
 * DSP pause variants4/5 temporarily patch PCM program code; variant5 also
 * probes two PCM slot registers with explicit restoration. No flash writes. */
#include "auc_dispatch_owner.h"
#define F(a,t) ((t)(a))
#define ALLOC F(0x4418fcdc,void*(*)(u32,u32))
#define RECEIVE F(0x4418fcf8,void*(*)(const u32*))
#define SEND F(0x4418fce8,void(*)(void**,u32))
#define SENDER F(0x4418fd38,u32(*)(void**))
#define FREE F(0x4418fd08,void(*)(void**))
#define CURRENT F(0x4418fdf0,u32(*)(void))
#define CREATE F(0x4418fdd4,u32(*)(u32,const char*,void(*)(void),u32,u8,u32,u32,void*,u16,u32))
#define START F(0x4418fff4,void(*)(u32))
#define SLOT (*(volatile u32*)0x4c04a748)
#define ORIGINAL 0x448fc949u
#define BARRIER() __asm__ volatile("" ::: "memory")
enum {INIT=0x43445810,READ=0x43445811,CANCEL=0x43445812,PING=0x43445813};
typedef struct {u32 id;AucDispatchOwner *owner;} Init;
static int matches(void){return *(volatile u32*)0x448fc948==0xb081b5f0 &&
 *(volatile u32*)0x44c03edc==0x3c76 && *(volatile u32*)0x448ff53c==0x3cae;}
static int send(AucDispatchOwner *o,u32 id,u32 index){void *s=ALLOC(8,id);if(!s)return -1;((u32*)s)[1]=index;SEND(&s,o->pid);return 0;}
#ifdef CODEX_DSP_READ
#ifdef CODEX_DSP_PAUSE
#include "dsp_pcm_pause.h"
#elif defined(CODEX_DSP_SAME_VALUE)
#include "dsp_same_value.h"
#elif defined(CODEX_DSP_BLOCK)
#include "dsp_block_read.h"
#else
#include "dsp_read_targets.h"
/* Exact read-window ABI from44ce27a4, one32-bit transaction only.
 * Version4 temporarily sets the same bit2 used by native DSP loader44a3234c.
 * Preserve every other bit and restore our bit on every bounded exit. */
static void dsp_read(AucDispatchOwner *o){
 volatile u32 *control=(volatile u32*)0xfa040024;
 volatile u32 *address=(volatile u32*)0xfa040028;
 volatile u16 *gate=(volatile u16*)0xf9090014;
 u32 word=o->sample[7],valid=0;
 for(u32 i=0;i<DSP_READ_TARGET_COUNT;i++)if(word==dsp_read_targets[i])valid=1;
 if(!valid){o->sample[0]=4;return;}
 u32 initial_gate=*gate,before,after,polls=0;
 for(u32 i=0;i<8;i++)o->sample[i]=0;
 o->sample[4]=*(volatile u8*)0x4c023834;
 o->sample[5]=initial_gate;o->sample[7]=word;
 if(!(initial_gate&4)){*gate=(u16)(*gate|4);BARRIER();}
 before=*control;after=before;o->sample[1]=before;
 if(before){o->sample[0]=1;goto restore_gate;}
 *address=word;BARRIER();*control=2;BARRIER();
 for(polls=0;polls<2048;polls++){after=*control;if(!after)break;}
 o->sample[2]=after;o->sample[6]=polls;
 if(after){o->sample[0]=3;goto restore_gate;}
 /* The native reader never reads back the address register. Its read value
  * is not established to echo the request (v1 live check did not match).
  * Leave its latch as the stock reader does; don't infer ownership from it. */
 o->sample[3]=*(volatile u32*)0xfa04002c;
restore_gate:
 if(!(initial_gate&4)){*gate=(u16)(*gate&~4u);BARRIER();}
 o->sample[5]|=(u32)*gate<<16;
}
#endif
#endif
static u32 observe(const u8 *event,AucDispatchOwner *o){
 u32 caller=CURRENT(),r;
 o->calls++;o->callback_pid=caller;o->last_type=event[0];o->last_value=event[1];
 /* Always preserve native policy, including foreign callers/events. */
 r=F(ORIGINAL,u32(*)(const u8*))(event);
 if(o->active && o->busy && !o->cancel && caller==o->bluetooth_pid &&
    SLOT==((u32)o->trampoline|1) && event[0]==1 && event[1]==0 &&
    !*(volatile u8*)0x4c04a738 && !*(volatile u8*)0x4c0495db){
  o->auc_calls++;
#ifdef CODEX_DSP_READ
  dsp_read(o);
#else
  /* Read-only recipe/cache snapshot, explicitly not physical readback. */
  o->sample[0]=*(volatile u8*)0x4c0495c2;
  o->sample[1]=*(volatile u8*)0x4c048aad|((u32)*(volatile u8*)0x4c048ab0<<8);
  for(u32 i=0;i<6;i++)o->sample[2+i]=((volatile u32*)0x4c04a670)[i];
#endif
  o->sampled=1;
 }
 return r;
}
static void prepare(AucDispatchOwner*o){
 /* Thumb: ldr r1,[pc,#4]; ldr r3,[pc,#8]; bx r3; nop; owner; callback. */
 o->trampoline[0]=0x4b024901;o->trampoline[1]=0x46c04718;
 o->trampoline[2]=(u32)o;o->trampoline[3]=(u32)observe;
 F(0x441419ec,void(*)(u32,u32))((u32)o->trampoline,(u32)o->trampoline+15);
 F(0x441419e0,void(*)(void))();
 F(0x44141a1c,void(*)(u32,u32))((u32)o->trampoline,(u32)o->trampoline+15);
 F(0x441419e0,void(*)(void))();o->prepared=1;
}
static int restore(AucDispatchOwner*o){
 if(!o->active)return 0;
 if(SLOT!=((u32)o->trampoline|1)){o->error=2;return -1;}
 SLOT=ORIGINAL;BARRIER();o->active=0;return 0;
}
static u32 guard(void){
 u32 r=(SLOT!=ORIGINAL) | ((*(volatile u32*)0x4c04a74c!=0x448fca95u)<<1) |
       ((*(volatile u8*)0x4c04a738!=0)<<2) | ((*(volatile u8*)0x4c0495db!=0)<<3);
#ifndef CODEX_DSP_READ
 r|=(*(volatile u8*)0x4c0495c2!=0)<<4;
#endif
 /* Native448fc948 events0/1,value0 do not touch open paths when BTroute=0.
  * DSP reads need an awake audio core; the idle-only observer keeps its guard. */
 return r;
}
int bt_radio_probe(AucDispatchOwner *o,u32 read){
 Init *s;u32 pid;
#ifdef CODEX_DSP_READ
 if(read>DSP_READ_TARGET_COUNT)return -1;
#else
 if(read>1)return -1;
#endif
 if(!o || o->busy || o->active || o->generation>=65535 || !matches())return -1;
 if(!o->pid){
  o->bluetooth_pid=*(volatile u32*)0x4c0ba0bc;
  if(!o->bluetooth_pid || o->bluetooth_pid==~0u)return -1;
  o->controller_pid=CURRENT();s=ALLOC(sizeof(*s),INIT);if(!s)return -1;s->owner=o;
  prepare(o);
  pid=CREATE(0,"CodexAucObserve",bt_radio_entry,16384,30,0,0,0,0,0);
  /* Original CREATE44182310 returns0x20001 on error, not only0/~0.
   * Passing that sentinel to START can trigger another kernel error. */
  if(!pid || pid==~0u || pid==0x20001u){FREE((void**)&s);return -1;}
  o->pid=pid;BARRIER();START(pid);SEND((void**)&s,pid);
 }
 if(CURRENT()!=o->controller_pid)return -1;
 o->generation++;o->busy=1;o->cancel=0;BARRIER();
 if(send(o,read?READ:PING,read)){o->busy=0;return -1;}return 0;
}
void bt_radio_cancel(AucDispatchOwner *o){
 if(!o || !o->pid || !o->busy || o->cancel)return;
 o->cancel=1;BARRIER();(void)send(o,CANCEL,0);
}
int bt_radio_snapshot(AucDispatchOwner *o,u32 *out){
 u32 before,i;if(!o || !out)return -1;before=o->sequence;BARRIER();if(before&1)return -1;
 for(i=0;i<26;i++)out[i]=o->snapshot[i];
 BARRIER();if(before!=o->sequence)return -1;
 out[6]=o->busy;out[7]=o->cancel;return 0;
}
void bt_radio_main(void){
 static const u32 first[]={1,INIT},all[]={0};
 void *s=RECEIVE(first);AucDispatchOwner *o=((Init*)s)->owner;
 u32 v[26],i,source,id,pending=0;FREE(&s);
 for(i=0;i<26;i++)v[i]=0;
 for(;;){
  s=RECEIVE(all);source=SENDER(&s);id=*(u32*)s;
  if(source==o->controller_pid && o->busy && !pending && (id==PING || id==READ)){
   for(i=0;i<26;i++)v[i]=0;
   o->calls=0;o->auc_calls=0;o->sampled=0;o->error=0;
   o->last_type=0;o->last_value=0;o->callback_pid=0;
   for(i=0;i<8;i++)o->sample[i]=0;
#ifdef CODEX_DSP_BLOCK
   o->block_count=0;o->block_index=0;o->block_generation=0;
#endif
   v[1]=0x43590000u|o->generation;
   if(id==PING || o->cancel){v[4]=2;o->busy=0;}
#ifdef CODEX_DSP_READ
   else if(!((u32*)s)[1] || ((u32*)s)[1]>DSP_READ_TARGET_COUNT){v[2]=4;o->busy=0;}
#endif
   else if((v[3]=guard())){v[2]=1;o->busy=0;}
   else{
#ifdef CODEX_DSP_READ
#ifdef CODEX_DSP_BLOCK
    o->sample[7]=((u32*)s)[1];
#else
    o->sample[7]=dsp_read_targets[((u32*)s)[1]-1];
#endif
#endif
    u8 *req=ALLOC(16,0x3c76);
    if(!req){v[2]=3;o->busy=0;}
    else{
     for(i=4;i<16;i++)req[i]=0;
     ((u32*)req)[1]=v[1];req[10]=13;req[12]=1;
     o->calls=0;o->auc_calls=0;o->sampled=0;o->error=0;
     o->active=1;BARRIER();SLOT=(u32)o->trampoline|1;BARRIER();
     pending=1;v[0]=1;SEND((void**)&req,o->bluetooth_pid);
    }
   }
  }else if(source==o->bluetooth_pid && id==0x3cae && pending && ((u32*)s)[1]==v[1]){
   v[2]=((u8*)s)[8];pending=0;
   if(restore(o))v[2]=2;
   v[0]=o->active?2:0;v[4]=o->cancel?3:1;o->busy=o->active;
  }else if(source==o->controller_pid && id==CANCEL){
   if(restore(o))v[2]=2;
  }else v[5]++;
  FREE(&s);
  v[8]=o->active;v[9]=o->error;v[10]=o->calls;v[11]=o->auc_calls;
  v[12]=o->last_type;v[13]=o->last_value;v[14]=o->callback_pid;v[15]=o->sampled;
  for(i=0;i<8;i++)v[16+i]=o->sample[i];
  v[24]=SLOT;v[25]=o->bluetooth_pid;
  o->sequence++;BARRIER();for(i=0;i<26;i++)o->snapshot[i]=v[i];BARRIER();o->sequence++;
 }
}
