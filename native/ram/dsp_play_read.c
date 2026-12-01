/* One fixed DSP sample while the proven earpiece player keeps audio active.
 * Reuse existing DSP5 worker; no new worker, microphone or DSP program writes. */
#define module_entry unused_voice_entry
#include "voice.c"
#undef module_entry
#include "auc_dispatch_owner.h"
#include "dsp_descriptor.h"
#define DSP_GET_ENV FN(0x44149d27,u32(*)(u32,const char*))
#define DSP_CURRENT FN(0x4418fdf0,u32(*)(void))
#define DSP_BID FN(0x4418fe28,u32(*)(u32))
typedef struct {u32 magic,crc,size,code;AucDispatchOwner owner;} DspCapsule;
typedef struct {App audio;DspCapsule*worker;u32 phase,elapsed,error,live_handle;u32 sample[26];} DspPlay;
_Static_assert(sizeof(DspPlay)<=4096,"DSP playback state limit");
static DspCapsule *dsp_attach(void){
 u32 bid=DSP_BID(DSP_CURRENT()),p;DspCapsule*c;
 if(!bid || bid==~0u)return 0;
 p=DSP_GET_ENV(bid,"codex_dsp_5");
 if((p&3) || p<0x4c000000 || p>0x4d000000-sizeof(DspCapsule)-32-DSP_IMAGE_SIZE)return 0;
 c=(DspCapsule*)p;
 if(c->magic!=0x43504435u || c->crc!=DSP_CRC || c->size!=DSP_IMAGE_SIZE ||
    c->code!=(((u32)(c+1)+31)&~31u) || !c->owner.pid || c->owner.busy || c->owner.active)return 0;
 return c;
}
static int dsp_sample(DspPlay*t){return FN(t->worker->code+DSP_SNAPSHOT,int(*)(AucDispatchOwner*,u32*))(&t->worker->owner,t->sample);}
static void dsp_finish(DspPlay*t,u32 error){
 if(t->worker)FN(t->worker->code+DSP_CANCEL,void(*)(AucDispatchOwner*))(&t->worker->owner);
 stop_playback(&t->audio);t->error=error;t->phase=error?4:3;
 status(&t->audio,error?L"DSP audio check failed":L"DSP audio check done");
}
int module_entry(const RamApi*a,void*state,u32 event,void*data){
 DspPlay*t=state;App*v=&t->audio;RamMessage*m=data;u32 size,crc,i;
 if(!a || a->version<3)return -1;
 if(event==RAM_START){
  v->api=a;v->box.upload_fd=-1;t->worker=dsp_attach();
  if(!t->worker || !file_crc(reply_name,REPLY_MAX,&size,&crc) || size!=40401 || crc!=0x911b0d99u)return -1;
  v->audio=AUDIO();
  if(!v->audio || !prepare_volume(v)){dsp_finish(t,1);return -1;}
  if(PLAY(v->audio,0,0x30d6,0,reply_path,0,&v->play_handle)<0){dsp_finish(t,2);return -1;}
  t->phase=1;status(v,L"DSP active audio check");a->timer(a->context,250);
 }else if(event==RAM_STOP){
  a->timer(a->context,0);dsp_finish(t,0);
 }else if(event==RAM_TICK && (t->phase==1 || t->phase==2)){
  t->elapsed+=250;
  if(t->phase==1 && t->elapsed>=1000){
   signed char gain=0;u8 cls=0;
   if(SESSION_GAIN(v->play_handle,&gain,&cls)<0){dsp_finish(t,3);return 0;}
   t->live_handle=v->play_handle;
   if(FN(t->worker->code+DSP_PROBE,int(*)(AucDispatchOwner*,u32))(&t->worker->owner,1)){dsp_finish(t,4);return 0;}
   t->phase=2;
  }else if(t->phase==2 && !dsp_sample(t) && !t->sample[6] && !t->sample[0]){
   dsp_finish(t,(t->sample[2] || t->sample[9] || t->sample[4]!=1 || !t->sample[15])?5:0);return 0;
  }
  if(t->elapsed>=8000){dsp_finish(t,6);return 0;}
  a->timer(a->context,250);
 }else if(event==RAM_MESSAGE){
  if(!m || m->request_size!=1 || m->request[0])return -1;
  ((u32*)m->response)[0]=t->phase;((u32*)m->response)[1]=t->elapsed;
  ((u32*)m->response)[2]=t->error;((u32*)m->response)[3]=t->live_handle;
  for(i=0;i<26;i++)((u32*)m->response)[4+i]=t->sample[i];
  m->response_size=120;
 }
 return 0;
}
