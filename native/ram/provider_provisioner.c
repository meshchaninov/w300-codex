/* Installs code only. Never creates a worker or invokes a provider export. */
#include "resident_provider.h"
#include "provider_spec.h"
#include "provider_image.h"
typedef struct {u32 attempted,status,code,kind,size;} State;
int module_entry(const RamApi*a,void*state,u32 event,void*data){
    State*s=state;
    if(event==RAM_START && !s->attempted){
        s->attempted=1;s->kind=provider_spec.kind;s->size=provider_spec.size;
        ResidentProvider*p=resident_provider_install(&provider_spec,provider_image,&s->status);
        s->code=p?p->code:0;
        a->title(a->context,p?L"RAM code ready":L"RAM code unavailable");
    }else if(event==RAM_MESSAGE){
        RamMessage*m=data;
        if(!m || m->request_size!=1 || m->request[0])return -1;
        for(u32 i=0;i<5;i++)((u32*)m->response)[i]=((u32*)s)[i];
        m->response_size=20;
    }
    return 0;
}
