/* One native source disconnect/reconnect, keeping the local sink running.
 * No DSP RAM/program writes. AUC ownership stays open throughout. This proves
 * only source control, not full PCM quiescence or a Bluetooth audio bridge.
 */
#define DSP_READ_TARGET_COUNT 1u
static const u32 dsp_read_targets[1]={1};
#define PA_CONTROL (*(volatile u32*)0xfa040024)
#define PA_ADDRESS (*(volatile u32*)0xfa040028)
#define PA_DATA (*(volatile u32*)0xfa04002c)
static const u32 pause_recipe[13]={
 0x08000200,0,0,0x30101010,0,0,0x0cb20cb2,0,
 0x0001001e,0x00320000,0x00001f40,0,0x00010001
};
static int pause_read(AucDispatchOwner *o,u32 address,u32 *value){
 u32 busy=PA_CONTROL;o->sample[2]=busy;
 if(busy || o->sample[6]>=8192){o->sample[0]=busy?1:3;return -1;}
 PA_ADDRESS=address;BARRIER();PA_CONTROL=2;BARRIER();
 for(u32 i=0;i<2048 && o->sample[6]<8192;i++){
  o->sample[6]++;busy=PA_CONTROL;if(!busy)break;
 }
 o->sample[2]=busy;if(busy){o->sample[0]=3;return -1;}
 *value=PA_DATA;return 0;
}
static int pause_flags(AucDispatchOwner *o,u32 expected,u32 *out){
 static const u32 filter[]={1,0x43445814};
 u32 bt;void *unexpected;
 for(u32 i=0;i<10;i++){
  if(pause_read(o,0x2e42,&bt) || pause_read(o,0x2e44,out))return -1;
  if(bt){o->sample[0]=6;return -1;}
  if(*out==expected)return 0;
  /* Yield AUC, not the DSP, for pending internal mixer events. Unique filter
   * cannot consume ordinary AUC messages. No packet is resent on timeout. */
  unexpected=F(0x44ca5df9,void*(*)(u32,const u32*))(20,filter);
  if(unexpected){FREE(&unexpected);o->sample[0]=6;return -1;}
 }
 o->sample[0]=6;return -1;
}
#if CODEX_DSP_PAUSE == 10
#include "dsp_pcm_crossbridge.h"
#elif CODEX_DSP_PAUSE == 9
#include "dsp_pcm_loopback.h"
#elif CODEX_DSP_PAUSE == 8
#include "dsp_pcm_rolling.h"
#elif CODEX_DSP_PAUSE == 7
#include "dsp_pcm_capture.h"
#elif CODEX_DSP_PAUSE == 6
#include "dsp_pcm_loopback.h"
#elif CODEX_DSP_PAUSE == 5
#include "dsp_pcm_slot_probe.h"
#elif CODEX_DSP_PAUSE == 4
#include "dsp_pcm_monitor.h"
#elif CODEX_DSP_PAUSE >= 2
#include "dsp_pcm_quiesce.h"
#else
static void dsp_read(AucDispatchOwner *o){
 volatile u16 *gate=(volatile u16*)0xf9090014;
 const volatile u8 *slots=(const volatile u8*)0x4c04966c;
 u32 initial=*gate,value,stop_ok=0,error=0;
 for(u32 i=0;i<8;i++)o->sample[i]=0;
 o->sample[5]=initial|(initial<<16);o->sample[7]=o->port.sends;
 if(o->pause_used){o->sample[0]=8;return;}
 /* Exactly one path, only local source/sink slot0, single reference each. */
 o->sample[3]=slots[3]|(u32)slots[4]<<8|(u32)slots[5]<<16|(u32)slots[6]<<24;
 o->sample[4]=slots[7]|(u32)slots[9]<<8|(u32)slots[16]<<16|
             (u32)*(volatile u8*)0x4c0495c2<<24;
 if(*(volatile u8*)0x4c0495c2!=1 || slots[3] || slots[4] ||
    slots[5]!=255 || slots[6]!=255 || slots[7]!=255 || slots[9]!=1 || slots[16]!=1){
  o->sample[0]=7;return;
 }
 if(!(initial&4)){*gate=(u16)(*gate|4);BARRIER();}
 o->sample[1]=1;
 if(pause_read(o,0x80,&value))goto done;
 if(value!=0x4eff0602){o->sample[0]=4;goto done;}
 if(pause_read(o,0xb10c,&value))goto done;
 if(value!=0x100){o->sample[0]=4;goto done;}
 for(u32 i=0;i<13;i++){
  if(pause_read(o,0x2e2c+2*i,&value))goto done;
  if(value!=pause_recipe[i]){o->sample[0]=4;goto done;}
 }
 o->sample[3]=0;o->sample[4]=0;
 if(o->cancel){o->sample[0]=5;goto done;}
 /* Budget and one-shot pin are persistent, including uncertain completion. */
 o->pause_used=1;o->sample[1]=2;
 if(dsp_port_transaction(&o->port,0,0)){o->sample[0]=16+o->port.status;goto done;}
 stop_ok=1;o->sample[1]=3;
 if(pause_flags(o,1,&o->sample[3]))error=o->sample[0];
 /* A valid stop ACK requires exactly one compensating start, even after a
  * read failure or cancellation. Do not return early leaving known stopped RX.
  * Never compensate an ambiguous DSP transport response with another send. */
 o->sample[1]=4;
 if(dsp_port_transaction(&o->port,0,1)){o->sample[0]=16+o->port.status;goto done;}
 stop_ok=0;o->sample[1]=5;
 if(pause_flags(o,0x10001,&o->sample[4]))goto done;
 for(u32 i=0;i<13;i++){
  if(pause_read(o,0x2e2c+2*i,&value))goto done;
  if(value!=pause_recipe[i]){o->sample[0]=6;goto done;}
 }
 o->sample[0]=error;o->sample[1]=6;
done:
 /* stop_ok is diagnostic only: no blind retry if the resume ACK is missing. */
 if(stop_ok)o->sample[1]|=0x100;
 o->sample[7]=o->port.sends;
 if(!(initial&4)){*gate=(u16)(*gate&~4u);BARRIER();}
 o->sample[5]=initial|((u32)*gate<<16);
}
#endif
