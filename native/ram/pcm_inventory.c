#include "api.h"
/* Fixed RAM addresses only. No hardware reads/writes, Bluetooth requests,
 * microphone, timers, asynchronous callbacks or persistent allocations. */
typedef struct { u8 bytes[120]; } State;
_Static_assert(sizeof(State)==120,"PCM inventory ABI");
int module_entry(const RamApi *api,void *state,u32 event,void *data){
    State *s=state;u32 i;
    if(!api || api->version<3 || !s)return -1;
    if(event==RAM_START){
        ((u32*)s->bytes)[0]=0x314d4350;
        ((u32*)s->bytes)[1]=119;
        /* C0..D0: 17 cached entries. The following RAM is not this table. */
        for(i=0;i<51;i++)s->bytes[8+i]=((const volatile u8*)0x4c048a91)[i];
        for(;i<60;i++)s->bytes[8+i]=0;
        for(i=0;i<44;i++)s->bytes[68+i]=((const volatile u8*)0x4c04a670)[i];
        for(i=0;i<5;i++)s->bytes[112+i]=((const volatile u8*)0x4c04b2ed)[i];
        s->bytes[117]=*(const volatile u8*)0x4c0495c2;
        s->bytes[118]=*(const volatile u8*)0x4c0495db;
        s->bytes[119]=*(const volatile u8*)0x4c04a73e;
        api->title(api->context,L"PCM state captured");
    }else if(event==RAM_MESSAGE){
        RamMessage *m=data;
        if(!m || m->request_size!=1 || m->request[0])return -1;
        for(i=0;i<120;i++)m->response[i]=s->bytes[i];
        m->response_size=120;
    }
    return 0;
}
