/* Included only by pause v2. Keep AUC open; stop source/sink exactly once,
 * verify flags, code fingerprint and stable PCM counters, then restore both.
 * DSP code is never written; physical IO registers are not read here.
 */
#define PA_CODE_FNV 0x68b5b0d8u
#if CODEX_DSP_PAUSE == 3
#include "dsp_name_marker.h"
#endif
static int pause_code(AucDispatchOwner *o){
 u32 value,hash=2166136261u;
 for(u32 i=0;i<192;i++){
  if(pause_read(o,0x80+2*i,&value))return -1;
  hash=(hash^value)*16777619u;
 }
 if(hash!=PA_CODE_FNV){o->sample[0]=4;return -1;}
 return 0;
}
static int pause_counters(AucDispatchOwner *o){
 u32 before[16],value,changed=0;void *unexpected;
 static const u32 filter[]={1,0x43445814};
 for(u32 i=0;i<16;i++)if(pause_read(o,0x2b70+2*i,&before[i]))return -1;
 unexpected=F(0x44ca5df9,void*(*)(u32,const u32*))(40,filter);
 if(unexpected){FREE(&unexpected);o->sample[0]=6;return -1;}
 for(u32 i=0;i<16;i++){
  if(pause_read(o,0x2b70+2*i,&value))return -1;
  if(value!=before[i])changed|=1u<<i;
 }
 if(changed){o->sample[0]=9;o->sample[3]=changed;return -1;}
 return 0;
}
static void dsp_read(AucDispatchOwner *o){
 volatile u16 *gate=(volatile u16*)0xf9090014;
 const volatile u8 *slots=(const volatile u8*)0x4c04966c;
 u32 initial=*gate,value,stopped=0,error=0;
 for(u32 i=0;i<8;i++)o->sample[i]=0;
 o->sample[5]=initial|(initial<<16);o->sample[7]=o->port.sends;
 if(o->pause_used){o->sample[0]=8;return;}
 o->sample[3]=slots[3]|(u32)slots[4]<<8|(u32)slots[5]<<16|(u32)slots[6]<<24;
 o->sample[4]=slots[7]|(u32)slots[9]<<8|(u32)slots[16]<<16|
             (u32)*(volatile u8*)0x4c0495c2<<24;
 if(*(volatile u8*)0x4c0495c2!=1 || slots[3] || slots[4] ||
    slots[5]!=255 || slots[6]!=255 || slots[7]!=255 || slots[9]!=1 || slots[16]!=1){
  o->sample[0]=7;return;
 }
 if(!(initial&4)){*gate=(u16)(*gate|4);BARRIER();}
 o->sample[1]=1;
 if(pause_code(o))goto done;
 if(pause_read(o,0xb10c,&value))goto done;
 if(value!=0x100){o->sample[0]=4;goto done;}
 for(u32 i=0;i<13;i++){
  if(pause_read(o,0x2e2c+2*i,&value))goto done;
  if(value!=pause_recipe[i]){o->sample[0]=4;goto done;}
 }
 o->sample[3]=0;o->sample[4]=0;
 if(o->cancel){o->sample[0]=5;goto done;}
 o->pause_used=1;o->sample[1]=2;
 if(dsp_port_transaction(&o->port,0,0)){o->sample[0]=16+o->port.status;goto done;}
 stopped=1;o->sample[1]=3;
 if(pause_flags(o,1,&value)){error=o->sample[0];goto resume;}
 if(o->cancel){error=5;goto resume;}
 if(dsp_port_transaction(&o->port,1,0)){
  error=o->sample[0]=16+o->port.status;
  if(!o->port.uncertain)goto resume;
  goto done;
 }
 stopped=3;o->sample[1]=7;
 if(pause_flags(o,0,&o->sample[3]) || pause_code(o) || pause_counters(o))error=o->sample[0];
#if CODEX_DSP_PAUSE == 3
 if(!error && (pause_name_marker(o) || pause_code(o)))error=o->sample[0];
#endif
resume:
 /* Compensate only acknowledged stops, exactly once. A failed/ambiguous
  * transport pins the owner; no further sends or blind reset is attempted. */
 o->sample[1]=4;
 if(dsp_port_transaction(&o->port,0,1)){o->sample[0]=16+o->port.status;goto done;}
 stopped&=~1u;
 if(stopped&2){
  if(dsp_port_transaction(&o->port,1,1)){o->sample[0]=16+o->port.status;goto done;}
  stopped&=~2u;
 }
 o->sample[1]=5;
 if(pause_flags(o,0x10001,&o->sample[4]))goto done;
 for(u32 i=0;i<13;i++){
  if(pause_read(o,0x2e2c+2*i,&value))goto done;
  if(value!=pause_recipe[i]){o->sample[0]=6;goto done;}
 }
 o->sample[0]=error;o->sample[1]=6;
 if(!error)o->sample[2]=PA_CODE_FNV;
done:
 o->sample[1]|=stopped<<8;
 o->sample[7]=o->port.sends;
 if(!(initial&4)){*gate=(u16)(*gate&~4u);BARRIER();}
 o->sample[5]=initial|((u32)*gate<<16);
}
