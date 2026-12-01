#include "audio_close_barrier.h"
#define BARRIER() __asm__ volatile("" ::: "memory")
int audio_barrier_ready(const AudioCloseBarrier*b){
    if(!b || !b->path || !b->dsp || !b->route)return 0;
    const volatile DspBridgeSession*s=b->dsp;
    const volatile RouteOwner*r=b->route;
    if(!s->controller_pid || s->controller_pid!=r->controller_pid ||
       !s->audio.pid || !r->pid || !s->audio.bluetooth_pid ||
       s->audio.bluetooth_pid!=r->auc_pid ||
       r->auc_pid!=*(volatile u32*)0x4c0ba0bc ||
       *(volatile u32*)0x4c04a748!=0x448fc949u ||
       !dsp_session_releasable(s))return 0;
    u32 sequence=r->sequence;BARRIER();
    if(sequence&1 || r->error>1 || r->native_status)return 0;
    int ready=0;
    if(!r->phase && !r->busy && !r->held && !r->touched)ready=1;
    else if(!r->error && r->phase==4 && r->cancel && r->held && r->touched<=4 &&
            r->backup[4]<=1 && r->expected[4]==r->backup[4] &&
            ((*(volatile u8*)(0x4c0489e9+196)>>2)&1)==r->backup[4])ready=1;
    BARRIER();
    return ready && sequence==r->sequence && dsp_session_releasable(s);
}
int audio_barrier_stop(AudioCloseBarrier*b){
    if(!b || !b->path)return -1;
    b->path->cancel=1;
    if(!audio_barrier_ready(b))return 1; /* Retain handle, never force close. */
    return audio_path_stop(b->path);
}
int audio_barrier_feed(AudioCloseBarrier*b,const void*signal,u32 length){
    if(!b || !b->path)return -1;
    AudioPath*p=b->path;u32 cancelled=p->cancel;
    p->cancel=0;
    int result=audio_path_feed(p,signal,length);
    p->cancel=cancelled;
    if(result>=0 && cancelled && p->phase==AP_OPEN)
        return audio_barrier_stop(b);
    return result;
}
