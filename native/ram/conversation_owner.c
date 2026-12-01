/* Offline, boot-lifetime coordinator. All provider requests run in this
 * process, never in the GUI or AT callback. Native provider objects are
 * embedded here and outlive the replaceable display module.
 */
#include "conversation_owner.h"
#include "auc_shared_path.h"
#define F(a,t) ((t)(a))
#define CURRENT F(0x4418fdf0,u32(*)(void))
#define ALLOC F(0x4418fcdc,void*(*)(u32,u32))
#define SEND F(0x4418fce8,void(*)(void**,u32))
#define RECEIVE F(0x4418fcf8,void*(*)(const u32*))
#define WAIT F(0x44ca5df9,void*(*)(u32,const u32*))
#define SENDER F(0x4418fd38,u32(*)(void**))
#define FREE F(0x4418fd08,void(*)(void**))
#define CREATE F(0x4418fdd4,u32(*)(u32,const char*,void(*)(void),u32,u8,u32,u32,void*,u16,u32))
#define START F(0x4418fff4,void(*)(u32))
enum { INIT=0x43445810,CONTROL=0x43564f11 };
typedef struct {u32 id;ConversationOwner*owner;} Init;
static void phase(ConversationOwner*c,u32 value){c->phase=value;c->ticks=0;c->stable=0;}
static void pin(ConversationOwner*c,u32 error){
    c->wait_phase=error==2?c->phase:0;c->error=error;phase(c,CONV_PINNED);
}
static int complete_api(const ConversationOwner*c){
    return c->api.dsp_create && c->api.dsp_request && c->api.route_probe &&
        c->api.route_cancel && c->api.hf_probe && c->api.hf_bind &&
        c->api.hf_audio && c->api.hf_cancel && c->api.guard_prepare;
}
static int route_idle(const RouteOwner*r){
    return !r->phase && !r->busy && !r->held && !r->touched && !r->native_status && r->error<=1;
}
static int hf_released(const BtHfOwner*h){
    if(h->busy || h->audio.phase!=AP_IDLE || h->peer.connection || h->dte.claimed ||
       h->dte.slot[6] || h->guard.active || h->record.phase!=HFR_IDLE ||
       (h->sco.phase!=SCO_IDLE && h->sco.phase!=SCO_FAILED) ||
       (h->incoming.phase!=BTI_OFF && h->incoming.phase!=BTI_FAILED))return 0;
    for(u32 i=0;i<6;i++)if(h->audio.handle.bytes[i])return 0;
    return 1;
}
/* Codes: 1 GUI/Mac request, 2 GUI watchdog, 3 HF/provider failure,
 * 4 HF/SCO loss, 5 DSP phase, 6 native path count, 7 keepalive failure,
 * 8 HF publish, 9 audio open, 10 route open, 11 route guard, 12 DSP start. */
static void stop_snapshot(ConversationOwner*c,u32 reason){
    if(c->stop_snapshot[0])return;
    c->stop_snapshot[1]=c->phase;c->stop_snapshot[2]=c->ui_ticks;
    c->stop_snapshot[3]=c->dsp.phase;c->stop_snapshot[4]=c->dsp.error;
    c->stop_snapshot[5]=*(volatile u8*)0x4c0495c2;
    c->stop_snapshot[6]=c->hf.hf.phase;c->stop_snapshot[7]=c->hf.sco.phase;
    for(u32 i=0;i<sizeof(c->stop_paths);i++)
        c->stop_paths[i]=((const volatile u8*)0x4c0494f8)[i];
    c->stop_snapshot[0]=reason;
}
static void stop(ConversationOwner*c,u32 reason){
    stop_snapshot(c,reason);
    c->stop_requested=1;
    if(c->phase>=CONV_STOP_DSP)return;
    if(c->api.dsp_request(&c->dsp,DBS_STOP)){pin(c,10);return;}
    phase(c,CONV_STOP_DSP);
}
static int shared_path_intact(ConversationOwner*c){
    const volatile u8*t=(const volatile u8*)0x4c0494f8;
    const volatile u8*s=(const volatile u8*)0x4c04966c;
    const volatile u8*a=(const volatile u8*)0x4c048797;
    const volatile u8*k=(const volatile u8*)0x4c0489e9;
    u8 table[200],slots[32];
    u32 count=*(volatile u8*)0x4c0495c2;c->shared_audio[6]=count;
    if(count==1){
        if(c->shared_audio[2])c->shared_audio[4]++;
        c->shared_audio[2]=0;return 1;
    }
    u32 refusal=1;
    if(count!=2)goto rejected;
    for(u32 i=0;i<200;i++)table[i]=t[i];
    for(u32 i=0;i<32;i++)slots[i]=s[i];
    __asm__ volatile("" ::: "memory");
    refusal=2;
    for(u32 i=0;i<200;i++)if(table[i]!=t[i])goto rejected;
    for(u32 i=0;i<32;i++)if(slots[i]!=s[i])goto rejected;
    if(*(volatile u8*)0x4c0495c2!=2)goto rejected;
    c->shared_audio[7]=slots[2];refusal=3;
    if(!auc_shared_path(table,slots,c->hf.pid,&c->hf.audio))goto rejected;
    refusal=4;
    if(c->route.phase!=2 || !c->route.held ||
       ((k[184]>>6)&3)!=c->route.expected[0] ||
       ((k[184]>>3)&7)!=c->route.expected[1] ||
       (a[0]>>2)!=c->route.expected[2] || a[1]!=c->route.expected[3] ||
       ((k[196]>>2)&1)!=c->route.expected[4] ||
       *(volatile u8*)0x4c04a738 || *(volatile u8*)0x4c0495db)goto rejected;
    refusal=5;
    if(c->shared_audio[2]>=50)goto rejected;
    if(!c->shared_audio[2])c->shared_audio[0]++;
    c->shared_audio[1]++;c->shared_audio[2]++;
    if(c->shared_audio[2]>c->shared_audio[3])c->shared_audio[3]=c->shared_audio[2];
    return 1;
rejected:
    c->shared_audio[5]=refusal;return 0;
}
int conversation_begin(ConversationOwner*c){
    if(!c || c->phase || CURRENT()!=c->pid || !complete_api(c))return -1;
    phase(c,CONV_INIT);
    c->api.guard_prepare(&c->hf.guard);
    if(c->api.dsp_create(&c->dsp) || c->api.route_probe(&c->route,0) ||
       c->api.hf_probe(&c->hf,0)){pin(c,1);return -1;}
    return 0;
}
void conversation_step(ConversationOwner*c){
    if(!c || CURRENT()!=c->pid || !c->phase)return;
    if(c->phase==CONV_DONE && c->restart_requested){
        c->restart_requested=0;
        if(!hf_released(&c->hf) || !route_idle(&c->route) || !audio_barrier_ready(&c->hf.bridge) ||
           *(volatile u8*)0x4c0495c2 || c->api.hf_probe(&c->hf,2)){pin(c,11);return;}
        c->ui_ticks=0;phase(c,CONV_REARM_HF);return;
    }
    if(c->phase==CONV_REARM_HF || c->phase==CONV_REARM_DSP){
        if(++c->ui_ticks>=30){stop_snapshot(c,2);c->stop_requested=1;}
        if(++c->ticks>300){pin(c,12);return;}
        if(c->phase==CONV_REARM_HF){
            if(c->hf.close_error){pin(c,13);return;}
            if(!c->hf.busy && !c->hf.cancel && !c->hf.bridge_close_requested){
                if(c->api.dsp_request(&c->dsp,DBS_REARM) || c->api.route_probe(&c->route,0)){pin(c,14);return;}
                phase(c,CONV_REARM_DSP);
            }
        }else if(c->dsp.phase==DBS_READY && !c->route.busy){
            if(c->route.error || c->route.native_status){pin(c,15);return;}
            phase(c,CONV_INIT);
            if(c->stop_requested){stop(c,1);return;}
            c->hf.guard.accept_mode=1;
            if(c->api.hf_probe(&c->hf,1)){stop(c,8);return;}
            phase(c,CONV_LISTEN);
        }else if(c->dsp.phase==DBS_PINNED){pin(c,16);}
        return;
    }
    if(c->phase==CONV_PINNED && c->error==2){
        /* Late acknowledgement is evidence, not permission to resend.
         * Resume only a completed cleanup stage; never retry startup. */
        u32 wait=c->wait_phase;
        if((wait==CONV_STOP_DSP && dsp_session_releasable(&c->dsp)) ||
           (wait==CONV_STOP_PCM && audio_barrier_ready(&c->hf.bridge)) ||
           (wait==CONV_STOP_HF && hf_released(&c->hf)) ||
           (wait==CONV_STOP_ROUTE && route_idle(&c->route))){
            phase(c,wait);c->wait_phase=0;
        }else return;
    }
    if(c->phase>=CONV_DONE)return;
    if(++c->ui_ticks>=30){stop_snapshot(c,2);c->stop_requested=1;}
    if(c->phase!=CONV_INIT && c->stop_requested && c->phase<CONV_STOP_DSP)stop(c,1);
    if(c->phase>=CONV_DONE)return;
    if(c->phase!=CONV_LISTEN && c->phase!=CONV_TALK && ++c->ticks>300){pin(c,2);return;}
    BtHfOwner*h=&c->hf;DspBridgeSession*d=&c->dsp;RouteOwner*r=&c->route;
    if(c->phase==CONV_INIT){
        if(d->phase==DBS_READY && !h->busy && !r->busy){
            if(c->api.hf_bind(h,d,r)){pin(c,3);return;}
            if(c->stop_requested){stop(c,1);return;}
            h->guard.accept_mode=1;
            if(c->api.hf_probe(h,1)){stop(c,8);return;}
            phase(c,CONV_LISTEN);
        }
    }else if(c->phase<CONV_STOP_DSP){
        if(h->bridge_close_requested || h->cancel || h->record.error ||
           h->record.service.error || h->incoming.error || h->guard.error ||
           h->audio.error || r->error || r->native_status){
            stop(c,3);return;
        }
        if(c->phase>CONV_LISTEN && (h->sco.phase!=SCO_OPEN || h->hf.phase!=HF_READY)){
            stop(c,4);return;
        }
        if(c->phase==CONV_LISTEN){
            /* A foreign native path must not be appropriated. */
            if(h->sco.phase==SCO_OPEN && h->hf.phase==HF_READY &&
               !*(volatile u8*)0x4c0495c2)c->stable++;else c->stable=0;
            if(c->stable>=3){
                if(c->api.hf_audio(h,0)){stop(c,9);return;}
                phase(c,CONV_AUDIO);
            }
        }else if(c->phase==CONV_AUDIO){
            if(h->audio.phase==AP_OPEN && *(volatile u8*)0x4c0495c2==1)c->stable++;else c->stable=0;
            if(c->stable>=3){
                if(c->api.route_probe(r,1)){stop(c,10);return;}
                phase(c,CONV_ROUTE);
            }
        }else if(c->phase==CONV_ROUTE){
            if(r->phase==2 && r->held){
                if(*(volatile u8*)0x4c0495c2!=1 || r->expected[0]!=2 || r->expected[1]!=2 ||
                   r->expected[2]!=1 || r->expected[3]!=2 || r->expected[4] ||
                   (*(volatile u8*)(0x4c0489e9+196)&4)){stop(c,11);return;}
                if(c->api.dsp_request(d,DBS_START)){stop(c,12);return;}
                phase(c,CONV_DSP);
            }
        }else if(c->phase==CONV_DSP){
            if(d->phase==DBS_RUNNING){phase(c,CONV_TALK);c->keepalive=0;}
            else if(d->phase==DBS_DONE || d->phase==DBS_PINNED)stop(c,5);
        }else if(c->phase==CONV_TALK){
            if(d->phase!=DBS_RUNNING){stop(c,5);return;}
            if(!shared_path_intact(c)){stop(c,6);return;}
            if(++c->keepalive>=10){
                c->keepalive=0;
                if(c->api.dsp_request(d,DBS_KEEPALIVE))stop(c,7);
            }
        }
    }else if(c->phase==CONV_STOP_DSP){
        if(dsp_session_releasable(d)){
            c->api.route_cancel(r);phase(c,CONV_STOP_PCM);
        }else if(d->phase==DBS_PINNED && !d->pending)pin(c,4);
    }else if(c->phase==CONV_STOP_PCM){
        if(audio_barrier_ready(&h->bridge)){
            c->api.hf_cancel(h);phase(c,CONV_STOP_HF);
        }else if(r->error>1 || r->native_status || r->phase==5)pin(c,5);
    }else if(c->phase==CONV_STOP_HF){
        if(hf_released(h))phase(c,CONV_STOP_ROUTE);
        else if(h->audio.phase==AP_HELD || h->audio.error || h->close_error ||
                h->record.phase==HFR_HELD || h->incoming.phase==BTI_STUCK)pin(c,6);
    }else if(c->phase==CONV_STOP_ROUTE){
        if(route_idle(r))phase(c,CONV_DONE);
        else if(r->error>1 || r->native_status || r->phase==5)pin(c,7);
    }
}
int conversation_create(ConversationOwner*c){
    if(!c || c->pid || c->phase || !complete_api(c))return -1;
    Init*s=ALLOC(sizeof(*s),INIT);if(!s)return -1;
    c->ui_pid=CURRENT();s->owner=c;
    u32 pid=CREATE(0,"CodexConversation",conversation_entry,16384,30,0,0,0,0,0);
    if(!pid || pid==~0u || pid==0x20001u){FREE((void**)&s);return -1;}
    c->pid=pid;START(pid);SEND((void**)&s,pid);return 0;
}
int conversation_request(ConversationOwner*c,u32 action){
    if(!c || !c->pid || CURRENT()!=c->ui_pid || action<1 || action>3 || c->phase==CONV_PINNED)return -1;
    if(action==CONV_RESTART && (c->phase!=CONV_DONE || c->restart_requested))return -1;
    if(action!=CONV_RESTART && c->phase==CONV_DONE && !c->restart_requested)return -1;
    if(action==CONV_STOP){if(c->stop_requested)return 0;c->stop_requested=1;}
    u32*s=ALLOC(8,CONTROL);if(!s)return -1;
    if(action==CONV_RESTART){
        for(u32 i=0;i<8;i++)c->stop_snapshot[i]=0;
        for(u32 i=0;i<sizeof(c->stop_paths);i++)c->stop_paths[i]=0;
        for(u32 i=0;i<8;i++)c->shared_audio[i]=0;
        c->stop_requested=0;c->restart_requested=1;
    }
    s[1]=action;SEND((void**)&s,c->pid);return 0;
}
void conversation_main(void){
    static const u32 first[]={1,INIT},all[]={0};
    void*s=RECEIVE(first);ConversationOwner*c=((Init*)s)->owner;
    u32 source=SENDER(&s);FREE(&s);
    if(!c || source!=c->ui_pid || CURRENT()!=c->pid || conversation_begin(c))return;
    for(;;){
        s=WAIT(100,all);
        if(s){
            source=SENDER(&s);
            if(source==c->ui_pid && *(u32*)s==CONTROL){
                if(((u32*)s)[1]==CONV_STOP)c->stop_requested=1;
                else if(((u32*)s)[1]==CONV_HEARTBEAT)c->ui_ticks=0;
                else if(((u32*)s)[1]==CONV_RESTART){/* Flag set before SEND. */}
                else c->ignored++;
            }else c->ignored++;
            FREE(&s);
        }else conversation_step(c);
    }
}
