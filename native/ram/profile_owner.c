/* Native APF application with paired restoration. No DSP/codec register writes.
 * All messages, code and state outlive the replaceable GUI module.
 * An uncertain native request is never resent. Restore waits for AUC closure.
 */
#include "profile_owner.h"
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
enum {INIT=0x43445810,APPLY=0x43445811,CANCEL=0x43445812,PING=0x43445813};
enum {IDLE,APPLYING,HELD,RESTORING,WAIT_IDLE,PINNED};
typedef struct {u32 id;ProfileOwner *owner;} Init;
static const u16 call_path[]=L"/ifs/settings/acoustic/handset_0_call.apf";
static const u16 record_path[]=L"/ifs/settings/acoustic/farfield_rec.apf";
static int equals(const volatile u16 *a,const u16 *b){
 for(u32 i=0;i<256;i++){if(a[i]!=b[i])return 0;if(!b[i])return 1;}return 0;
}
static u32 current_kind(void){
 u32 index=*(volatile u8*)0x4c04a741;
 if(index>=2)return 0;
 const volatile u16 *p=(const volatile u16*)(0x4c04bbb8+4590*index);
 return equals(p,call_path)?1:equals(p,record_path)?2:0;
}
static u32 guard(void){
 return (!!*(volatile u8*)0x4c0495ca) |
  ((!!*(volatile u32*)0x4c0495cc)<<1) |
  ((!!*(volatile u16*)0x4c0495d0)<<2) |
  ((!!*(volatile u32*)0x4c0495d4)<<3) |
  ((*(volatile u32*)0x4c04a748!=0x448fc949u)<<4) |
  ((*(volatile u32*)0x4c04a74c!=0x448fca95u)<<5) |
  ((!!*(volatile u8*)0x4c04a738)<<6) |
  ((!!*(volatile u8*)0x4c0495db)<<7);
}
static void publish(ProfileOwner *o){
 u32 v[26];for(u32 i=0;i<26;i++)v[i]=0;
 v[0]=o->phase;v[1]=o->tag;v[2]=o->error;v[3]=o->native_status;
 v[4]=o->phase==HELD?1:o->phase==IDLE?2:0;v[5]=o->ignored;
 v[6]=o->busy;v[7]=o->cancel;v[8]=o->held;
 v[9]=o->apply_sends;v[10]=o->restore_sends;v[11]=o->auc_pid;
 v[12]=o->backup_kind;v[13]=current_kind();v[14]=guard();
 const volatile u8*c=(const volatile u8*)0x4c0489e9;
 v[15]=c[184]|(u32)c[196]<<8|(u32)c[205]<<16;
 v[16]=*(volatile u8*)0x4c0495c2;v[17]=o->generation;
 o->sequence++;BARRIER();for(u32 i=0;i<26;i++)o->snapshot[i]=v[i];BARRIER();o->sequence++;
}
static int post(ProfileOwner*o,u32 id){
 void*s=ALLOC(8,id);if(!s)return -1;((u32*)s)[1]=0;SEND(&s,o->pid);return 0;
}
static void pin(ProfileOwner*o,u32 error){o->error=error;o->phase=PINNED;o->busy=1;}
static int load(ProfileOwner*o,u32 kind,u32 restoring){
 u8*r=ALLOC(528,0x3c5c);if(!r){pin(o,3);return -1;}
 const u16*path=kind==1?call_path:record_path;
 for(u32 i=4;i<528;i++)r[i]=0;
 /* The wrapper ABI was verified against original ARM; flag0 and aux0 avoid
  * taking the notification owner slot. Sender/tag validation is ours. */
 o->generation++;o->tag=0x435a0000u|o->generation;((u32*)r)[1]=o->tag;
 for(u32 i=0;i<256;i++){((u16*)(r+10))[i]=path[i];if(!path[i])break;}
 if(restoring){o->restore_sends++;o->phase=RESTORING;}
 else{o->apply_sends++;o->phase=APPLYING;o->held=1;}
 SEND((void**)&r,o->auc_pid);return 0;
}
static void restore_if_ready(ProfileOwner*o){
 if(!o->cancel || !o->held || (o->phase!=HELD && o->phase!=WAIT_IDLE))return;
 if(*(volatile u8*)0x4c0495c2){o->phase=WAIT_IDLE;return;}
 u32 kind=current_kind();
 if(guard() || (kind!=1 && kind!=o->backup_kind)){pin(o,7);return;}
 (void)load(o,o->backup_kind,1);
}
int bt_radio_probe(ProfileOwner*o,u32 operation){
 Init*s;u32 pid;
 if(!o || operation>1 || o->busy || o->held || o->generation>=65533 ||
  *(volatile u32*)0x448fbd5c!=0xb0b2b5ffu)return -1;
 if(!o->pid){
  o->auc_pid=*(volatile u32*)0x4c0ba0bc;
  if(!o->auc_pid || o->auc_pid==~0u)return -1;
  o->controller_pid=CURRENT();s=ALLOC(sizeof(*s),INIT);if(!s)return -1;s->owner=o;
  pid=CREATE(0,"CodexProfile",bt_radio_entry,16384,30,0,0,0,0,0);
  if(!pid || pid==~0u || pid==0x20001u){FREE((void**)&s);return -1;}
  o->pid=pid;START(pid);SEND((void**)&s,pid);
 }
 if(CURRENT()!=o->controller_pid)return -1;
 o->busy=1;o->cancel=0;BARRIER();
 if(post(o,operation?APPLY:PING)){o->busy=0;return -1;}return 0;
}
void bt_radio_cancel(ProfileOwner*o){
 if(!o || !o->pid || !o->busy || o->cancel)return;
 o->cancel=1;BARRIER();(void)post(o,CANCEL);
}
int bt_radio_snapshot(ProfileOwner*o,u32*out){
 u32 seq;if(!o || !out)return -1;
 seq=o->sequence;BARRIER();if(seq&1)return -1;
 for(u32 i=0;i<26;i++)out[i]=o->snapshot[i];
 BARRIER();if(seq!=o->sequence)return -1;out[6]=o->busy;out[7]=o->cancel;return 0;
}
void bt_radio_main(void){
 static const u32 first[]={1,INIT},all[]={0};
 void*s=RECEIVE(first);ProfileOwner*o=((Init*)s)->owner;FREE(&s);
 for(;;){
  s=(o->phase==WAIT_IDLE || o->phase==HELD)?WAIT(250,all):RECEIVE(all);
  if(s){
   u32 source=SENDER(&s),id=*(u32*)s;
   if(source==o->controller_pid && o->busy && o->phase==IDLE && (id==PING || id==APPLY)){
    o->error=0;o->native_status=0;
    if(id==PING || o->cancel)o->busy=0;
    else if(guard() || *(volatile u8*)0x4c0495c2 || !(o->backup_kind=current_kind())){o->error=1;o->busy=0;}
    else (void)load(o,1,0);
   }else if(source==o->auc_pid && id==0x3c93 && ((u32*)s)[1]==o->tag &&
     (o->phase==APPLYING || o->phase==RESTORING)){
    o->native_status=((u8*)s)[8];
    if(o->phase==RESTORING){
     if(o->native_status || guard() || current_kind()!=o->backup_kind)pin(o,6);
     else{o->phase=IDLE;o->held=0;o->busy=0;}
    }else{
     o->phase=HELD;
     if(o->native_status || guard() || current_kind()!=1){o->error=4;o->cancel=1;}
    }
   }else if(source==o->controller_pid && id==CANCEL){/* flag already visible */}
   else o->ignored++;
   FREE(&s);
  }
  restore_if_ready(o);publish(o);
 }
}
