/* Isolate resident worker creation. Never submit DSP START/KEEPALIVE or AUC. */
#include "dsp_bridge_session.h"
#include "resident_provider.h"
#include "firmware.h"
#include "provider_spec.h"
#include "creation_probe_identity.h"
#define CURRENT FN(0x4418fdf0,u32(*)(void))
#define BID FN(0x4418fe28,u32(*)(u32))
#define GET FN(0x44149d27,u32(*)(u32,const char*))
#define SET FN(0x44149d3b,u32(*)(u32,const char*,u32))
typedef struct {u32 magic,size,ui;int(*request)(DspBridgeSession*,u32);DspBridgeSession dsp;} Saved;
typedef struct {Saved*saved;u32 error,stopping;} State;
static int idle(const DspBridgeSession*d){
 return !d->pending && !d->audio.active && !d->audio.monitor_writes &&
  !d->audio.monitor_dirty && !d->audio.port.sends && !d->audio.port.uncertain &&
  !d->lease.owner && !d->lease.phase;
}
static Saved*create(u32*error){
 *error=1;
 if(*(volatile u8*)0x4c0495c2 || *(volatile u32*)0x4c04a748!=0x448fc949)return 0;
 ResidentProvider*p=resident_provider_find(&provider_spec);if(!p)return 0;
 u32 pid=CURRENT(),bid=BID(pid);if(!pid || !bid || bid==~0u)return 0;
 u32 existing=GET(bid,CREATION_PROBE_KEY);
 if(existing){
  if(existing<0x4c000000 || existing>0x4e000000-sizeof(Saved) || (existing&3))return 0;
  Saved*s=(Saved*)existing;
  if(s->magic!=0x44535049 || s->size!=sizeof(*s) || s->ui!=pid ||
   (u32)s->request!=p->code+DSP_EXPORT_REQUEST || !idle(&s->dsp) ||
   (s->dsp.phase!=DBS_READY && s->dsp.phase!=DBS_DONE))return 0;
  *error=0;return s;
 }
 Saved*s=ALLOC(sizeof(*s),1,5);if(!s){*error=2;return 0;}
 if((u32)s<0x4c000000 || (u32)s>0x4e000000-sizeof(*s) || ((u32)s&3)){FREE(s);return 0;}
 for(u32 i=0;i<sizeof(*s);i++)((u8*)s)[i]=0;
 s->magic=0x44535049;s->size=sizeof(*s);s->ui=pid;
 s->request=(int(*)(DspBridgeSession*,u32))(p->code+DSP_EXPORT_REQUEST);
 (void)SET(bid,CREATION_PROBE_KEY,(u32)s);
 if(GET(bid,CREATION_PROBE_KEY)!=(u32)s){*error=3;return 0;}
 if(((int(*)(DspBridgeSession*))(p->code+DSP_EXPORT_CREATE))(&s->dsp)){*error=4;return s;}
 *error=0;return s;
}
int module_entry(const RamApi*a,void*state,u32 event,void*data){
 State*s=state;if(!a || a->version<3 || !a->title || !a->timer || !s)return -1;
 if(event==RAM_START){
  s->saved=create(&s->error);a->title(a->context,s->error?L"DSP init refused":L"Checking DSP worker");
  if(s->error)return -1;
  a->timer(a->context,250);
 }else if(event==RAM_STOP){
  s->stopping=1;
  if(s->saved && s->saved->dsp.phase==DBS_READY && !s->saved->dsp.stop_requested)
   if(s->saved->request(&s->saved->dsp,DBS_STOP))s->error=5;
  if(s->saved && s->saved->dsp.audio.pid && s->saved->dsp.phase!=DBS_DONE){a->timer(a->context,250);return 1;}
 }else if(event==RAM_TICK){
  if(s->saved && s->saved->dsp.phase==DBS_READY)a->title(a->context,L"DSP worker ready");
  if(s->stopping && s->saved && s->saved->dsp.phase==DBS_READY && !s->saved->dsp.stop_requested)
   if(s->saved->request(&s->saved->dsp,DBS_STOP))s->error=5;
  if(s->saved && s->saved->dsp.phase!=DBS_DONE)a->timer(a->context,250);
 }else if(event==RAM_MESSAGE){
  RamMessage*m=data;if(!m || m->request_size!=1 || m->request[0] || !s->saved)return -1;
  const DspBridgeSession*d=&s->saved->dsp;
  u32 v[]={s->error,d->phase,d->audio.pid,d->error,d->pending,d->lease.phase,
   d->audio.monitor_writes,d->audio.port.sends,*(volatile u32*)0x4c04a748};
  for(u32 i=0;i<sizeof(v);i++)m->response[i]=((const u8*)v)[i];
  m->response_size=sizeof(v);
 }
 return s->stopping && s->saved && s->saved->dsp.audio.pid && s->saved->dsp.phase!=DBS_DONE;
}
