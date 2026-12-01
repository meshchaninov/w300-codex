/* GUI-owned ordered stop. The resident loader retains this module while its
 * STOP/TICK result is nonzero. No address supplied over USB is accepted.
 * This covers ordinary Back/End and host STOP, not forced Book destruction.
 */
enum {CLEAN_IDLE,CLEAN_DSP,CLEAN_PCM,CLEAN_HF,CLEAN_ROUTE,CLEAN_DONE,CLEAN_PINNED};
static void clean_fail(Module*m,u32 error){m->stop_error=error;m->stop_phase=CLEAN_PINNED;}
static int clean_dsp_safe(PcmCapsule*c){
    ReaderOwner*o=&c->owner;
    if(o->busy || o->active)return 0;
    if(o->monitor_dirty || o->port.uncertain)return -1;
    /* A refused preflight may have performed no mutations. Any port/code
     * operation requires the terminal verified-original state before close. */
    if(o->monitor_writes || o->port.sends){
        if(o->sample[1]!=12 || o->sample[2]!=0x68b5b0d8u ||
           o->sample[4]!=0x10001)return -1;
    }
    return 1;
}
static int clean_route_released(const u32*r){
#ifdef CODEX_CALL_REPEAT
    /* Route error 1 is an admission refusal before send_field: no ownership
     * or touched fields means there is nothing to undo in this generation.
     * Other errors, native rejections and any held fields stay pinned. */
    if(r[2]==1 && !r[3] && !r[0] && !r[6] && !r[8] && !r[23])return 1;
#endif
    if(r[2] || r[3] || r[0]==5)return -1;
    if(!r[0] && !r[6] && !r[8])return 1;
    return r[0]==4 && r[23]<=4 && r[26]==r[27] &&
        ((r[15]>>10)&1)==r[26];
}
static void clean_begin(Module*m){
    if(m->stop_phase)return;
    m->stop_phase=CLEAN_DSP;m->stop_error=0;m->stop_ticks=0;
    PcmCapsule*d=pcm_attach();RouteCapsule*r=route_attach();
    if(!d || !r || !m->capsule){clean_fail(m,1);return;}
    pcm_cancel();
}
static int clean_step(const RamApi*a,Module*m){
    u32 route[ROUTE_WORDS];PcmCapsule*d=pcm_attach();RouteCapsule*r=route_attach();
    int ready;
    if(m->stop_phase==CLEAN_DONE)return 0;
    if(m->stop_phase!=CLEAN_PINNED){
        if(!d || !r || !m->capsule)clean_fail(m,1);
        else if(++m->stop_ticks>300)clean_fail(m,2);
        else if(m->stop_phase==CLEAN_DSP){
            ready=clean_dsp_safe(d);
            if(ready<0)clean_fail(m,3);
            else if(ready){route_cancel();m->stop_phase=CLEAN_PCM;m->stop_ticks=0;}
        }else if(m->stop_phase==CLEAN_PCM){
            if(!FN(r->code+ROUTE_SNAPSHOT,int(*)(RouteOwner*,u32*))(&r->owner,route)){
                ready=clean_route_released(route);
                if(ready<0)clean_fail(m,4);
                else if(ready){cancel(m->capsule);m->stop_phase=CLEAN_HF;m->stop_ticks=0;}
            }
        }else if(m->stop_phase==CLEAN_HF){
            BtHfOwner*h=&m->capsule->owner;
            if(h->audio.phase==AP_HELD || h->audio.error || h->close_error)clean_fail(m,5);
            else if(!h->busy && h->audio.phase==AP_IDLE && !h->dte.claimed &&
                    !h->dte.slot[6] && !h->peer.connection && !h->guard.active){
                u32 empty=1;for(u32 i=0;i<6;i++)if(h->audio.handle.bytes[i])empty=0;
                if(empty){m->stop_phase=CLEAN_ROUTE;m->stop_ticks=0;}
            }
        }else if(m->stop_phase==CLEAN_ROUTE){
            if(!FN(r->code+ROUTE_SNAPSHOT,int(*)(RouteOwner*,u32*))(&r->owner,route)){
#ifdef CODEX_CALL_REPEAT
                if(route[2]==1 && !route[3] && !route[0] && !route[6] && !route[8] && !route[23]){
                    m->stop_phase=CLEAN_DONE;return 0;
                }
#endif
                if(route[2] || route[3] || route[0]==5)clean_fail(m,4);
                else if(!route[0] && !route[6] && !route[8] && !route[23]){
                    m->stop_phase=CLEAN_DONE;return 0;
                }
            }
        }
    }
    a->title(a->context,m->stop_phase==CLEAN_PINNED?L"Audio cleanup needs attention":L"Closing Bluetooth audio");
    a->timer(a->context,200);return 1;
}
