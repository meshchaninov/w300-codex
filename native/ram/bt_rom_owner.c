#include "bt_rom_owner.h"
#define F(a,t) ((t)(a))
#define ALLOC F(0x4418fcdc,void*(*)(u32,u32))
#define RECEIVE F(0x4418fcf8,void*(*)(const u32*))
#define SEND F(0x4418fce8,void(*)(void**,u32))
#define SENDER F(0x4418fd38,u32(*)(void**))
#define FREE F(0x4418fd08,void(*)(void**))
#define CURRENT F(0x4418fdf0,u32(*)(void))
#define CREATE F(0x4418fdd4,u32(*)(u32,const char*,void(*)(void),u32,u8,u32,u32,void*,u16,u32))
#define START F(0x4418fff4,void(*)(u32))
#define BARRIER() __asm__ volatile("" ::: "memory")
enum {INIT=0x43445810,READ=0x43445811,CANCEL=0x43445812,PING=0x43445813};
typedef struct {u32 id;BtRadioOwner *owner;} Init;
static int allowed(u32 a){return !(a&3) && (a<=0x47fbc || (a>=0x010004d8 && a<=0x010005f0) || a==0x01001040 || a==0x01001080 || a==0x0100516c
#ifdef CODEX_BT_ROM_CLOCK_DIAGNOSTICS
 || a==0x01000a20 || a==0x01000f40 || a==0x0100549c
#endif
#ifdef CODEX_BT_ROM_BOARD_DIAGNOSTICS
 || a==0x01009284
#endif
 );}
static int matches(void){return *(volatile u32*)0x44c0715c==0xb082b5fa &&
 *(volatile u32*)0x44c07208==0x3e0c && *(volatile u32*)0x4494896c==0x3eb1;}
static int send(BtRadioOwner *o,u32 id){void *s=ALLOC(4,id);if(!s)return -1;SEND(&s,o->pid);return 0;}
int bt_radio_probe(BtRadioOwner *o,u32 read){
 Init *s;u32 pid;
 if(!o || read>1 || o->busy || o->generation>=65535 || (read && !allowed(o->address)) || !matches())return -1;
 if(!o->pid){
  o->bluetooth_pid=*(volatile u32*)0x4c0ba03c;
  if(!o->bluetooth_pid || o->bluetooth_pid==~0u)return -1;
  o->controller_pid=CURRENT();s=ALLOC(sizeof(*s),INIT);if(!s)return -1;s->owner=o;
  pid=CREATE(0,"CodexBtRead",bt_radio_entry,16384,30,0,0,0,0,0);
  if(!pid || pid==~0u){FREE((void**)&s);return -1;}
  o->pid=pid;BARRIER();START(pid);SEND((void**)&s,pid);
 }
 if(CURRENT()!=o->controller_pid)return -1;
 o->generation++;o->busy=1;o->cancel=0;BARRIER();
 if(send(o,read?READ:PING)){o->busy=0;return -1;}return 0;
}
void bt_radio_cancel(BtRadioOwner *o){
 if(!o || !o->pid || !o->busy || o->cancel)return;
 o->cancel=1;BARRIER();(void)send(o,CANCEL);
}
int bt_radio_snapshot(BtRadioOwner *o,u32 *out){
 u32 before,i;if(!o || !out)return -1;before=o->sequence;BARRIER();if(before&1)return -1;
 for(i=0;i<26;i++){out[i]=o->snapshot[i];}
 BARRIER();if(before!=o->sequence)return -1;
 out[6]=o->busy;out[7]=o->cancel;return 0;
}
void bt_radio_main(void){
 static const u32 first[]={1,INIT},all[]={0};
 void *s=RECEIVE(first);BtRadioOwner *o=((Init*)s)->owner;
 u32 v[26],i,source,id,pending=0,base=0;FREE(&s);
 for(i=0;i<26;i++)v[i]=0;
 for(;;){
  s=RECEIVE(all);source=SENDER(&s);id=*(u32*)s;
  if(source==o->controller_pid && o->busy && !pending && (id==PING || id==READ)){
   for(i=0;i<26;i++)v[i]=0;
   v[1]=0x48000000u|(o->generation<<6);
   v[24]=base=o->address;
   if(id==PING || o->cancel){v[4]=2;o->busy=0;}
   else{
    u32 request[2]={1,v[1]};int r;
    /* FD10 Read_Memory: verified native ROM handler23c28.
     * Low ROM or fixed vendor/PCM RAM diagnostics only; never MMIO/writes. */
    const u8 payload[]={(u8)base,(u8)(base>>8),(u8)(base>>16),(u8)(base>>24),64};
    if(!allowed(base)){v[2]=0xfe;o->busy=0;goto publish;}
    r=F(0x44c0715d,int(*)(const u32*,u16,u8,const u8*,u8,u8*,u8*))
       (request,0x0110,0x3f,payload,sizeof(payload),0,0);
    if(r==1){pending=1;v[0]=1;}
    else{v[2]=(u32)r;o->busy=0;}
   }
  }else if(source==o->bluetooth_pid && id==0x3eb1 && pending && ((u32*)s)[1]==v[1]){
   const u8 *b=s;v[2]=b[8];v[25]=b[8]|(u32)b[265]<<8|(u32)b[10]<<16;
   if(!v[2] && (b[265]!=65 || b[10]))v[2]=b[10]?b[10]:0xff;
   if(!v[2]){
    for(i=0;i<64;i++)((u8*)(v+8))[i]=b[11+i];
    v[3]=64;
   }
   v[4]=o->cancel?3:1;v[0]=0;pending=0;o->busy=0;
  }else if(!(source==o->controller_pid && id==CANCEL))v[5]++;
 publish:
  FREE(&s);
  o->sequence++;BARRIER();for(i=0;i<26;i++)o->snapshot[i]=v[i];BARRIER();o->sequence++;
 }
}
