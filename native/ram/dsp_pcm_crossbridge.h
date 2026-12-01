/* Fixed mono codec/BT crossbridge probe. Never resume partially written code.
 * Native buffer accounting/ACKs remain intact. One patch+rollback per owner.
 */
#include "pcm_monitor_image.h"
#define MON_ORIGINAL_FNV 0x68b5b0d8u
static int monitor_check(AucDispatchOwner *o,u32 mode){
 u32 hash=2166136261u,value,word;
#ifdef CODEX_DSP_SPLIT
 u32 mismatch=0,expected=0,actual=0;
#endif
 for(u32 i=0;i<192;i++){
  word=0x80+2*i;if(pause_read(o,word,&value))return -1;
#ifdef CODEX_DSP_SPLIT
  if(!mode && !mismatch && value!=pcm_original_words[i]){
   mismatch=word;expected=pcm_original_words[i];actual=value;
  }
#endif
#ifdef CODEX_MIC_TAIL
  /* E2..E5 are executable helper code in this variant, never mask them. */
  if(mode==2 && word==0xde)value=0x5aa50000;
  if(mode==2 && word==0xe0)value=0;
#else
  if(mode==2 && (word==0xde || word==0xe0 || word==0xe2 || word==0xe4))value=0;
#ifdef CODEX_SAMPLE_TRACE
  if(mode==2 && word==0xe2)value=0xa55a5aa5;
#endif
#endif
  hash=(hash^value)*16777619u;
 }
 if(hash!=(mode?PCM_MONITOR_FNV:MON_ORIGINAL_FNV)){
#ifdef CODEX_DSP_SPLIT
  if(!mode){
   o->sample[2]=hash;o->sample[3]=MON_ORIGINAL_FNV;
   o->monitor_io[0]=mismatch;o->monitor_io[1]=expected;o->monitor_io[2]=actual;
  }
#endif
  o->sample[0]=4;return -1;
 }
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
#ifdef CODEX_MIC_LONG
/* Only the active measurement grows; quiescence and rollback stay at40ms. */
#ifdef CODEX_MIC_CALL_PROBE
#define MONITOR_ACTIVE_MS 15000
#elif defined(CODEX_MIC_SPEAKING)
#define MONITOR_ACTIVE_MS 5000
#elif defined(CODEX_MIC_AUDIBLE)
#define MONITOR_ACTIVE_MS 2000
#else
#define MONITOR_ACTIVE_MS 500
#endif
static int monitor_active_wait(AucDispatchOwner *o){
 static const u32 filter[]={1,0x43445814};
#ifdef CODEX_MIC_CANCEL
 /* A normal stop shortens the active window; rollback below is unchanged.
  * Only this measurement loop is cancellable, never quiescence/restore waits. */
 for(u32 elapsed=0;elapsed<MONITOR_ACTIVE_MS;elapsed+=100){
  void *s=F(0x44ca5df9,void*(*)(u32,const u32*))(100,filter);
  if(s){FREE(&s);o->sample[0]=6;return -1;}
  /* Give a newly resumed DSP a bounded slice to publish its IO marker. */
  if(o->cancel)return 0;
 }
 return 0;
#else
 void *s=F(0x44ca5df9,void*(*)(u32,const u32*))(MONITOR_ACTIVE_MS,filter);
 if(s){FREE(&s);o->sample[0]=6;return -1;}return 0;
#endif
}
#else
#define monitor_active_wait monitor_wait
#endif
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
 PA_ADDRESS=0xe1;BARRIER();PA_DATA=0x10100002;BARRIER();
 o->monitor_writes++;BARRIER();PA_CONTROL=1;BARRIER();
 for(u32 j=0;j<2048 && o->sample[6]<8192;j++){
  o->sample[6]++;busy=PA_CONTROL;if(!busy)break;
 }
 if(busy){o->sample[0]=3;return -1;}
 if(pause_read(o,0xe0,&busy) || busy!=0x10100002){o->sample[0]=14;return -1;}
 return 0;
}
#ifdef CODEX_DSP_SPLIT
static void dsp_bridge_transaction(AucDispatchOwner *o,DspBridgeLease *lease,u32 stop){
#else
static void dsp_read(AucDispatchOwner *o){
#endif
 volatile u16 *gate=(volatile u16*)0xf9090014;
 const volatile u8 *slots=(const volatile u8*)0x4c04966c;
 u32 initial=*gate,value,stopped=0,error=0,observed=0;
#ifdef CODEX_CODEC_WINDOW
#if !defined(CODEX_SAMPLE_TRACE) && !defined(CODEX_MIC_TAIL)
 u32 codec_lo=0,codec_hi=0,codec_seen=0;
#else
 u32 codec_hi=0,codec_seen=0;
 u32 traced_samples=0;
#endif
#endif
#ifdef CODEX_DSP_SPLIT
 if(stop){
  /* The second callback may run much later. Never assume the path remains
   * ours, and do not touch a powered-down DSP after foreign reconfiguration. */
  lease->phase=DSP_LEASE_STOPPING;
  /* Preserve the refusal at this callback, before transient native RAM
   * flags can return to normal. Same predicates; no restoration retry. */
  u32 active=*(volatile u8*)0x4c0495c2;
  u32 s3=slots[3],s4=slots[4],s5=slots[5],s6=slots[6],s7=slots[7];
  u32 s9=slots[9],s16=slots[16];
  u32 refused=(active!=1) | (!!s3)<<1 | (!!s4)<<2 | (s5!=255)<<3 |
      (s6!=255)<<4 | (s7!=255)<<5 | (s9!=1)<<6 | (s16!=1)<<7 |
      (!o->pause_used)<<8 | (!o->monitor_dirty)<<9 |
      (o->monitor_writes!=PCM_MONITOR_PAIRS)<<10 |
      (o->port.sends!=4)<<11 | (!!o->port.uncertain)<<12;
  if(refused){
   o->sample[0]=16;o->sample[2]=refused;
   o->sample[3]=active|(s3<<8)|(s4<<16)|(s5<<24);
   o->sample[4]=s6|(s7<<8)|(s9<<16)|(s16<<24);
   o->sample[7]=(o->monitor_writes&65535)|(PCM_MONITOR_PAIRS<<16);
   lease->phase=(refused==1 && active>1 && active<=10)?
       DSP_LEASE_WAIT_PATH:DSP_LEASE_PINNED;
   return;
  }
  if(!(initial&4)){*gate=(u16)(*gate|4);BARRIER();}
  o->sample[0]=0;o->sample[1]=6;
  goto capture_active;
 }
 lease->phase=DSP_LEASE_STARTING;lease->owner=(u32)o;
#endif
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
#ifdef CODEX_DSP_SPLIT
 /* Give the freshly resumed IRQ its usual bounded startup slice, then
  * return the AUC callback. Audio continues without holding the AUC queue. */
 if(pause_flags(o,0x10001,&value) || monitor_wait(o))error=o->sample[0];
 if(!error && !o->cancel){lease->phase=DSP_LEASE_ACTIVE;goto done;}
capture_active:
#else
 if(pause_flags(o,0x10001,&value) || monitor_active_wait(o))error=o->sample[0];
#endif
#ifdef CODEX_CODEC_WINDOW
 /* Read cached analog state while the candidate is still running. No bus
  * calls, file operations, waits or codec mutations in this timing window.
  * Seven fixed register-cache bytes + native software flags fit the unused
  * bits in the existing reply; the persistent owner ABI stays unchanged. */
 if(!error){
  const volatile u8 *c=(const volatile u8*)0x4c0489e9;
  const volatile u8 *s=(const volatile u8*)0x4c048797;
#if !defined(CODEX_SAMPLE_TRACE) && !defined(CODEX_MIC_TAIL)
  codec_lo=(u32)c[169]|(u32)c[175]<<8|(u32)c[184]<<16|(u32)c[187]<<24;
#endif
#ifdef CODEX_MIC_INPUT
  codec_hi=(u32)c[169]|(u32)c[184]<<8|(u32)c[196]<<16|
   (u32)(0x80|(s[28]&3)|((!!s[17])<<2)|((!!s[18])<<3)|((!!s[19])<<4)|
   ((!!s[23])<<5)|((*(const volatile u8*)0x4c0495c2==1)<<6))<<24;
#else
  codec_hi=(u32)c[196]|(u32)c[205]<<8|(u32)c[211]<<16|
   (u32)(0x80|(s[28]&3)|((!!s[17])<<2)|((!!s[18])<<3)|((!!s[19])<<4)|
   ((!!s[26])<<5)|((*(const volatile u8*)0x4c0495c2==1)<<6))<<24;
#endif
  codec_seen=1;
 }
#endif
 /* Stop again before inspecting program storage or attempting rollback. */
 o->sample[1]=7;
 if(monitor_port(o,0,0,&stopped) || monitor_port(o,1,0,&stopped))goto done;
 if(pause_flags(o,0,&value))goto done;
 o->sample[1]=8;
 /* Config writes may have happened. Until marker3/readback confirm zero,
  * do not erase the only restore code or restart an unknown program. */
 if(pause_read(o,0xde,&value))goto done;
 o->monitor_io[0]=value>>16;o->monitor_io[1]=value&65535;
#ifdef CODEX_MIC_TAIL
 traced_samples=value>>16;
#endif
 if(pause_read(o,0xe0,&value))goto done;
 o->monitor_io[2]=value>>16;observed=value&65535;
 #ifdef CODEX_SAMPLE_TRACE
 if(pause_read(o,0xe2,&traced_samples))goto done;
 #endif
 if(monitor_check(o,2))goto done;
 if(observed==4){error=15;goto rollback;} /* guard refused before any IO write */
 if(observed!=1 || o->monitor_io[1]!=0x3000 || o->monitor_io[2]!=0x1010){o->sample[0]=14;goto done;}
 if(slot_restore_mode(o))goto done;
 o->sample[1]=13;
 if(monitor_port(o,0,1,&stopped) || monitor_port(o,1,1,&stopped))goto done;
 if(pause_flags(o,0x10001,&value) || monitor_wait(o))error=o->sample[0];
 if(monitor_port(o,0,0,&stopped) || monitor_port(o,1,0,&stopped))goto done;
 if(pause_flags(o,0,&value))goto done;
 o->sample[1]=14;
 if(pause_read(o,0xde,&value) || (value&65535)!=0){o->sample[0]=14;goto done;}
 if(pause_read(o,0xe0,&value) || value!=3){o->sample[0]=14;goto done;}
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
#ifdef CODEX_CODEC_WINDOW
 if(codec_seen){
#if defined(CODEX_SAMPLE_TRACE) || defined(CODEX_MIC_TAIL)
  o->monitor_io[0]=traced_samples;
#else
  o->monitor_io[0]=codec_lo;
#endif
  o->monitor_io[1]=(o->monitor_io[1]&65535)|(codec_hi<<16);
  o->monitor_io[2]=(o->monitor_io[2]&65535)|(codec_hi&0xffff0000);
 }
#endif
#ifdef CODEX_DSP_SPLIT
 if(lease->phase!=DSP_LEASE_ACTIVE){
  if(stopped || o->monitor_dirty || o->port.uncertain ||
     ((o->monitor_writes || o->port.sends) &&
      (o->sample[1]!=12 || o->sample[2]!=MON_ORIGINAL_FNV || o->sample[4]!=0x10001)))
   lease->phase=DSP_LEASE_PINNED;
  else lease->phase=DSP_LEASE_DONE;
 }
#endif
}
