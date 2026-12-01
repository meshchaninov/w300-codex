/* Fixed read-only APF cache. Does not load profiles, touch files or start audio. */
#include "api.h"
__attribute__((section(".text.module_entry")))
int module_entry(const RamApi *api,void *state,u32 event,void *data){
    (void)state;
    if(api->version<1)return -1;
    if(event==RAM_START)api->title(api->context,L"Reading audio profiles");
    if(event==RAM_MESSAGE){
        RamMessage *m=data;u32 i,slot,page,offset,n;const volatile u8 *p;
        if(!m || m->request_size!=8)return -1;
        m->response_size=0;
        slot=((const u32*)m->request)[0];page=((const u32*)m->request)[1];
        if(slot==2 && !page){
            for(i=0;i<32;i++)m->response[i]=((const volatile u8*)0x4c04a738)[i];
            m->response_size=32;return 0;
        }
        if(slot>=2 || page>=36 || *(const volatile u8*)0x4467b885!=2)return -1;
        /* Native AUC open path count. Read this cache only while audio idle. */
        if(*(const volatile u8*)0x4c0495c2)return -1;
        offset=page*128;n=4590-offset;if(n>128)n=128;
        p=(const volatile u8*)(0x4c04bbb8+slot*4590+offset);
        for(i=0;i<n;i++)m->response[i]=p[i];
        m->response_size=n;return 0;
    }
    return 0;
}
