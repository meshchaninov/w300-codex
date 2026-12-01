#include "api.h"
/* Read only fixed RAM globals. No OS calls, asynchronous work or register IO. */
static const u32 addresses[]={0x4c0ba03c,0x4c0ba014,0x4c03a0f8,0x4c04e47c,
    0x4c0b8218,0x4c0b821c,0x4c0ab360,0x4c04b580};
int module_entry(const RamApi*a,void*state,u32 event,void*data){
    u32*s=state,i;if(!a || a->version<3 || !s)return -1;
    if(event==RAM_START){
        for(i=0;i<24;i++)s[i]=0;
        for(i=0;i<8;i++)s[i]=*(const volatile u32*)addresses[i];
        /* Stock4417a038 validates generation at PCB+4 and process magic5718.
         * Stock44186d88 gets a process name from PCB+64. Fixed known PID only. */
        u32 table=*(const volatile u32*)0x4c0b60c0,pcb=0,name=0;
        s[8]=65779;
        if(table>=0x4c000000 && table<0x4dfff000 && !(table&3))
            pcb=((const volatile u32*)table)[243];
        s[9]=pcb;
        if(pcb>=0x4c000000 && pcb<0x4dfff000 && !(pcb&3) &&
           *(const volatile u16*)pcb==0x5718 && *(const volatile u16*)(pcb+4)==1){
            s[11]=1;name=*(const volatile u32*)(pcb+64);s[10]=name;
            if((name>=0x44140000 && name<0x45600000) || (name>=0x4c000000 && name<0x4dfff000)){
                for(i=0;i<47;i++){
                    u8 c=((const volatile u8*)name)[i];if(c<32 || c>126)break;
                    ((u8*)s)[48+i]=c;
                }
            }
        }
        a->title(a->context,L"BT process snapshot");
    }else if(event==RAM_MESSAGE){
        RamMessage*m=data;if(!m || m->request_size!=1 || m->request[0]>6)return -1;
        const volatile u8 *src=(const u8*)s;
        if(m->request[0]){
            if(!s[11] || *(const volatile u16*)(s[9]+4)!=1 || *(const volatile u16*)s[9]!=0x5718)return -1;
            if(m->request[0]<=2)src=(const volatile u8*)(s[9]+96*(m->request[0]-1));
            else {
                /* Application dispatcher44b731d8 indexes its context by low
                 * PID byte; only the verified BTHANDSFREE process is read. */
                u32 ctx=*(const volatile u32*)(0x4c05beac+243*4),obj,vt;
                if(ctx<0x4c000000 || ctx>=0x4dfff000 || (ctx&3))return -1;
                for(i=0;i<44;i++)m->response[i]=((const volatile u8*)ctx)[i];
                obj=((const volatile u32*)ctx)[m->request[0]==4?5:3];
                if(obj<0x4c000000 || obj>=0x4dfff000 || (obj&3))return -1;
                if(m->request[0]>=5){
                    u32 common=((const volatile u32*)obj)[1];
                    if(common<0x4c000000 || common>=0x4dfff000 || (common&3))return -1;
                    if(m->request[0]==6)common=*(const volatile u32*)common;
                    if(common<0x4c000000 || common>=0x4dfff000 || (common&3))return -1;
                    for(i=0;i<96;i++)m->response[i]=((const volatile u8*)common)[i];
                    m->response_size=96;return 0;
                }
                vt=*(const volatile u32*)obj;
                if(vt<0x44140000 || vt>=0x45600000 || (vt&3))return -1;
                for(i=0;i<52;i++)m->response[44+i]=((const volatile u8*)vt)[i];
                m->response_size=96;return 0;
            }
        }
        for(i=0;i<96;i++)m->response[i]=src[i];
        m->response_size=96;
    }
    return 0;
}
