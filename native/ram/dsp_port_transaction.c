#include "dsp_port_transaction.h"
#define DP_FN(a,t) ((t)(a))
#define DP_CURRENT DP_FN(0x44ca3be9,u32(*)(void))
#define DP_ALLOC DP_FN(0x449a07c1,void*(*)(u32))
#define DP_SEND DP_FN(0x449a0e61,u32(*)(u32,void*,u32))
#define DP_PACKET_FREE DP_FN(0x449a081d,void(*)(void*))
#define DP_RECEIVE DP_FN(0x44ca5df9,void*(*)(u32,const u32*))
#define DP_SIGNAL_FREE DP_FN(0x44ca5315,void(*)(void**))
int dsp_port_transaction(DspPortTransaction *t,u32 kind,u32 enabled){
 u16 *packet,*reply;void *signal=0;u32 current,opcode,filter[2],signal_id;
 if(!t || kind>1 || enabled>1)return -1;
 if(t->uncertain)return -8;
 current=DP_CURRENT();
 if(!current || current!=*(volatile u32*)0x4c0ba0bc ||
    current!=*(volatile u32*)0x4c0496c4){t->status=1;return -1;}
 t->waits=0;t->reply_opcode=0;t->reply_slot=0;t->reply_port=0;
 opcode=kind?0x904:0x902;t->opcode=opcode;
 filter[0]=1;filter[1]=kind?444:445;
 packet=DP_ALLOC(6);if(!packet){t->status=2;return -2;}
 packet[0]=(u16)opcode;packet[1]=0;packet[2]=(u16)enabled;
 t->uncertain=1;t->sends++;
 if(DP_SEND(12,packet,0)){
  DP_PACKET_FREE(packet);t->uncertain=0;t->status=3;return -3;
 }
 /* Re-wait for this SAME request only. Never resend a stop or restart. */
 for(u32 i=0;i<3 && !signal;i++){t->waits++;signal=DP_RECEIVE(500,filter);}
 if(!signal){t->status=4;return -4;}
 signal_id=*(u32*)signal;reply=((u16**)signal)[1];
 if(reply){t->reply_opcode=reply[0];t->reply_slot=reply[1];t->reply_port=reply[2];}
 DP_SIGNAL_FREE(&signal);
 if(reply)DP_PACKET_FREE(reply);
 t->replies++;
 if(signal_id!=filter[1] || !reply || t->reply_opcode!=opcode+1 ||
    t->reply_slot!=0 || t->reply_port!=enabled){t->status=5;return -5;}
 t->uncertain=0;t->status=0;return 0;
}
