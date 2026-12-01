/* Bounded native recorder + existing DSP6 read worker, no playback/flash.
 * Preserve the proven asynchronous recorder stop acknowledgement before END.
 * Neither AUC callback nor worker code points into this replaceable module. */
#define module_entry unused_voice_entry
#include "voice.c"
#undef module_entry
#include "auc_dispatch_owner.h"
#include "dsp_descriptor.h"
#include "dsp_read_targets.h"
#define DSP_GET_ENV FN(0x44149d27,u32(*)(u32,const char*))
#define DSP_CURRENT FN(0x4418fdf0,u32(*)(void))
#define DSP_BID FN(0x4418fe28,u32(*)(u32))
typedef struct {u32 magic,crc,size,code;AucDispatchOwner owner;} DspCapsule;
typedef struct {
 App audio;DspCapsule*worker;
 u32 phase,elapsed,error,count,pending,expected_tag,file_size,file_crc;
 u32 sample[4][26];
} DspRecord;
_Static_assert(sizeof(DspRecord)<=4096,"DSP recorder state limit");
static DspCapsule *dsp_attach(void){
 u32 bid=DSP_BID(DSP_CURRENT()),p;DspCapsule*c;
 if(!bid || bid==~0u)return 0;
 p=DSP_GET_ENV(bid,"codex_dsp_6");
 if((p&3) || p<0x4c000000 || p>0x4d000000-sizeof(DspCapsule)-32-DSP_IMAGE_SIZE)return 0;
 c=(DspCapsule*)p;
 if(c->magic!=0x43504436u || c->crc!=DSP_CRC || c->size!=DSP_IMAGE_SIZE ||
    c->code!=(((u32)(c+1)+31)&~31u) || !c->owner.pid || c->owner.busy || c->owner.active)return 0;
 return c;
}
static void dsp_cancel(DspRecord*t){
 if(t->worker)FN(t->worker->code+DSP_CANCEL,void(*)(AucDispatchOwner*))(&t->worker->owner);
}
static void drain_recording(DspRecord*t,u32 error){
 if(error)t->error=error;
 dsp_cancel(t);t->phase=3;
 if(t->audio.phase==RECORDING)request_stop(&t->audio);
}
static void complete_recording(DspRecord*t){
 App*v=&t->audio;
 kill_timer(v);dsp_cancel(t);t->pending=0;
 if(t->worker->owner.busy || t->worker->owner.active){
  t->phase=3;v->api->timer(v->api->context,250);return;
 }
 if(v->rec || v->session){t->error=10;return;}
 if(t->count!=4 && !t->error)t->error=7;
 if(!file_crc(input_name,INPUT_MAX,&t->file_size,&t->file_crc) || t->file_size<100)t->error=8;
 t->phase=t->error?5:4;
 status(v,t->error?L"DSP record check failed":L"DSP record check done");
}
int module_entry(const RamApi*a,void*state,u32 event,void*data){
 DspRecord*t=state;App*v=&t->audio;RamMessage*m=data;u32 i;int result;
 if(!a || a->version<3)return -1;
 if(event==RAM_START){
  /* Resident calls STOP after a rejected START too. Keep that path safe
   * before the DSP identity check or any recorder allocation. */
  v->api=a;v->box.upload_fd=-1;
  t->worker=dsp_attach();if(!t->worker)return -1;
  t->phase=1;
  return unused_voice_entry(a,v,event,data);
 }
 if(event==RAM_MESSAGE){
  if(!m || m->request_size!=1 || m->request[0]>4)return -1;
  if(!m->request[0]){
   u32 values[8]={t->phase,t->elapsed,t->error,t->count,t->pending,v->phase,t->file_size,t->file_crc};
   for(i=0;i<32;i++)m->response[i]=((u8*)values)[i];
   m->response_size=32;
  }else{
   u32 index=m->request[0]-1;
   if(index>=t->count)return -1;
   ((u32*)m->response)[0]=index+1;((u32*)m->response)[1]=dsp_read_targets[index];
   ((u32*)m->response)[2]=t->worker->owner.pid;((u32*)m->response)[3]=DSP_CRC;
   for(i=0;i<26;i++)((u32*)m->response)[4+i]=t->sample[index][i];
   m->response_size=120;
  }
  return 0;
 }
 if(event==RAM_STOP){dsp_cancel(t);return unused_voice_entry(a,v,event,data);}
 /* During deferred Back, let the original lifecycle drain its native ACK. */
 if(v->exit_requested)return unused_voice_entry(a,v,event,data);
 if(event==RAM_TICK && v->phase==SETTLING && t->phase==3){complete_recording(t);return 0;}
 if(event==RAM_TICK && v->phase==RECORDING){
  t->elapsed+=250;
  if(t->pending){
   u32 *s=t->sample[t->count];
   if(!FN(t->worker->code+DSP_SNAPSHOT,int(*)(AucDispatchOwner*,u32*))(&t->worker->owner,s) &&
      s[1]==t->expected_tag && !s[6] && !s[0]){
    if(s[2] || s[4]!=1 || s[8] || s[9] || s[11]!=1 || s[14]!=s[25] || !s[15] ||
       s[16] || s[23]!=dsp_read_targets[t->count] || s[24]!=0x448fc949u ||
       (s[21]&65535)!=(s[21]>>16)){drain_recording(t,5);return 0;}
    t->pending=0;t->count++;
   }
  }
  if(t->elapsed>=8000){drain_recording(t,6);return 0;}
  if(t->count==4 && t->elapsed>=3000){drain_recording(t,0);return 0;}
  if(!t->pending && t->count<4 && t->elapsed>=1000){
   if(FN(t->worker->code+DSP_PROBE,int(*)(AucDispatchOwner*,u32))(&t->worker->owner,t->count+1)){
    drain_recording(t,4);return 0;
   }
   t->expected_tag=0x43590000u|t->worker->owner.generation;t->pending=1;
  }
  a->timer(a->context,250);return 0;
 }
 result=unused_voice_entry(a,v,event,data);
 if(v->phase==RECORDING && t->phase==1){
  t->phase=2;t->elapsed=0;status(v,L"Checking microphone DSP");a->timer(a->context,250);
 }else if(v->phase==SETTLING && t->phase<4)complete_recording(t);
 else if(v->phase==FAILED){dsp_cancel(t);t->phase=5;if(!t->error)t->error=9;}
 return result;
}
