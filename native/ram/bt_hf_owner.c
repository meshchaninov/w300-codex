#include "bt_hf_owner.h"
#define OSE(a,t) ((t)(a))
#define O_ALLOC OSE(0x4418fcdc,void*(*)(u32,u32))
#define O_RECEIVE OSE(0x4418fcf8,void*(*)(const u32*))
#ifdef CODEX_HF_CLOSE_BARRIER
#define O_WAIT OSE(0x44ca5df9,void*(*)(u32,const u32*))
#endif
#define O_SEND OSE(0x4418fce8,void(*)(void**,u32))
#define O_SENDER OSE(0x4418fd38,u32(*)(void**))
#define O_FREE OSE(0x4418fd08,void(*)(void**))
#define O_CURRENT OSE(0x4418fdf0,u32(*)(void))
#define O_CREATE OSE(0x4418fdd4,u32(*)(u32,const char*,void(*)(void),u32,u8,u32,u32,void*,u16,u32))
#define O_START OSE(0x4418fff4,void(*)(u32))
#define BARRIER() __asm__ volatile("" ::: "memory")
enum { INIT=0x43445810, PROBE=0x43445811, CANCEL=0x43445812, PING=0x43445813, SCO_START=0x43445814,SCO_STOP=0x43445815, AUDIO_START=0x43445817,AUDIO_STOP=0x43445818 };
#ifdef CODEX_HF_CLOSE_BARRIER
#define REARM 0x43445819u
static int rearm_ready(const BtHfOwner*o){
    if(!o->bridge_bound || o->audio.phase!=AP_IDLE || o->guard.active ||
       o->peer.connection || o->dte.claimed || o->dte.slot[1] || o->dte.slot[2] || o->dte.slot[6] ||
       !bt_sco_releasable(&o->sco) || !bt_incoming_released(&o->incoming) ||
       !bt_hf_record_releasable(&o->record) || !audio_barrier_ready(&o->bridge) ||
       o->bridge.route->busy || o->bridge.route->phase || *(volatile u8*)0x4c0495c2)return 0;
    for(u32 i=0;i<6;i++)if(o->audio.handle.bytes[i])return 0;
    return 1;
}
#endif
typedef struct { u32 id; BtHfOwner *owner; } InitSignal;
static void publish(BtHfOwner *o, u32 registered, u32 ignored) {
    o->sequence++; BARRIER();
    o->snapshot[0]=o->record.phase;
    o->snapshot[1]=o->record.tag;
    o->snapshot[2]=o->record.error?o->record.error:o->record.service.error?o->record.service.error:o->incoming.error;
    o->snapshot[3]=o->record.service.channel;
    o->snapshot[4]=registered;
    o->snapshot[5]=ignored;
    o->snapshot[6]=o->busy;
    o->snapshot[7]=o->cancel;
    o->snapshot[8]=o->dte.claimed;
    o->snapshot[9]=o->dte.slot[6];
    o->snapshot[10]=o->dte.opens;
    o->snapshot[11]=o->dte.closes;
    o->snapshot[12]=o->dte.rx_bytes;
    o->snapshot[13]=o->dte.tx_bytes;
    o->snapshot[14]=o->dte.errors;
    o->snapshot[15]=o->dte.flow_events;
    o->snapshot[16]=o->hf.phase;o->snapshot[17]=o->hf.error;
    o->snapshot[18]=o->hf.features;o->snapshot[19]=o->record.index;
    o->snapshot[20]=o->ready_count;
    o->snapshot[21]=o->sco.phase;o->snapshot[22]=o->sco.status;o->snapshot[23]=o->sco.handle;
    o->snapshot[24]=o->peer.connection;
    o->snapshot[25]=(u32)o->peer.address[0]|(u32)o->peer.address[1]<<8|
        (u32)o->peer.address[2]<<16|(u32)o->peer.address[3]<<24;
    o->snapshot[26]=(u32)o->peer.address[4]|(u32)o->peer.address[5]<<8;
    o->snapshot[27]=o->peer.opens;o->snapshot[28]=o->peer.closes;
    BARRIER(); o->sequence++;
}
static int send_simple(BtHfOwner *o,u32 id) {
    void *signal=O_ALLOC(4,id);
    if (!signal) return -1;
    O_SEND(&signal,o->pid);
    return 0;
}
int bt_hf_owner_sco(BtHfOwner *o,u32 stop){
    if(!o || !o->pid || !o->busy || stop>1 || O_CURRENT()!=o->controller_pid)return -1;
    return send_simple(o,stop?SCO_STOP:SCO_START);
}
int bt_hf_owner_audio(BtHfOwner *o,u32 stop){
    if(!o || !o->pid || !o->busy || stop>1 || O_CURRENT()!=o->controller_pid)return -1;
    return send_simple(o,stop?AUDIO_STOP:AUDIO_START);
}
static int audio_released(BtHfOwner *o){
#ifdef CODEX_HF_CLOSE_BARRIER
    if(o->bridge_bound && o->bridge_close_requested && !audio_barrier_ready(&o->bridge))return 0;
#endif
    return o->audio.phase==AP_IDLE && !o->audio.handle.bytes[0];
}
#ifdef CODEX_HF_CLOSE_BARRIER
int bt_hf_owner_bind_audio(BtHfOwner*o,DspBridgeSession*d,RouteOwner*r){
    if(!o || !d || !r || !o->pid || o->busy || o->bridge_bound ||
       O_CURRENT()!=o->controller_pid || d->controller_pid!=o->controller_pid ||
       r->controller_pid!=o->controller_pid || !d->audio.pid || !r->pid ||
       !d->audio.bluetooth_pid || d->audio.bluetooth_pid!=r->auc_pid ||
       r->auc_pid!=*(volatile u32*)0x4c0ba0bc || d->error || r->error || r->native_status ||
       d->phase!=DBS_READY || d->audio.busy || d->audio.active || d->pending ||
       d->lease.phase!=DSP_LEASE_IDLE || d->lease.owner ||
       r->phase || r->busy || r->held || r->touched ||
       !audio_released(o) || !bt_sco_releasable(&o->sco) ||
       !bt_hf_record_releasable(&o->record))return -1;
    o->bridge.path=&o->audio;o->bridge.dsp=d;o->bridge.route=r;
    o->bridge_close_requested=0;o->bridge_sco_stop=0;
    BARRIER();o->bridge_bound=1;return 0;
}
static int owner_audio_stop(BtHfOwner*o,u32 explicit_stop){
    if(!o->bridge_bound)return audio_path_stop(&o->audio);
    if(explicit_stop || o->audio.phase!=AP_IDLE)o->bridge_close_requested=1;
    if(!o->bridge_close_requested)return 0;
    return audio_barrier_stop(&o->bridge);
}
static int owner_audio_feed(BtHfOwner*o,const void*s,u32 n){
    return o->bridge_bound?audio_barrier_feed(&o->bridge,s,n):audio_path_feed(&o->audio,s,n);
}
static void owner_sco_stop(BtHfOwner*o){
    if(o->bridge_bound){
        o->bridge_sco_stop=1;owner_audio_stop(o,1);
        if(!audio_released(o))return;
    }
    bt_sco_stop(&o->sco);
}
#else
#define owner_audio_stop(o,explicit_stop) audio_path_stop(&(o)->audio)
#define owner_audio_feed(o,s,n) audio_path_feed(&(o)->audio,s,n)
#define owner_sco_stop(o) bt_sco_stop(&(o)->sco)
#endif
static int idle_peer_link(const u8 peer[6]){
    /* Read-only exclusion of an already active/busy native SCO link. */
    u32 found=0;
    for(u32 n=0;n<7;n++){
        const volatile u8*p=(const volatile u8*)(0x4c04b408+n*52);u32 i;
        for(i=0;i<6 && p[20+i]==peer[i];i++){}
        if(i!=6)continue;
        if(p[38] || (p[28]|(u32)p[29]<<8)!=0xffff || (p[26]|(u32)p[27]<<8)>0x0eff)return 0;
        found++;
    }
    return found==1;
}
int bt_hf_owner_probe(BtHfOwner *o,u32 native_service) {
    InitSignal *init;
    u32 pid;
#ifdef CODEX_HF_CLOSE_BARRIER
    if (!o || o->busy || o->generation>=65535 || !bt_native_matches()) return -1;
    if(native_service>2 || (native_service==2 && (!o->pid || !rearm_ready(o))))return -1;
#else
    if (!o || native_service>1 || o->busy || o->generation>=65535 || !bt_native_matches()) return -1;
#endif
    if (!o->pid) {
        o->bluetooth_pid=*(const volatile u32 *)0x4c0ba03c;
        if (!o->bluetooth_pid || o->bluetooth_pid==~0u) return -1;
        o->controller_pid=O_CURRENT();
        init=O_ALLOC(sizeof(*init),INIT);
        if (!init) return -1;
        init->owner=o;
        pid=O_CREATE(0,"CodexBtHfOwner",bt_hf_owner_entry,16384,30,0,0,0,0,0);
        if (!pid || pid==~0u) { O_FREE((void**)&init); return -1; }
        o->pid=pid; BARRIER();
        O_START(pid);
        O_SEND((void**)&init,pid);
    }
    /* Commands are submitted by the MMI owner, never by AT callbacks. */
    if (O_CURRENT()!=o->controller_pid) return -1;
    o->generation++; o->cancel=0; o->busy=1; BARRIER();
#ifdef CODEX_HF_CLOSE_BARRIER
    u32 operation=native_service==2?REARM:native_service?PROBE:PING;
    if (send_simple(o,operation)) { o->busy=0; return -1; }
#else
    if (send_simple(o,native_service?PROBE:PING)) { o->busy=0; return -1; }
#endif
    return 0;
}
void bt_hf_owner_cancel(BtHfOwner *o) {
    if (!o || !o->pid || !o->busy || o->cancel) return;
    o->cancel=1; BARRIER();
    /* If alloc fails, the flag still takes effect on the next native reply. */
    (void)send_simple(o,CANCEL);
}
int bt_hf_owner_snapshot(BtHfOwner *o,u32 *out) {
    u32 before,i;
    if (!o || !out) return -1;
    before=o->sequence; BARRIER();
    if (before&1) return -1;
    for (i=0;i<29;i++) out[i]=o->snapshot[i];
    BARRIER();
    if (before!=o->sequence) return -1;
    /* Busy/cancel are control-plane fields, intentionally read separately. */
    out[6]=o->busy; out[7]=o->cancel;
    return 0;
}
void bt_hf_owner_main(void) {
    static const u32 first[]={1,INIT};
    static const u32 all[]={0};
    BtHfOwner *o;
    void *signal=O_RECEIVE(first);
    u32 registered=0,ignored=0,id,source,handled;
    o=((InitSignal*)signal)->owner;
    O_FREE(&signal);
    o->manager_pid=*(const volatile u32*)0x4c03a0f8;
    for (;;) {
#ifdef CODEX_HF_CLOSE_BARRIER
        signal=o->bridge_bound && o->bridge_close_requested && !audio_released(o)?O_WAIT(100,all):O_RECEIVE(all);
        source=signal?O_SENDER(&signal):0;id=signal?*(u32*)signal:0;
#else
        signal=O_RECEIVE(all);
        source=O_SENDER(&signal); id=*(u32*)signal;
#endif
        u32 opens=o->dte.opens,rx=o->dte.rx_bytes,closes=o->dte.closes,phase=o->hf.phase;
        handled=0;
#ifdef CODEX_HF_CLOSE_BARRIER
        if(!signal){handled=1;}
        else
#endif
#ifdef CODEX_HF_CLOSE_BARRIER
        if(source==o->controller_pid && id==REARM && o->busy){
            if(rearm_ready(o)){
                /* Generations and DTE counters survive. Closed transports
                 * cannot retain a pointer into these per-call objects. */
                for(u32 i=0;i<sizeof(o->record);i++)((u8*)&o->record)[i]=0;
                for(u32 i=0;i<sizeof(o->peer);i++)((u8*)&o->peer)[i]=0;
                for(u32 i=0;i<sizeof(o->incoming);i++)((u8*)&o->incoming)[i]=0;
                for(u32 i=0;i<sizeof(o->audio);i++)((u8*)&o->audio)[i]=0;
                for(u32 i=0;i<sizeof(o->guard);i++)((u8*)&o->guard)[i]=0;
                bt_sco_guard_prepare(&o->guard);hf_stop(&o->hf);
                o->close_tag=0;o->close_phase=0;o->close_error=0;
                o->close_connection=0;o->close_dte_generation=0;
                o->bridge_close_requested=0;o->bridge_sco_stop=0;o->cancel=0;o->busy=0;
            }else{o->close_error=0xd002;}
            handled=1;
        }else
#endif
        if (source==o->controller_pid && id==PING && o->busy &&
            bt_hf_record_releasable(&o->record)) {
            registered=2; ignored=0; handled=1;
        } else if (source==o->controller_pid && id==PROBE && o->busy &&
            bt_hf_record_releasable(&o->record)) {
            registered=0; ignored=0;
            o->close_tag=0;o->close_phase=0;o->close_error=0;
            o->close_connection=0;o->close_dte_generation=0;
            for(u32 i=0;i<sizeof(o->peer);i++)((u8*)&o->peer)[i]=0;
            bt_dte_init(&o->dte);
            if(bt_dte_claim(&o->dte,o->pid))o->record.service.error=0xd001;
            else {
                o->dte.accepting=1;o->dte.echo=0;
                bt_incoming_begin(&o->incoming,0x434b0000u|o->generation);
            }
            handled=1;
        } else if (source==o->controller_pid && id==CANCEL) {
            handled=1; /* Ordered cancellation is shared below. */
        } else if(source==o->controller_pid && id==AUDIO_START){
            /* Explicit quiet local baseline only. No PCM direction or global
             * Bluetooth audio mode changes: this is not a claimed SCO bridge. */
            if(!o->cancel && o->sco.phase==SCO_OPEN && o->hf.phase==HF_READY &&
#ifdef CODEX_HF_CLOSE_BARRIER
               (!o->bridge_bound || (!o->bridge_close_requested && o->bridge.dsp->phase==DBS_READY)) &&
#endif
               audio_released(o) && o->audio_generation<0x0fffffff){
                const AudioPathConfig config={0,-3,-2,0,0,-48};
                audio_path_begin(&o->audio,0x70000000u|++o->audio_generation,&config);
            }
            handled=1;
        } else if(source==o->controller_pid && id==AUDIO_STOP){
            owner_audio_stop(o,1);handled=1;
        } else if(source==*(const volatile u32*)0x4c0ba0bc && (id==0x3c8f || id==0x3c90)){
            if(owner_audio_feed(o,signal,id==0x3c8f?24:12)<0)ignored++;
            handled=1;
        } else if(source==65779 && id==BT_SCO_ADMIT){
            handled=1; /* Callback queued intent only; accept below in owner. */
        } else if(source==o->bluetooth_pid && id==0x3e93){
            if(o->close_phase!=1 || ((const u32*)signal)[1]!=o->close_tag)ignored++;
            else {o->close_error=((const u8*)signal)[8];o->close_phase=o->close_error?3:2;}
            handled=1;
        } else if(source==*(const volatile u32*)0x4c0ba014 && id==0x3dd1){
            u32 before=o->incoming.phase;
            if(bt_incoming_feed(&o->incoming,signal,12,0,o->pid)<0)ignored++;
            else if(before==BTI_STARTING && o->incoming.phase==BTI_ON && !o->cancel)
                bt_hf_record_begin(&o->record,0x43400000u|(o->generation<<4),0,1);
            handled=1;
        } else if(source==o->bluetooth_pid && id==0x3e91){
            if(bt_incoming_feed(&o->incoming,signal,16,o->peer.address,o->pid)<0)ignored++;
            handled=1;
        } else if(source==o->controller_pid && id==SCO_START){
            if(!o->cancel && o->hf.phase==HF_READY && o->peer.connection && idle_peer_link(o->peer.address))
                bt_sco_begin(&o->sco,o->record.tag^0x10000000u,o->peer.address,1);
            handled=1;
        } else if(source==o->controller_pid && id==SCO_STOP){
            owner_sco_stop(o);handled=1;
        } else if(source==o->bluetooth_pid && (id==0x3e8f || id==0x3e90 || id==0x3e95 || id==0x3e92 || id==0x3e96)){
            if(bt_sco_feed(&o->sco,signal,id==0x3e92?32:id==0x3e96?20:12)<0)ignored++;
            handled=1;
        } else if (source==o->bluetooth_pid && (id==0x3ec8 || id==0x3ec9 || id==0x3ec3 || id==0x3ec4 || id==0x3ec5)) {
            /* The exact stock producer emits 20 bytes for 3ec8 and a status
             * at +8 for 3ec9. Never parse arbitrary senders as native replies. */
            if (bt_hf_record_feed(&o->record,signal,id==0x3ec8?20:id==0x3ec9?9:12)<0) ignored++;
            handled=1;
            if (o->record.service.phase==BTS_ALLOCATED) registered=1;
        } else if(source==o->bluetooth_pid && (id==0x3e8e || id==0x3e94)) {
            if(bt_peer_feed(&o->peer,signal,id==0x3e8e?32:16,
                o->record.service.tag,o->record.service.handle)<0)ignored++;
            handled=1;
        } else {
            u32 size=4;
            if(id==0x41b)size=32;
            else if(id==0x41c || id==0x420)size=8;
            else if(source==o->bluetooth_pid && id==o->dte.slot[6]){
                /* Trusted native producer has fixed 116/520-byte frames. */
                u32 n=((const u16*)signal)[2];size=n<=110?116:520;
            }
            if(bt_dte_feed(&o->dte,&signal,size,source,o->bluetooth_pid,o->manager_pid)==1)handled=1;
            else ignored++;
        }
        if(signal)O_FREE(&signal);
        if(o->dte.opens!=opens)hf_begin(&o->hf);
        if(o->dte.rx_bytes!=rx)hf_feed(&o->hf,o->dte.last,o->dte.last_size);
        if(o->hf.phase==HF_READY && phase!=HF_READY)o->ready_count++;
        if(o->hf.phase==HF_READY && o->peer.connection && !o->cancel && !o->guard.active && !o->guard.error
#ifdef CODEX_HF_CLOSE_BARRIER
           && !o->bridge_close_requested
#endif
          )
            bt_sco_guard_install(&o->guard,o->peer.address);
        if(o->cancel || o->dte.closes!=closes)bt_sco_guard_restore(&o->guard);
        if(o->dte.closes!=closes){hf_stop(&o->hf);owner_sco_stop(o);}
        if(o->cancel || o->sco.phase!=SCO_OPEN || o->hf.phase!=HF_READY)owner_audio_stop(o,o->cancel);
#ifdef CODEX_HF_CLOSE_BARRIER
        if(o->bridge_bound && o->bridge_close_requested){
            bt_sco_guard_restore(&o->guard);owner_audio_stop(o,1);
            if(o->bridge_sco_stop && audio_released(o))bt_sco_stop(&o->sco);
        }else
#endif
        bt_sco_guard_accept_pending(&o->guard);
        if(o->hf.tx_size && !o->cancel){
            /* Leave queued command intact if DTE credits are exhausted. */
            u32 n=o->hf.tx_size;
            if(!bt_dte_write(&o->dte,(const u8*)o->hf.tx,n))o->hf.tx_size=0;
        }
        if(o->cancel){
            o->dte.accepting=0;owner_sco_stop(o);bt_incoming_stop(&o->incoming);
            if(bt_sco_releasable(&o->sco) && audio_released(o)){
                if(o->peer.connection && !o->close_phase){
                    o->close_tag=o->record.tag^0x08000000u;o->close_phase=1;
                    o->close_connection=o->peer.connection;
                    o->close_dte_generation=o->dte.slot[6]?o->dte.opens:0;
                    int result=bt_connection_disconnect(o->close_tag,o->peer.connection);
                    if(result!=BT_PENDING){o->close_phase=3;o->close_error=(u32)result;}
                }
                /* Local close delivers successful3e93 plus DTE_CLOSE, without
                 * the remote-disconnect3e94 indication. Require BOTH for the
                 * exact connection and DTE generation captured at submission. */
                if(o->close_phase==2 && !o->close_error && o->close_dte_generation &&
                   o->peer.connection==o->close_connection && !o->dte.slot[6] &&
                   o->dte.opens==o->close_dte_generation && o->dte.closes==o->dte.opens){
                    o->peer.connection=0;o->peer.closes++;o->peer.reason=0x16;
                }
                /* A successful ACK does not prove the connection closed.
                 * Drain the peer indication and DTE close, in either order,
                 * before removing the service that owns those callbacks. */
                if(!o->peer.connection && !o->dte.slot[6] && o->close_phase!=1)
                    bt_hf_record_stop(&o->record);
            }
        }
        if(o->record.error && bt_hf_record_releasable(&o->record))bt_incoming_stop(&o->incoming);
        if(bt_hf_record_releasable(&o->record) && bt_incoming_released(&o->incoming) && audio_released(o)){
            o->dte.accepting=0;
            if(o->dte.claimed && !o->dte.slot[6] && bt_sco_releasable(&o->sco))bt_dte_release(&o->dte);
            if(!o->dte.claimed && !o->guard.active && bt_sco_releasable(&o->sco) && (handled || o->cancel))o->busy=0;
        }
        publish(o,registered,ignored);
    }
}
