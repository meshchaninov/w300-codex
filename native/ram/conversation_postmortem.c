/* Read only a completed session. No worker, radio, audio or restart calls. */
#include "conversation_exports.h"
#include "firmware.h"
#include "conversation_screen_identity.h"
#define CURRENT FN(0x4418fdf0,u32(*)(void))
#define BID FN(0x4418fe28,u32(*)(u32))
#define GET FN(0x44149d27,u32(*)(u32,const char*))
typedef struct {u32 magic,size;ConversationExports exports;ConversationOwner owner;} Session;
typedef struct {u32 valid,words[32],dsp[32];} Snapshot;
int module_entry(const RamApi*a,void*state,u32 event,void*data){
 Snapshot*s=state;
 if(!a || a->version<3 || !a->title || !s)return -1;
 if(event==RAM_START){
  s->valid=0;
  u32 pid=CURRENT(),bid=BID(pid);
  if(!pid || !bid || bid==~0u)return -1;
  u32 address=GET(bid,CONVERSATION_SESSION_KEY);
  if(address<0x4c000000 || address>0x4e000000-sizeof(Session) || (address&3))return -1;
  const Session*p=(const Session*)address;const ConversationOwner*c=&p->owner;
  if(p->magic!=0x43564331 || p->size!=sizeof(*p) || c->ui_pid!=pid ||
     c->phase!=CONV_DONE || c->restart_requested || c->hf.busy ||
     c->route.held || c->route.busy || c->dsp.pending)return -1;
  for(u32 i=0;i<8;i++)s->words[i]=c->stop_snapshot[i];
  for(u32 i=0;i<8;i++)s->words[8+i]=c->shared_audio[i];
  u32 tail[]={c->phase,c->error,c->hf.cancel,c->hf.bridge_close_requested,
   c->hf.record.error,c->hf.record.service.error,c->hf.incoming.error,
   c->hf.guard.error,c->hf.audio.error,c->route.error,c->route.native_status,
   c->dsp.phase,c->dsp.error,c->hf.hf.phase,c->hf.sco.phase,c->wait_phase};
  for(u32 i=0;i<16;i++)s->words[16+i]=tail[i];
  const DspBridgeSession*d=&c->dsp;const AucDispatchOwner*o=&d->audio;
  u32 details[]={d->phase,d->error,d->pending,d->seen,d->callback_result,
   d->lease.phase,o->active,o->busy,o->monitor_dirty,o->monitor_writes,
   o->pause_used,o->port.uncertain,o->port.sends,o->port.replies,
   o->port.status,o->port.opcode,o->port.reply_opcode,
   o->sample[0],o->sample[1],o->sample[2],o->sample[3],o->sample[4],
   o->sample[5],o->sample[6],o->sample[7],o->monitor_io[0],o->monitor_io[1],
   o->monitor_io[2],o->callback_pid,o->bluetooth_pid,d->stop_requested,d->idle_ticks};
  for(u32 i=0;i<32;i++)s->dsp[i]=details[i];
  s->valid=1;a->title(a->context,L"Audio report ready");
 }else if(event==RAM_MESSAGE){
  RamMessage*m=data;
  if(!s->valid || !m || m->request_size!=1 || m->request[0]>1)return -1;
  const u8*source=(const u8*)(m->request[0]?s->dsp:s->words);
  for(u32 i=0;i<128;i++)m->response[i]=source[i];
  m->response_size=128;
 }
 return 0;
}
