/* Offline candidate: asynchronous native AUC start/stop dispatcher.
 * It cannot be deployed until HFP close is interlocked with DSP/route cleanup.
 */
#include "dsp_bridge_session.h"
#define F(a,t) ((t)(a))
#define CURRENT F(0x4418fdf0,u32(*)(void))
#define ALLOC F(0x4418fcdc,void*(*)(u32,u32))
#define SEND F(0x4418fce8,void(*)(void**,u32))
#define RECEIVE F(0x4418fcf8,void*(*)(const u32*))
#define WAIT F(0x44ca5df9,void*(*)(u32,const u32*))
#define SENDER F(0x4418fd38,u32(*)(void**))
#define FREE F(0x4418fd08,void(*)(void**))
#define CREATE F(0x4418fdd4,u32(*)(u32,const char*,void(*)(void),u32,u8,u32,u32,void*,u16,u32))
#define START F(0x4418fff4,void(*)(u32))
#define SLOT (*(volatile u32*)0x4c04a748)
#define ORIGINAL 0x448fc949u
#define BARRIER() __asm__ volatile("" ::: "memory")
enum { INIT=0x43445810, CONTROL=0x43534c11 };
typedef struct {u32 id;DspBridgeSession*session;} Init;
static int firmware_matches(void){
 return *(volatile u32*)0x448fc948==0xb081b5f0 &&
   *(volatile u32*)0x44c03edc==0x3c76 && *(volatile u32*)0x448ff53c==0x3cae;
}
static void pin(DspBridgeSession*s,u32 error){s->error=error;s->phase=DBS_PINNED;}
static u32 observe(const u8*event,DspBridgeSession*s){
 AucDispatchOwner*o=&s->audio;u32 caller=CURRENT();
 o->calls++;o->callback_pid=caller;o->last_type=event[0];o->last_value=event[1];
 /* Preserve the stock handler. The explicit request reasserts accessory=0;
  * its event0/event1 paths are no-ops while the guarded flag is already 0. */
 u32 result=F(ORIGINAL,u32(*)(const u8*))(event);
 if(o->active && caller==o->bluetooth_pid && SLOT==((u32)o->trampoline|1) &&
    event[0]==1 && !event[1] && !s->seen && s->pending &&
    !*(volatile u8*)0x4c04a738 && !*(volatile u8*)0x4c0495db){
  s->seen=1;o->auc_calls++;
  s->callback_result=(u32)(s->pending==DBS_START?
     dsp_lease_start(o,&s->lease):dsp_lease_stop(o,&s->lease));
  o->sampled=1;
 }
 return result;
}
static void prepare(DspBridgeSession*s){
 AucDispatchOwner*o=&s->audio;
 o->trampoline[0]=0x4b024901;o->trampoline[1]=0x46c04718;
 o->trampoline[2]=(u32)s;o->trampoline[3]=(u32)observe;
 F(0x441419ec,void(*)(u32,u32))((u32)o->trampoline,(u32)o->trampoline+15);
 F(0x441419e0,void(*)(void))();
 F(0x44141a1c,void(*)(u32,u32))((u32)o->trampoline,(u32)o->trampoline+15);
 F(0x441419e0,void(*)(void))();o->prepared=1;
}
static int issue(DspBridgeSession*s,u32 action){
 AucDispatchOwner*o=&s->audio;
 if(s->pending || o->active || !firmware_matches() || SLOT!=ORIGINAL ||
    *(volatile u32*)0x4c04a74c!=0x448fca95u ||
    *(volatile u8*)0x4c04a738 || *(volatile u8*)0x4c0495db ||
    s->generation>=65535){pin(s,1);return -1;}
 u8*request=ALLOC(16,0x3c76);
 if(!request){pin(s,2);return -1;}
 s->tag=0x435a0000u|++s->generation;
 for(u32 i=4;i<16;i++)request[i]=0;
 ((u32*)request)[1]=s->tag;request[10]=13;request[12]=1;
 o->calls=0;o->auc_calls=0;o->sampled=0;
 s->seen=0;s->callback_result=~0u;s->pending=action;s->ack_ticks=0;
 s->phase=action==DBS_START?DBS_STARTING:DBS_STOPPING;
 o->active=1;o->busy=1;BARRIER();SLOT=(u32)o->trampoline|1;BARRIER();
 SEND((void**)&request,o->bluetooth_pid);return 0;
}
static void request_stop(DspBridgeSession*s){
 s->stop_requested=1;s->audio.cancel=1;
 if(s->phase==DBS_READY){s->phase=DBS_DONE;s->audio.busy=0;}
 else if(s->phase==DBS_RUNNING)issue(s,DBS_STOP);
 /* A pending native request owns the trampoline until its matching ACK.
  * In particular, cancellation must not erase an executing callback. */
}
static void acknowledge(DspBridgeSession*s,const u8*reply){
 AucDispatchOwner*o=&s->audio;u32 action=s->pending;
 if(!action || ((const u32*)reply)[1]!=s->tag){s->ignored++;return;}
 if(SLOT!=((u32)o->trampoline|1)){pin(s,3);return;}
 SLOT=ORIGINAL;BARRIER();o->active=0;s->pending=0;
 if(reply[8])s->error=4;
 if(s->lease.phase==DSP_LEASE_PINNED){pin(s,5);return;}
 if(action==DBS_STOP && s->seen && s->callback_result==2 && !reply[8] &&
    s->lease.phase==DSP_LEASE_WAIT_PATH && o->sample[0]==16 && o->sample[2]==1 &&
    o->monitor_dirty==1 && o->monitor_writes==74 && o->port.sends==4 && !o->port.uncertain){
  if(++s->deferrals>3){pin(s,10);return;}
  s->phase=DBS_WAIT_PATH;s->defer_stable=0;return;
 }
 if(action==DBS_START && s->seen && s->lease.phase==DSP_LEASE_ACTIVE){
  s->phase=DBS_RUNNING;s->idle_ticks=0;
  if(reply[8] || s->stop_requested)request_stop(s);
 }else if(s->lease.phase==DSP_LEASE_DONE ||
          (action==DBS_START && !s->seen && s->lease.phase==DSP_LEASE_IDLE &&
           !o->monitor_dirty && !o->port.sends && !o->monitor_writes)){
  s->phase=DBS_DONE;o->busy=0;
  if(!s->seen && !s->error)s->error=6;
 }else pin(s,7);
}
int dsp_session_create(DspBridgeSession*s){
 if(!s || s->phase || s->audio.pid || !firmware_matches())return -1;
 s->controller_pid=CURRENT();s->audio.controller_pid=s->controller_pid;
 s->audio.bluetooth_pid=*(volatile u32*)0x4c0ba0bc;
 if(!s->audio.bluetooth_pid || s->audio.bluetooth_pid==~0u)return -1;
 Init*initial=ALLOC(sizeof(*initial),INIT);if(!initial)return -1;
 initial->session=s;prepare(s);
 u32 pid=CREATE(0,"CodexDspSession",dsp_session_entry,16384,30,0,0,0,0,0);
 if(!pid || pid==~0u || pid==0x20001u){FREE((void**)&initial);return -1;}
 s->audio.pid=pid;BARRIER();START(pid);SEND((void**)&initial,pid);return 0;
}
int dsp_session_request(DspBridgeSession*s,u32 action){
 if(!s || !s->audio.pid || CURRENT()!=s->controller_pid || action<1 || action>4)return -1;
 if(s->rearm_pending)return -1;
 if(action==DBS_REARM && (!dsp_session_releasable(s) || s->generation>=65535 ||
    SLOT!=ORIGINAL || *(volatile u8*)0x4c0495c2))return -1;
 if(action==DBS_START && (s->phase!=DBS_READY || s->audio.busy))return -1;
 if(action==DBS_STOP && s->stop_requested)return 0;
 if(action==DBS_KEEPALIVE && s->phase!=DBS_RUNNING)return -1;
 u32*message=ALLOC(8,CONTROL);if(!message)return -1;
 message[1]=action;
 if(action==DBS_START)s->audio.busy=1;
 if(action==DBS_STOP){s->stop_requested=1;s->audio.cancel=1;}
 if(action==DBS_REARM)s->rearm_pending=1;
 SEND((void**)&message,s->audio.pid);return 0;
}
static void rearm(DspBridgeSession*s){
 /* Only this persistent process resets its state, after terminal proof. The
  * request generation is deliberately retained to reject old native ACKs. */
 if(!s->rearm_pending || !dsp_session_releasable(s) || SLOT!=ORIGINAL ||
    *(volatile u8*)0x4c0495c2 || s->audio.bluetooth_pid!=*(volatile u32*)0x4c0ba0bc){
  s->rearm_pending=0;pin(s,9);return;
 }
 u32 pid=s->audio.pid,controller=s->controller_pid,auc=s->audio.bluetooth_pid;
 for(u32 i=0;i<sizeof(s->audio);i++)((u8*)&s->audio)[i]=0;
 for(u32 i=0;i<sizeof(s->lease);i++)((u8*)&s->lease)[i]=0;
 s->audio.pid=pid;s->audio.controller_pid=controller;s->audio.bluetooth_pid=auc;
 s->error=0;s->stop_requested=0;s->tag=0;s->seen=0;s->callback_result=0;
 s->ack_ticks=0;s->idle_ticks=0;s->rearm_pending=0;
 s->defer_ticks=0;s->defer_stable=0;s->deferrals=0;
 prepare(s);BARRIER();s->phase=DBS_READY;
}
void dsp_session_main(void){
 static const u32 first[]={1,INIT},all[]={0};
 void*signal=RECEIVE(first);DspBridgeSession*s=((Init*)signal)->session;
 u32 source=SENDER(&signal);FREE(&signal);
 if(!s || source!=s->controller_pid || CURRENT()!=s->audio.pid)return;
 s->phase=DBS_READY;
 for(;;){
  signal=WAIT(100,all);
  if(!signal){
   if(s->phase==DBS_WAIT_PATH){
    /* No DSP work while another native path exists. A completed, explicit
     * no-write refusal is distinct from a lost ACK or partial transaction. */
    if(++s->defer_ticks>=300){pin(s,10);continue;}
    if(*(volatile u8*)0x4c0495c2==1)s->defer_stable++;else s->defer_stable=0;
    if(s->defer_stable>=3)issue(s,DBS_STOP);
   }else if(s->pending && ++s->ack_ticks==300){s->stop_requested=1;s->audio.cancel=1;pin(s,8);}
   else if(s->phase==DBS_RUNNING && ++s->idle_ticks>=30)request_stop(s);
   continue;
  }
  source=SENDER(&signal);u32 id=*(u32*)signal;
  if(source==s->controller_pid && id==CONTROL){
   u32 action=((u32*)signal)[1];
   if(action==DBS_START && s->phase==DBS_READY){
    if(s->stop_requested){s->phase=DBS_DONE;s->audio.busy=0;}
    else issue(s,DBS_START);
   }else if(action==DBS_STOP)request_stop(s);
   else if(action==DBS_KEEPALIVE && s->phase==DBS_RUNNING)s->idle_ticks=0;
   else if(action==DBS_REARM)rearm(s);
   else s->ignored++;
  }else if(source==s->audio.bluetooth_pid && id==0x3cae)acknowledge(s,signal);
  else s->ignored++;
  FREE(&signal);
 }
}
