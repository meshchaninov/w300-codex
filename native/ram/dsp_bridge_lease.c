/* Offline-only split-transaction candidate. Never install independently. */
#include "dsp_bridge_lease.h"
#define F(a,t) ((t)(a))
#define FREE F(0x4418fd08,void(*)(void**))
#define BARRIER() __asm__ volatile("" ::: "memory")
#include "dsp_pcm_pause.h"
static int native_context(AucDispatchOwner*o,DspBridgeLease*l){
 if(!o || !l || !o->pid || !o->bluetooth_pid)return 0;
 u32 current=F(0x4418fdf0,u32(*)(void))();
 return current==o->bluetooth_pid && current==*(volatile u32*)0x4c0ba0bc &&
        current==*(volatile u32*)0x4c0496c4;
}
int dsp_lease_start(AucDispatchOwner*o,DspBridgeLease*l){
 if(!native_context(o,l) || l->phase!=DSP_LEASE_IDLE || l->owner ||
    o->pause_used || o->monitor_dirty || o->port.sends || o->monitor_writes)return -1;
 dsp_bridge_transaction(o,l,0);
 return l->phase==DSP_LEASE_ACTIVE?0:l->phase==DSP_LEASE_DONE?1:-1;
}
int dsp_lease_stop(AucDispatchOwner*o,DspBridgeLease*l){
 if(!native_context(o,l) || l->owner!=(u32)o)return -1;
 if(l->phase==DSP_LEASE_DONE)return 0;
 if(l->phase!=DSP_LEASE_ACTIVE && l->phase!=DSP_LEASE_WAIT_PATH)return -1;
 dsp_bridge_transaction(o,l,1);
 return l->phase==DSP_LEASE_DONE?0:l->phase==DSP_LEASE_WAIT_PATH?2:-1;
}
