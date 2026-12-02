/* Replaceable GUI: it owns no Bluetooth callbacks, queues or audio objects.
 * A published session is boot-lifetime storage. Reopen reuses its four workers
 * only after terminal cleanup; never allocate another set for this key.
 */
#include "conversation_exports.h"
#include "firmware.h"
#include "conversation_screen_identity.h"
#define CURRENT FN(0x4418fdf0,u32(*)(void))
#define BID FN(0x4418fe28,u32(*)(u32))
#define GET FN(0x44149d27,u32(*)(u32,const char*))
#define SET FN(0x44149d3b,u32(*)(u32,const char*,u32))
typedef struct {
    u32 magic,size;
    ConversationExports exports;
    ConversationOwner owner;
} Session;
typedef struct {Session*session;u32 attempted,stopping,error;} Screen;
static int live(const ConversationOwner*c){
    return (c->phase!=CONV_DONE && c->phase!=CONV_PINNED) || c->restart_requested;
}
static Session*start(u32*error){
    *error=1;
    u32 pid=CURRENT(),bid=BID(pid);
    if(!pid || !bid || bid==~0u)return 0;
    u32 existing=GET(bid,CONVERSATION_SESSION_KEY);
    if(existing){
        if(existing<0x4c000000u || existing>0x4e000000u-sizeof(Session) || (existing&3))return 0;
        Session*s=(Session*)existing;ConversationExports checked;
        if(s->magic!=0x43564331 || s->size!=sizeof(*s) || s->owner.ui_pid!=pid ||
           s->owner.phase!=CONV_DONE || s->owner.restart_requested ||
           conversation_validate(&s->owner,&checked) || checked.create!=s->exports.create ||
           checked.request!=s->exports.request)return 0;
        if(checked.request(&s->owner,CONV_RESTART)){*error=6;return 0;}
        *error=0;return s;
    }
    Session*s=ALLOC(sizeof(*s),1,5);
    if(!s){*error=2;return 0;}
    u32 address=(u32)s;
    if(address<0x4c000000u || address>0x4e000000u-sizeof(*s) || (address&3)){FREE(s);return 0;}
    for(u32 i=0;i<sizeof(*s);i++)((u8*)s)[i]=0;
    if(conversation_resolve(&s->owner,&s->exports)){FREE(s);*error=3;return 0;}
    s->magic=0x43564331;s->size=sizeof(*s);
    /* Publish before CREATE. Never free or repeat after ambiguous SET/GET. */
    (void)SET(bid,CONVERSATION_SESSION_KEY,address);
    if(GET(bid,CONVERSATION_SESSION_KEY)!=address){*error=4;return 0;}
    if(s->exports.create(&s->owner)){*error=5;return s;}
    *error=0;return s;
}
static void stop(Screen*s){
    if(s->stopping)return;
    s->stopping=1;
    if(s->session && s->session->owner.pid && live(&s->session->owner))
        (void)s->session->exports.request(&s->session->owner,CONV_STOP);
}
static const u16*label(const Screen*s){
    if(s->error)return L"Call unavailable";
    if(!s->session)return L"Call unavailable";
    if(s->stopping && s->session->owner.phase<CONV_STOP_DSP)return L"Ending call";
    if(s->session->owner.restart_requested)return L"Starting Bluetooth";
    switch(s->session->owner.phase){
    case CONV_NEW:case CONV_INIT:case CONV_REARM_HF:case CONV_REARM_DSP:return L"Starting Bluetooth";
    case CONV_LISTEN:return L"Waiting for Mac";
    case CONV_AUDIO:case CONV_ROUTE:case CONV_DSP:return L"Connecting audio";
    case CONV_TALK:return L"Codex voice call";
    case CONV_DONE:return L"Call ended";
    case CONV_PINNED:return L"Audio cleanup held";
    default:return L"Ending call";
    }
}
int module_entry(const RamApi*a,void*state,u32 event,void*data){
    Screen*s=state;
    if(!a || a->version<3 || !a->title || !a->timer || !s)return -1;
    if(event==RAM_START){
        if(!s->attempted){s->attempted=1;s->session=start(&s->error);}
        a->title(a->context,label(s));
        if(s->error)return -1;
        a->timer(a->context,500);
    }else if(event==RAM_STOP){
        stop(s);
        /* Existing resident API keeps the Book/timer alive in STOPPING. It
         * publishes READY/closed only after this module returns zero. Thus
         * AT state remains a cleanup proof even after Back sets open=0. */
        int pending=s->session && s->session->owner.pid && s->session->owner.phase!=CONV_DONE;
        a->timer(a->context,pending?500:0);return pending;
    }else if(event==RAM_TICK){
        if(s->session && !s->stopping && live(&s->session->owner)){
            if(s->session->exports.request(&s->session->owner,CONV_HEARTBEAT))stop(s);
        }
        a->title(a->context,label(s));
        /* Keep displaying cleanup progress after a Mac stop. Only heartbeat
         * stops; the GUI remains available to confirm terminal cleanup. */
        int pending=s->stopping && s->session && s->session->owner.pid && s->session->owner.phase!=CONV_DONE;
        if(pending || (s->session && live(&s->session->owner)))a->timer(a->context,500);
        return pending;
    }else if(event==RAM_MESSAGE){
        RamMessage*m=data;
        if(!m || m->request_size!=1 || m->request[0]>11 || !s->session)return -1;
        if(m->request[0]==1)stop(s);
        const ConversationOwner*c=&s->session->owner;
        if(m->request[0]==10){
            /* Cached route-worker publication includes the guard and codec
             * state at its last transition (including a pinned refusal). */
            const RouteOwner*r=&c->route;u32 seq=r->sequence;
            __asm__ volatile("" ::: "memory");
            _Static_assert(sizeof(r->snapshot)<=sizeof(m->response),"Route snapshot fits reply");
            if(!(seq&1))for(u32 i=0;i<sizeof(r->snapshot);i++)m->response[i]=((const volatile u8*)r->snapshot)[i];
            __asm__ volatile("" ::: "memory");
            if((seq&1) || seq!=r->sequence){
                /* Diagnostic contention must not abort a live call. */
                for(u32 i=0;i<sizeof(r->snapshot);i++)m->response[i]=i<4?255:0;
            }
            m->response_size=sizeof(r->snapshot);return 0;
        }
        if(m->request[0]==11){
            /* Read-only RAM evidence. Saved versus current identity and all
             * five route values; never call a provider or touch DSP/MMIO. */
            const RouteOwner*r=&c->route;
            const volatile u8*k=(const volatile u8*)0x4c0489e9;
            const volatile u8*v=(const volatile u8*)0x4c048797;
            u32 values[]={r->identity[0],r->identity[1],r->identity[2],r->identity[3],
                r->backup[0],r->backup[1],r->backup[2],r->backup[3],r->backup[4],
                r->expected[0],r->expected[1],r->expected[2],r->expected[3],r->expected[4],
                *(volatile u8*)0x4c0495ca,*(volatile u32*)0x4c0495cc,
                *(volatile u16*)0x4c0495d0,*(volatile u32*)0x4c0495d4,
                (k[184]>>6)&3,(k[184]>>3)&7,v[0]>>2,v[1],(k[196]>>2)&1,
                *(volatile u32*)0x4c04a748,*(volatile u32*)0x4c04a74c,
                *(volatile u8*)0x4c0495c2,*(volatile u8*)0x4c04a741,
                v[27],v[29],*(volatile u8*)0x4c04a738,*(volatile u8*)0x4c0495db};
            _Static_assert(sizeof(values)<=sizeof(m->response),"Route details fit reply");
            for(u32 i=0;i<sizeof(values);i++)m->response[i]=((const u8*)values)[i];
            m->response_size=sizeof(values);return 0;
        }
        if(m->request[0]==9){
            for(u32 i=0;i<sizeof(c->shared_audio);i++)
                m->response[i]=((const u8*)c->shared_audio)[i];
            m->response_size=sizeof(c->shared_audio);return 0;
        }
        if(m->request[0]==8){
            /* Fixed PID from the captured second path, same PCB validation
             * as stock 4417a038/44186d88. No native process API calls. */
            for(u32 i=0;i<64;i++)m->response[i]=0;
            u32 table=*(const volatile u32*)0x4c0b60c0,pcb=0,name=0,valid=0;
            if(table>=0x4c000000 && table<0x4dfff000 && !(table&3))
                pcb=((const volatile u32*)table)[226];
            if(pcb>=0x4c000000 && pcb<0x4dfff000 && !(pcb&3) &&
               *(const volatile u16*)pcb==0x5718 && *(const volatile u16*)(pcb+4)==1){
                valid=1;name=*(const volatile u32*)(pcb+64);
                if((name>=0x44140000 && name<0x455fffd0) ||
                   (name>=0x4c000000 && name<0x4dfff000)){
                    for(u32 i=0;i<47;i++){
                        u8 ch=((const volatile u8*)name)[i];if(ch<32 || ch>126)break;
                        m->response[16+i]=ch;
                    }
                }
            }
            u32 values[]={65762,valid,pcb,name};
            for(u32 i=0;i<16;i++)m->response[i]=((const u8*)values)[i];
            m->response_size=64;return 0;
        }
        if(m->request[0]>=6){
            u32 offset=(m->request[0]-6)*100;
            for(u32 i=0;i<100;i++)m->response[i]=c->stop_paths[offset+i];
            m->response_size=100;return 0;
        }
        if(m->request[0]==5){
            for(u32 i=0;i<sizeof(c->stop_snapshot);i++)
                m->response[i]=((const u8*)c->stop_snapshot)[i];
            m->response_size=sizeof(c->stop_snapshot);return 0;
        }
        if(m->request[0]==4){
            /* Native firmware RAM flags, not hardware registers. Reading
             * these cannot send AUC/DSP commands or change the audio path. */
            const volatile u8*slots=(const volatile u8*)0x4c04966c;
            const BtHfOwner*h=&c->hf;
            u32 values[]={c->phase,c->error,c->stop_requested,c->wait_phase,
              c->ui_ticks,c->keepalive,h->cancel,h->bridge_close_requested,
              h->bridge_sco_stop,h->record.error,h->record.service.error,
              h->incoming.error,h->guard.error,h->audio.error,
              c->route.error,c->route.native_status,c->route.phase,c->route.held,
              *(volatile u8*)0x4c0495c2,*(volatile u8*)0x4c04a738,
              *(volatile u8*)0x4c0495db,slots[3],slots[4],slots[5],slots[6],
              slots[7],slots[9],slots[16],*(volatile u8*)(0x4c0489e9+196),
              c->dsp.audio.active,c->dsp.phase,c->dsp.error};
            _Static_assert(sizeof(values)<=sizeof(m->response),"Path snapshot fits reply");
            for(u32 i=0;i<sizeof(values);i++)m->response[i]=((const u8*)values)[i];
            m->response_size=sizeof(values);return 0;
        }
        if(m->request[0]==3){
            /* Cached RAM diagnostics only. No DSP/MMIO reads or provider
             * calls; fields may change during this non-atomic snapshot. */
            const DspBridgeSession*d=&c->dsp;
            const AucDispatchOwner*o=&d->audio;
            u32 values[]={d->phase,d->error,d->pending,d->seen,d->callback_result,
              d->lease.phase,o->active,o->busy,o->monitor_dirty,o->monitor_writes,
              o->pause_used,o->port.uncertain,o->port.sends,o->port.replies,
              o->port.status,o->port.opcode,o->port.reply_opcode,
              o->sample[0],o->sample[1],o->sample[2],o->sample[3],
              o->sample[4],o->sample[5],o->sample[6],o->sample[7],
              o->monitor_io[0],o->monitor_io[1],o->monitor_io[2],
              o->callback_pid,o->bluetooth_pid,d->stop_requested,d->idle_ticks};
            _Static_assert(sizeof(values)<=sizeof(m->response),"DSP snapshot fits reply");
            for(u32 i=0;i<sizeof(values);i++)m->response[i]=((const u8*)values)[i];
            m->response_size=sizeof(values);return 0;
        }
        if(m->request[0]==2){
            /* Pure snapshot: no DTE calls, credit changes or audio operations. */
            const BtDte*d=&c->hf.dte;
            u32 values[]={d->opens,d->closes,d->rx_bytes,d->tx_bytes,
              d->errors,d->flow_events,d->last_flow,d->slot[6],
              (u32)(int)(short)(d->slot[5]>>16),c->hf.hf.tx_size,
              c->hf.hf.error,d->last_size,d->context[0],d->claimed,
              c->hf.incoming.phase,c->hf.peer.connection};
            for(u32 i=0;i<sizeof(values);i++)m->response[i]=((const u8*)values)[i];
            m->response_size=sizeof(values);return 0;
        }
        u32 values[]={s->error,s->stopping,c->phase,c->error,c->pid,c->hf.busy,
          c->dsp.phase,c->route.phase,c->hf.audio.phase,c->hf.sco.phase,
          c->hf.hf.phase,c->hf.record.phase};
        for(u32 i=0;i<sizeof(values);i++)m->response[i]=((const u8*)values)[i];
        m->response_size=sizeof(values);
        return 0;
    }
    /* Resident forward_audio also interprets zero as STOP completion. Stock
     * audio events must not release the Book before the same terminal proof. */
    return s->stopping && s->session && s->session->owner.pid && s->session->owner.phase!=CONV_DONE;
}
