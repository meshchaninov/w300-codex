/* Read-only terminal proof for a persistent, one-shot DSP session.
 * No DSP register accesses: this must also be callable outside AUC context.
 */
#include "dsp_bridge_session.h"
int dsp_session_releasable(const volatile DspBridgeSession*s){
    if(!s || s->phase!=DBS_DONE || s->pending)return 0;
    const volatile AucDispatchOwner*o=&s->audio;
    if(o->active || o->busy || o->monitor_dirty || o->port.uncertain)return 0;
    if(s->lease.phase!=DSP_LEASE_IDLE && s->lease.phase!=DSP_LEASE_DONE)return 0;
    if(s->lease.owner && s->lease.owner!=(u32)o)return 0;
    if(!o->monitor_writes && !o->port.sends){
        /* Pre-dispatch cancellation or refusal before a mutating command. */
        return !o->pause_used && s->phase==DBS_DONE && !s->pending;
    }
    if(s->lease.phase!=DSP_LEASE_DONE || s->lease.owner!=(u32)o ||
       !o->pause_used || !o->sampled || o->auc_calls!=1 ||
       !o->bluetooth_pid || o->callback_pid!=o->bluetooth_pid)return 0;
    /* Only the fully exercised restoration recipe is admitted initially.
     * A partial-start recovery needs its own proof before broadening this. */
    return o->monitor_writes==149 && o->port.sends==12 &&
        o->sample[1]==12 && o->sample[2]==0x68b5b0d8u &&
        o->sample[3]==3 && o->sample[4]==0x10001u &&
        (o->sample[5]&65535)==o->sample[5]>>16 &&
        o->sample[7]==((12u<<16)|149) &&
        s->phase==DBS_DONE && !s->pending;
}
