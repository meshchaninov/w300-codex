/* Diagnostic wrapper around the unchanged, verified voice cycle.
 * Only reads selected audio-manager globals. No SCO or route writes.
 */
#define module_entry voice_module_entry
#include "voice.c"
#undef module_entry
typedef struct { App voice; u32 seen; u8 rows[10][96]; } Trace;
_Static_assert(sizeof(Trace)<=4096,"Trace must fit existing RAM state slot");
static void sample(Trace *t,u32 event){
    u32 i,index=t->voice.done?9:t->voice.phase;
    u8 *p;
    if(index>9)return;
    p=t->rows[index];t->seen|=1u<<index;
    ((u32*)p)[0]=index;((u32*)p)[1]=event;
    ((u32*)p)[2]=t->voice.turn;((u32*)p)[3]=t->seen;
    for(i=0;i<32;i++)p[16+i]=((const volatile u8*)0x4c04966c)[i];
    for(i=0;i<44;i++)p[48+i]=((const volatile u8*)0x4c04a670)[i];
    p[92]=*(const volatile u8*)0x4c0495c1;
    p[93]=*(const volatile u8*)0x4c0495c2;
    p[94]=*(const volatile u8*)0x4c0495db;
    p[95]=*(const volatile u8*)0x4c04a73e;
}
__attribute__((section(".text.module_entry")))
int module_entry(const RamApi *api,void *state,u32 event,void *data){
    Trace *t=state;int result;u32 i,index;RamMessage *m=data;
    sample(t,event);
    if(event==RAM_MESSAGE && m && m->request_size==8 && ((const u32*)m->request)[0]==4){
        index=((const u32*)m->request)[1];
        if(index>9)return -1;
        m->response_size=0;
        if(t->seen&(1u<<index)){
            for(i=0;i<96;i++)m->response[i]=t->rows[index][i];
            m->response_size=96;
        }
        return 0;
    }
    if(event==RAM_TICK && t->voice.phase==PLAYING){
        /* End the single diagnostic turn through the proven STOP handler. */
        result=voice_module_entry(api,&t->voice,RAM_STOP,0);
        api->title(api->context,L"Audio trace done");
    }else result=voice_module_entry(api,&t->voice,event,data);
    sample(t,event);return result;
}
