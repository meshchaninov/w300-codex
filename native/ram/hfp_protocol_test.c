/* RAM harness for the portable HFP engine. No Bluetooth or audio side effects. */
#include "hfp_hf.h"
typedef char state_fits_package[(sizeof(Hf)<=1024)?1:-1];
__attribute__((section(".text.entry")))
int module_entry(const RamApi *api,void *state,u32 event,void *payload){
    Hf *h=state;
    if(event==RAM_START){
        if(api->version<2)return -1;
        hf_begin(h);api->title(api->context,L"HF protocol test");
    }else if(event==RAM_MESSAGE){
        RamMessage *m=payload;u32 n;
        if(!m->request_size)return -1;
        if(m->request[0]==0 && m->request_size==1)hf_begin(h);
        else if(m->request[0]==1)hf_feed(h,m->request+1,m->request_size-1);
        else if(m->request[0]==2 && m->request_size==3)hf_tick(h,(u32)m->request[1]+256u*m->request[2]);
        else return -1;
        n=hf_take(h,m->response+6);
        m->response[0]=(u8)h->phase;m->response[1]=(u8)h->error;
        m->response[2]=h->call;m->response[3]=h->setup;m->response[4]=h->held;
        m->response[5]=(u8)n;m->response_size=6+n;
    }else if(event==RAM_STOP){hf_stop(h);api->title(api->context,L"HF test stopped");}
    return 0;
}
