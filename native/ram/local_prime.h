/* Native recorder selects the known recording DSP image after MP3 ringback.
 * Uses the hardware-proven v5 recorder acquire/stop-ack/end lifecycle.
 * Half a second is discarded locally. Never end/free a pending recorder. */
typedef struct {void*rec;u32 phase,ticks,session,cancel,failed;} LocalPrime;
#define PRIME_NEW FN(0x45000bbd,void*(*)(void))
#define PRIME_FREE FN(0x45000c2d,int(*)(void*))
#define PRIME_ACQUIRE FN(0x45000939,int(*)(void*))
#define PRIME_ACQUIRED FN(0x45000971,int(*)(void*,void*))
#define PRIME_RECORD FN(0x450009c1,int(*)(void*,const u16*,const u16*,u32))
#define PRIME_STOP FN(0x45000b2d,void(*)(void*))
#define PRIME_END FN(0x45000b45,void(*)(void*))
#define PRIME_DELETE FN(0x451418c5,int(*)(const u16*,const u16*,int*))
enum {PR_NEW,PR_OPENING,PR_RECORDING,PR_STOPPING,PR_SETTLING,PR_DONE};
static void local_prime_release(LocalPrime*p){
 if(p->rec){if(p->session)PRIME_END(p->rec);p->session=0;PRIME_FREE(p->rec);p->rec=0;}
 int error=0;PRIME_DELETE(L"/usb/other",L"codex-prime.amr",&error);
 p->phase=PR_SETTLING;p->ticks=0;
}
static void local_prime_begin(LocalPrime*p){
 int error=0;PRIME_DELETE(L"/usb/other",L"codex-prime.amr",&error);
 p->rec=PRIME_NEW();p->phase=PR_OPENING;p->ticks=0;
 if(!p->rec || PRIME_ACQUIRE(p->rec)){p->failed=1;local_prime_release(p);return;}
 p->session=1;
}
static int local_prime_cancel(LocalPrime*p){
 p->cancel=1;
 if(p->phase==PR_RECORDING){p->phase=PR_STOPPING;p->ticks=0;PRIME_STOP(p->rec);}
 return p->phase==PR_NEW || p->phase==PR_DONE;
}
static void local_prime_tick(LocalPrime*p){
 if(p->phase==PR_NEW || p->phase==PR_DONE)return;
 p->ticks++;
 if(p->phase==PR_RECORDING && (p->cancel || p->ticks>=20)){
  p->phase=PR_STOPPING;p->ticks=0;PRIME_STOP(p->rec);
 }else if(p->phase==PR_SETTLING && p->ticks>=20)p->phase=PR_DONE;
 else if((p->phase==PR_OPENING || p->phase==PR_STOPPING) && p->ticks>=200){
  p->failed=1;p->cancel=1; /* Retain object until the real acknowledgement. */
 }
}
static int local_prime_event(LocalPrime*p,u32 event,void*data){
 const u16*h=data;
 if(p->phase==PR_OPENING && (event==0x37b3 || (event==0x37ac && h && h[1]==16))){
  if(PRIME_ACQUIRED(p->rec,data)){p->failed=1;local_prime_release(p);return 1;}
  if(p->cancel){local_prime_release(p);return 1;}
  if(PRIME_RECORD(p->rec,L"codex-prime.amr",L"/usb/other",65536)){
   p->session=0;p->failed=1;local_prime_release(p);return 1;
  }
  p->phase=PR_RECORDING;p->ticks=0;return 1;
 }
 if((p->phase==PR_RECORDING || p->phase==PR_STOPPING) &&
    (event==0x37b0 || (event==0x37ab && h && h[1]==3))){local_prime_release(p);return 1;}
 return 0;
}
static int local_prime_ready(LocalPrime*p){
 if(p->phase==PR_NEW)local_prime_begin(p);
 if(p->failed)return -1;
 return p->phase==PR_DONE;
}
