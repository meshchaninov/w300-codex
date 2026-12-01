#include "conversation_exports.h"
#include "resident_provider.h"
#include "conversation_manifest.h"
#define EP(p,name,type) ((type)((p)->code+(name)))
static int exports(ConversationApi*api,ConversationExports*out){
    ResidentProvider*h=resident_provider_find(&hf_spec);
    ResidentProvider*d=resident_provider_find(&dsp_spec);
    ResidentProvider*r=resident_provider_find(&route_spec);
    ResidentProvider*o=resident_provider_find(&owner_spec);
    if(!h || !d || !r || !o)return -1;
    ConversationApi expected={
        EP(d,DSP_EXPORT_CREATE,int(*)(DspBridgeSession*)),
        EP(d,DSP_EXPORT_REQUEST,int(*)(DspBridgeSession*,u32)),
        EP(r,ROUTE_EXPORT_PROBE,int(*)(RouteOwner*,u32)),
        EP(r,ROUTE_EXPORT_CANCEL,void(*)(RouteOwner*)),
        EP(h,HF_EXPORT_PROBE,int(*)(BtHfOwner*,u32)),
        EP(h,HF_EXPORT_BIND,int(*)(BtHfOwner*,DspBridgeSession*,RouteOwner*)),
        EP(h,HF_EXPORT_AUDIO,int(*)(BtHfOwner*,u32)),
        EP(h,HF_EXPORT_CANCEL,void(*)(BtHfOwner*)),
        EP(h,HF_EXPORT_PREPARE,void(*)(BtScoGuard*))
    };
    *api=expected;
    out->create=EP(o,OWNER_EXPORT_CREATE,int(*)(ConversationOwner*));
    out->request=EP(o,OWNER_EXPORT_REQUEST,int(*)(ConversationOwner*,u32));
    return 0;
}
int conversation_resolve(ConversationOwner*c,ConversationExports*out){
    if(!c || !out)return -1;
    out->create=0;out->request=0;
    /* Never replace the exports or storage of a running/retained process. */
    for(u32 i=0;i<sizeof(*c);i++)if(((const u8*)c)[i])return -1;
    return exports(&c->api,out);
}
int conversation_validate(const ConversationOwner*c,ConversationExports*out){
    if(!c || !out)return -1;
    out->create=0;out->request=0;
    ConversationApi expected;ConversationExports resolved;
    if(exports(&expected,&resolved))return -1;
    for(u32 i=0;i<sizeof(expected);i++)
        if(((const u8*)&c->api)[i]!=((const u8*)&expected)[i])return -1;
    *out=resolved;return 0;
}
