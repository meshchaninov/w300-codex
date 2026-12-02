/* Four native AUC parameters, with paired restoration. Never owns an APF.
 * Persistent OSE worker survives GUI replacement. No raw codec/DSP writes.
 * Each request has a unique tag; uncertain operations are never resent. */
#include "route_owner.h"
#define F(a,t) ((t)(a))
#define ALLOC F(0x4418fcdc,void*(*)(u32,u32))
#define RECEIVE F(0x4418fcf8,void*(*)(const u32*))
#define WAIT F(0x44ca5df9,void*(*)(u32,const u32*))
#define SEND F(0x4418fce8,void(*)(void**,u32))
#define SENDER F(0x4418fd38,u32(*)(void**))
#define FREE F(0x4418fd08,void(*)(void**))
#define CURRENT F(0x4418fdf0,u32(*)(void))
#define CREATE F(0x4418fdd4,u32(*)(u32,const char*,void(*)(void),u32,u8,u32,u32,void*,u16,u32))
#define START F(0x4418fff4,void(*)(u32))
#define BARRIER() __asm__ volatile("" ::: "memory")
enum {INIT=0x43445810,APPLY=0x43445911,CANCEL=0x43445912,PING=0x43445913};
enum {IDLE,APPLYING,HELD,RESTORING,WAIT_IDLE,PINNED};
typedef struct {u32 id;RouteOwner *owner;} Init;
static const u16 call_path[]=L"/ifs/settings/acoustic/handset_0_call.apf";
static const u16 record_path[]=L"/ifs/settings/acoustic/farfield_rec.apf";
#ifdef CODEX_ROUTE_PCM_LINE
static const u16 playback_path[]=L"/ifs/settings/acoustic/farfield_play.apf";
#endif
static int equals(const volatile u16 *a,const u16 *b){
 for(u32 i=0;i<256;i++){if(a[i]!=b[i])return 0;if(!b[i])return 1;}return 0;
}
static u32 current_kind(void){
 u32 index=*(volatile u8*)0x4c04a741;
 if(index>=2)return 0;
 const volatile u16 *p=(const volatile u16*)(0x4c04bbb8+4590*index);
 return equals(p,call_path)?1:equals(p,record_path)?2:
#ifdef CODEX_ROUTE_PCM_LINE
 equals(p,playback_path)?3:
#endif
 0;
}
#ifdef CODEX_ROUTE_PCM_LINE
static const u16 indices[]={39,40,61,62,51},targets[]={2,2,1,2,0};
#else
static const u16 indices[]={39,40,61,62},targets[]={2,2,1,2};
#endif
static const volatile u8 *const codec=(const volatile u8*)0x4c0489e9;
static const volatile u8 *const audio=(const volatile u8*)0x4c048797;
static u32 guard(void){
 return (*(volatile u32*)0x4c04a748!=0x448fc949u) |
  ((*(volatile u32*)0x4c04a74c!=0x448fca95u)<<1) |
  ((!!*(volatile u8*)0x4c04a738)<<2) |
  ((!!*(volatile u8*)0x4c0495db)<<3) |
  ((*(volatile u8*)0x4c0495c2>1)<<4) |
  ((audio[27]!=0 || audio[29]!=0)<<5) |
  (((audio[0]&~12u)!=0 || (audio[1]&~3u)!=0)<<6);
}
static void identity(u32*v){
 v[0]=*(volatile u8*)0x4c0495ca;v[1]=*(volatile u32*)0x4c0495cc;
 v[2]=*(volatile u16*)0x4c0495d0;v[3]=*(volatile u32*)0x4c0495d4;
}
static u32 value(u32 i){
#ifdef CODEX_ROUTE_PCM_LINE
 if(i==4)return (codec[196]>>2)&1;
#endif
 if(i==0)return (codec[184]>>6)&3;
 if(i==1)return (codec[184]>>3)&7;
 return i==2?audio[0]>>2:audio[1];
}
static int intact_values(RouteOwner*o,u32 restored_pcm){
 u32 v[4];identity(v);
 if(guard() || current_kind()!=o->backup_kind)return 0;
#ifdef CODEX_ROUTE_PCM_LINE
 for(u32 i=0;i<4;i++)if(v[i]!=o->identity[i])return 0;
 for(u32 i=0;i<ROUTE_FIELDS;i++)
  if(value(i)!=((restored_pcm && i==4)?o->backup[i]:o->expected[i]))return 0;
#else
 (void)restored_pcm;
 for(u32 i=0;i<4;i++)if(v[i]!=o->identity[i] || value(i)!=o->expected[i])return 0;
#endif
 return 1;
}
static int intact(RouteOwner*o){return intact_values(o,0);}
#ifdef CODEX_ROUTE_PCM_LINE
static int replaced_by_stock_playback(RouteOwner*o){
 /* Observed Back transition: farfield_rec -> farfield_play replaces the
  * entire overlay, not merely PCM. Do not restore recording gains over it.
  * Accept only the complete observed profile and unchanged native owner.
  * The controller calls CANCEL only after DSP restoration; no AUC write is
  * pending here, and closing our own audio handle remains its responsibility. */
 static const u16 saved[]={0,4,0,0,0},play[]={0,0,0,0,1};
 u32 v[4];identity(v);
 if(o->backup_kind!=2 || current_kind()!=3 || guard() ||
    *(volatile u8*)0x4c0495c2!=1)return 0;
 for(u32 i=0;i<4;i++)if(v[i]!=o->identity[i])return 0;
 for(u32 i=0;i<5;i++)
  if(o->backup[i]!=saved[i] || o->expected[i]!=targets[i] || value(i)!=play[i])return 0;
 return 1;
}
#endif
static void publish(RouteOwner *o){
 u32 v[ROUTE_WORDS];for(u32 i=0;i<ROUTE_WORDS;i++)v[i]=0;
 v[0]=o->phase;v[1]=o->tag;v[2]=o->error;v[3]=o->native_status;
 v[4]=o->phase==HELD?1:o->phase==IDLE?2:0;v[5]=o->ignored;
 v[6]=o->busy;v[7]=o->cancel;v[8]=o->held;
 v[9]=o->apply_sends;v[10]=o->restore_sends;v[11]=o->auc_pid;
 v[12]=o->backup_kind;v[13]=current_kind();v[14]=guard();
 v[15]=codec[184]|(u32)codec[196]<<8|(u32)codec[205]<<16;
 v[16]=*(volatile u8*)0x4c0495c2;v[17]=o->generation;
 for(u32 i=0;i<4;i++)v[18+i]=o->backup[i];
 v[22]=o->step;v[23]=o->touched;v[24]=audio[0]|(u32)audio[1]<<8;
 v[25]=audio[19]|(u32)audio[22]<<8|(u32)audio[23]<<16;
#ifdef CODEX_ROUTE_PCM_LINE
 v[26]=o->backup[4];v[27]=o->expected[4];
#endif
 o->sequence++;BARRIER();for(u32 i=0;i<ROUTE_WORDS;i++)o->snapshot[i]=v[i];BARRIER();o->sequence++;
}
static int post(RouteOwner*o,u32 id){
 void*s=ALLOC(8,id);if(!s)return -1;((u32*)s)[1]=0;SEND(&s,o->pid);return 0;
}
static void pin(RouteOwner*o,u32 error){o->error=error;o->phase=PINNED;o->busy=1;}
static void finish(RouteOwner*o){o->phase=IDLE;o->held=0;o->busy=0;}
static int send_field(RouteOwner*o,u32 restoring){
 if(!intact(o)){pin(o,7);return -1;}
 u8*r=ALLOC(16,0x3c76);
 if(!r){
  o->error=3;
  if(restoring)pin(o,3);
  else if(o->touched){o->cancel=1;o->phase=WAIT_IDLE;}
  else finish(o);
  return -1;
 }
 for(u32 i=4;i<16;i++)r[i]=0;
 o->generation++;o->tag=0x435b0000u|o->generation;((u32*)r)[1]=o->tag;
 ((u16*)r)[5]=indices[o->step];((u16*)r)[6]=1;
 ((u16*)r)[7]=restoring?o->backup[o->step]:targets[o->step];
 if(restoring){o->restore_sends++;o->phase=RESTORING;}
 else{o->apply_sends++;o->phase=APPLYING;o->held=1;o->touched=o->step+1;}
 SEND((void**)&r,o->auc_pid);return 0;
}
static void restore_if_ready(RouteOwner*o){
 if(!o->cancel || !o->held || (o->phase!=HELD && o->phase!=WAIT_IDLE))return;
#ifdef CODEX_ROUTE_PCM_LINE
 /* Back/key tones can restore the saved PCM tristate before their own path
  * closes. Cancellation runs only after DSP restoration. Wait for the other
  * path to drain, then accept an already-restored PCM bit only with the exact
  * saved owner, APF, guards and all four remaining values still intact.
  * Never reapply our PCM drive or write over an unrelated route change. */
 if(o->touched==5){
  if(*(volatile u8*)0x4c0495c2>1){o->phase=WAIT_IDLE;return;}
  if(replaced_by_stock_playback(o)){
   o->touched=0;finish(o);return;
  }
  if(value(4)!=o->expected[4] && intact_values(o,1)){
   o->expected[4]=o->backup[4];o->touched=4;o->phase=WAIT_IDLE;
  }
 }
#endif
 /* Restore our PCM drive choice before native AUC close can replace it.
  * The remaining gain/output selectors retain the original idle-only rule. */
 if(*(volatile u8*)0x4c0495c2
#ifdef CODEX_ROUTE_PCM_LINE
    && o->touched<=4
#endif
 ){o->phase=WAIT_IDLE;return;}
 if(!o->touched){finish(o);return;}
 o->step=o->touched-1;(void)send_field(o,1);
}
int bt_radio_probe(RouteOwner*o,u32 operation){
 Init*s;u32 pid;
 if(!o || operation>1 || o->busy || o->held || o->generation>=65520 ||
  *(volatile u32*)0x44c03edc!=0x3c76u || *(volatile u32*)0x448ff53c!=0x3caeu)return -1;
 if(!o->pid){
  o->auc_pid=*(volatile u32*)0x4c0ba0bc;
  if(!o->auc_pid || o->auc_pid==~0u)return -1;
  o->controller_pid=CURRENT();s=ALLOC(sizeof(*s),INIT);if(!s)return -1;s->owner=o;
  pid=CREATE(0,"CodexRoute",bt_radio_entry,16384,30,0,0,0,0,0);
  if(!pid || pid==~0u || pid==0x20001u){FREE((void**)&s);return -1;}
  o->pid=pid;START(pid);SEND((void**)&s,pid);
 }
 if(CURRENT()!=o->controller_pid)return -1;
 o->busy=1;o->cancel=0;BARRIER();
 if(post(o,operation?APPLY:PING)){o->busy=0;return -1;}return 0;
}
void bt_radio_cancel(RouteOwner*o){
 if(!o || !o->pid || !o->busy || o->cancel)return;
 o->cancel=1;BARRIER();(void)post(o,CANCEL);
}
int bt_radio_snapshot(RouteOwner*o,u32*out){
 u32 seq;if(!o || !out)return -1;
 seq=o->sequence;BARRIER();if(seq&1)return -1;
 for(u32 i=0;i<ROUTE_WORDS;i++)out[i]=o->snapshot[i];
 BARRIER();if(seq!=o->sequence)return -1;out[6]=o->busy;out[7]=o->cancel;return 0;
}
void bt_radio_main(void){
 static const u32 first[]={1,INIT},all[]={0};
 void*s=RECEIVE(first);RouteOwner*o=((Init*)s)->owner;FREE(&s);
 for(;;){
  s=(o->phase==WAIT_IDLE || o->phase==HELD)?WAIT(250,all):RECEIVE(all);
  if(s){
   u32 source=SENDER(&s),id=*(u32*)s;
   if(source==o->controller_pid && o->busy && o->phase==IDLE && (id==PING || id==APPLY)){
    o->error=0;o->native_status=0;
    if(id==PING || o->cancel)o->busy=0;
    else if(guard() || !(o->backup_kind=current_kind())){o->error=1;o->busy=0;}
    else{
     identity(o->identity);for(u32 i=0;i<ROUTE_FIELDS;i++)o->backup[i]=o->expected[i]=value(i);
     o->step=0;o->touched=0;(void)send_field(o,0);
    }
   }else if(source==o->auc_pid && id==0x3cae && ((u32*)s)[1]==o->tag &&
     (o->phase==APPLYING || o->phase==RESTORING)){
    o->native_status=((u8*)s)[8];u32 actual=value(o->step);
    u32 requested=o->phase==RESTORING?o->backup[o->step]:targets[o->step];
    /* Failure may have partially applied the one requested field. Other
     * fields and APF ownership must still be exactly ours before cleanup. */
    if(actual!=requested && (!o->native_status || actual!=o->expected[o->step]))pin(o,8);
    else{
     o->expected[o->step]=actual;
     if(!intact(o))pin(o,7);
     else if(o->phase==RESTORING){
      if(o->native_status)pin(o,6);
      else if(o->step){
#ifdef CODEX_ROUTE_PCM_LINE
       if(o->step==4){o->touched=4;o->phase=WAIT_IDLE;}
       else
#endif
       {o->step--; (void)send_field(o,1);}
      }
      else{o->touched=0;finish(o);}
     }else{
      if(o->native_status){o->error=4;o->cancel=1;}
      if(o->cancel || o->step==ROUTE_FIELDS-1)o->phase=HELD;
      else{o->step++;(void)send_field(o,0);}
     }
    }
   }else if(source==o->controller_pid && id==CANCEL){/* flag already visible */}
   else o->ignored++;
   FREE(&s);
  }
  restore_if_ready(o);publish(o);
 }
}
