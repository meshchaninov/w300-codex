/* Fixed attachment to the separately tested persistent route owner. */
#define CODEX_ROUTE_TYPES_ONLY
#include "route_owner.h"
#undef CODEX_ROUTE_TYPES_ONLY
#include "route_descriptor.h"
typedef struct {u32 magic,crc,size,code;RouteOwner owner;} RouteCapsule;
static RouteCapsule *route_attach(void){
 u32 bid=BID(CURRENT());if(!bid || bid==~0u)return 0;
 u32 p=GET_ENV(bid,ROUTE_KEY);if(!p || p==~0u || (p&3))return 0;
 RouteCapsule*c=(RouteCapsule*)p;
 if(c->magic!=ROUTE_MAGIC || c->crc!=ROUTE_CRC || c->size!=ROUTE_IMAGE_SIZE ||
    c->code!=(((u32)(c+1)+31)&~31u) || !c->owner.pid)return 0;
 return c;
}
#ifdef CODEX_PCM_BRIDGE
static int route_ready(void){
 RouteCapsule*c=route_attach();
 return c && c->owner.phase==2 && c->owner.held && c->owner.busy && !c->owner.cancel && !c->owner.error &&
  *(volatile u8*)0x4c0495c2==1 && (*(volatile u8*)(0x4c0489e9+184)&0xf8)==0x90 &&
  (*(volatile u8*)(0x4c0489e9+205)&15)==6
#ifdef CODEX_ROUTE_PCM_LINE
  && !(*(volatile u8*)(0x4c0489e9+196)&4)
#endif
  ;
}
#endif
static void route_cancel(void){
 RouteCapsule*c=route_attach();
 if(c)FN(c->code+ROUTE_CANCEL,void(*)(RouteOwner*))(&c->owner);
}
static int route_message(Module*m,RamMessage*msg){
 RouteCapsule*c=route_attach();u32 values[ROUTE_WORDS];if(!c)return -1;
 if(msg->request[0]==63 && FN(c->code+ROUTE_PROBE,int(*)(RouteOwner*,u32))(&c->owner,0))return -1;
 if(msg->request[0]==61){
  if(m->capsule->owner.audio.phase!=AP_OPEN || m->capsule->owner.sco.phase!=SCO_OPEN ||
     m->capsule->owner.hf.phase!=HF_READY || m->capsule->owner.cancel)return -1;
  if(FN(c->code+ROUTE_PROBE,int(*)(RouteOwner*,u32))(&c->owner,1))return -1;
 }
 if(msg->request[0]==62)route_cancel();
 if(FN(c->code+ROUTE_SNAPSHOT,int(*)(RouteOwner*,u32*))(&c->owner,values))return -1;
 for(u32 i=0;i<ROUTE_WORDS;i++)((u32*)msg->response)[i]=values[i];
 ((u32*)msg->response)[ROUTE_WORDS]=c->owner.pid;((u32*)msg->response)[ROUTE_WORDS+1]=c->code;
 ((u32*)msg->response)[ROUTE_WORDS+2]=ROUTE_CRC;msg->response_size=(ROUTE_WORDS+3)*4;return 0;
}
