/* Fixed mono-only rolling four-sample BT RX capture probe. Never resume partially written code.
 * Original mono FIFO/ACK code is untouched. One patch+rollback per owner.
 */
#include "pcm_monitor_image.h"
#define MON_ORIGINAL_FNV 0x68b5b0d8u
static int monitor_check(AucDispatchOwner *o,u32 mode){
 u32 hash=2166136261u,value,word;
 for(u32 i=0;i<192;i++){
  word=0x80+2*i;if(pause_read(o,word,&value))return -1;
  if(mode==2 && (word==0xd4 || word==0xd6 || word==0xd8 || word==0xda))value=0;
  hash=(hash^value)*16777619u;
 }
 if(hash!=(mode?PCM_MONITOR_FNV:MON_ORIGINAL_FNV)){o->sample[0]=4;return -1;}
 return 0;
}
static int monitor_recipe(AucDispatchOwner *o,u32 active){
 u32 value;
 for(u32 i=0;i<13;i++){
  if(pause_read(o,0x2e2c+2*i,&value))return -1;
  if(value!=(i==12 && !active?0:pause_recipe[i])){o->sample[0]=6;return -1;}
 }
 /* Stereo branch must remain unreachable for the complete experiment. */
 if(pause_read(o,0x2b7a,&value))return -1;
 if(value>>16){o->sample[0]=7;return -1;}
 return 0;
}
static int monitor_wait(AucDispatchOwner *o){
 static const u32 filter[]={1,0x43445814};
 void *s=F(0x44ca5df9,void*(*)(u32,const u32*))(40,filter);
 if(s){FREE(&s);o->sample[0]=6;return -1;}return 0;
}
static int monitor_counters(AucDispatchOwner *o){
 u32 before[16],value;
 for(u32 i=0;i<16;i++)if(pause_read(o,0x2b70+2*i,&before[i]))return -1;
 if(monitor_wait(o))return -1;
 for(u32 i=0;i<16;i++){
  if(pause_read(o,0x2b70+2*i,&value))return -1;
  if(value!=before[i]){o->sample[0]=9;return -1;}
 }return 0;
}
static int monitor_apply(AucDispatchOwner *o,u32 restore){
 u32 busy;
 for(u32 i=0;i<PCM_MONITOR_PAIRS;i++){
  busy=PA_CONTROL;
  if(busy || o->monitor_writes>=2*PCM_MONITOR_PAIRS+1 || o->sample[6]>=8192){o->sample[0]=10;return -1;}
  PA_ADDRESS=pcm_monitor_edits[i][0]+1;BARRIER();
  PA_DATA=pcm_monitor_edits[i][restore?1:2];BARRIER();
  o->monitor_dirty=1;o->monitor_writes++;BARRIER();PA_CONTROL=1;BARRIER();
  for(u32 j=0;j<2048 && o->sample[6]<8192;j++){
   o->sample[6]++;busy=PA_CONTROL;if(!busy)break;
  }
  o->sample[2]=busy;if(busy){o->sample[0]=3;return -1;}
 }
 return 0;
}
static int monitor_port(AucDispatchOwner *o,u32 kind,u32 enabled,u32 *stopped){
 if(dsp_port_transaction(&o->port,kind,enabled)){o->sample[0]=16+o->port.status;return -1;}
 if(enabled)*stopped&=~(1u<<kind);else *stopped|=1u<<kind;
 return 0;
}
static int slot_restore_mode(AucDispatchOwner *o){
 u32 busy=PA_CONTROL;
 if(busy || o->sample[6]>=8192 || o->monitor_writes!=PCM_MONITOR_PAIRS){o->sample[0]=10;return -1;}
 PA_ADDRESS=0xd7;BARRIER();PA_DATA=0x10100002;BARRIER();
 o->monitor_writes++;BARRIER();PA_CONTROL=1;BARRIER();
 for(u32 j=0;j<2048 && o->sample[6]<8192;j++){
  o->sample[6]++;busy=PA_CONTROL;if(!busy)break;
 }
 if(busy){o->sample[0]=3;return -1;}
 if(pause_read(o,0xd6,&busy) || busy!=0x10100002){o->sample[0]=14;return -1;}
 return 0;
}
static void dsp_read(AucDispatchOwner *o){
 volatile u16 *gate=(volatile u16*)0xf9090014;
 const volatile u8 *slots=(const volatile u8*)0x4c04966c;
 u32 initial=*gate,value,stopped=0,error=0,observed=0,batches=0;
 for(u32 i=0;i<8;i++)o->sample[i]=0;
 o->sample[5]=initial|(initial<<16);
 if(o->pause_used){o->sample[0]=8;goto done;}
 if(*(volatile u8*)0x4c0495c2!=1 || slots[3] || slots[4] ||
    slots[5]!=255 || slots[6]!=255 || slots[7]!=255 || slots[9]!=1 || slots[16]!=1){o->sample[0]=7;goto done;}
 if(!(initial&4)){*gate=(u16)(*gate|4);BARRIER();}
 o->sample[1]=1;
 if(monitor_check(o,0) || monitor_recipe(o,1) || pause_read(o,0xb10c,&value))goto done;
 if(value!=0x100){o->sample[0]=4;goto done;}
 if(o->cancel){o->sample[0]=5;goto done;}
 o->pause_used=1;o->sample[1]=2;
 if(monitor_port(o,0,0,&stopped))goto done;
 if(pause_flags(o,1,&value)){error=o->sample[0];goto final_resume;}
 if(monitor_port(o,1,0,&stopped)){
  error=o->sample[0];if(!o->port.uncertain)goto final_resume;goto done;
 }
 o->sample[1]=3;
 if(pause_flags(o,0,&value) || monitor_counters(o) || monitor_recipe(o,0)){error=o->sample[0];goto final_resume;}
 if(o->cancel){error=5;goto final_resume;}
 o->sample[1]=4;
 if(monitor_apply(o,0) || monitor_check(o,1)){error=o->sample[0];goto rollback;}
 o->sample[1]=5;
 if(o->cancel){error=5;goto rollback;}
 /* Only exact complete candidate code may run. */
 if(monitor_port(o,0,1,&stopped) || monitor_port(o,1,1,&stopped))goto done;
 o->sample[1]=6;
 if(pause_flags(o,0x10001,&value) || monitor_wait(o))error=o->sample[0];
 /* Stop again before inspecting program storage or attempting rollback. */
 o->sample[1]=7;
 if(monitor_port(o,0,0,&stopped) || monitor_port(o,1,0,&stopped))goto done;
 if(pause_flags(o,0,&value))goto done;
 o->sample[1]=8;
 /* Config writes may have happened. Until marker3/readback confirm zero,
  * do not erase the only restore code or restart an unknown program. */
 if(pause_read(o,0xd4,&value))goto done;
 batches=value>>16;o->monitor_io[1]=value&65535;
 if(pause_read(o,0xd6,&value))goto done;
 o->monitor_io[2]=value>>16;observed=value&65535;
 if(monitor_check(o,2))goto done;
 if(observed==4){error=15;goto rollback;} /* guard refused before any IO write */
 if(observed!=1 || o->monitor_io[1]!=0x3000 || o->monitor_io[2]!=0x1010){o->sample[0]=14;goto done;}
 /* Snapshot before rollback. No received samples is distinct from silence. */
 if(pause_read(o,0xd8,&o->monitor_io[0]) || pause_read(o,0xda,&o->monitor_io[1]))goto done;
 o->monitor_io[2]=(batches<<16)|observed;
 if(slot_restore_mode(o))goto done;
 o->sample[1]=13;
 if(monitor_port(o,0,1,&stopped) || monitor_port(o,1,1,&stopped))goto done;
 if(pause_flags(o,0x10001,&value) || monitor_wait(o))error=o->sample[0];
 if(monitor_port(o,0,0,&stopped) || monitor_port(o,1,0,&stopped))goto done;
 if(pause_flags(o,0,&value))goto done;
 o->sample[1]=14;
 if(pause_read(o,0xd4,&value) || (value&65535)!=0){o->sample[0]=14;goto done;}
 if(pause_read(o,0xd6,&value) || value!=3){o->sample[0]=14;goto done;}
 observed=3;
 if(monitor_check(o,2))goto done;

rollback:
 o->sample[1]=9;
 /* Never patch active/uncertain streams. A still-busy debug window pins code.
  * No automatic command reset, repeat of an ambiguous write or live repair. */
 if(stopped!=3 || o->port.uncertain || PA_CONTROL)goto done;
 if(monitor_apply(o,1) || monitor_check(o,0))goto done;
 o->monitor_dirty=0;o->sample[1]=10;
final_resume:
 if(o->monitor_dirty || o->port.uncertain)goto done;
 if(stopped&1)if(monitor_port(o,0,1,&stopped))goto done;
 if(stopped&2)if(monitor_port(o,1,1,&stopped))goto done;
 o->sample[1]=11;
 if(pause_flags(o,0x10001,&o->sample[4]) || monitor_recipe(o,1))goto done;
 o->sample[0]=error;o->sample[1]=12;o->sample[2]=MON_ORIGINAL_FNV;
 o->sample[3]=observed;
 if(!error && observed!=3)o->sample[0]=13;
done:
 o->sample[1]|=stopped<<8|o->monitor_dirty<<16;
 o->sample[7]=(o->port.sends<<16)|o->monitor_writes;
 if(!(initial&4)){*gate=(u16)(*gate&~4u);BARRIER();}
 o->sample[5]=initial|((u32)*gate<<16);
}
