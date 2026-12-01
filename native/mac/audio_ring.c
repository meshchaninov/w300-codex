#include "audio_ring.h"
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
_Static_assert(ATOMIC_INT_LOCK_FREE==2,"Real-time indices must be lock-free");
_Static_assert(ATOMIC_LLONG_LOCK_FREE==2,"Real-time counters must be lock-free");
struct W300AudioRing {
    uint32_t capacity,mask;
    _Atomic uint32_t read,write,flush_to,flush_epoch;
    uint32_t seen_flush_epoch; /* consumer only */
    _Atomic unsigned long long dropped;
    float samples[];
};
W300AudioRing*w300_ring_create(uint32_t n){
    if(n<32 || n>16384 || (n&(n-1)))return NULL;
    W300AudioRing*r=calloc(1,sizeof(*r)+(size_t)n*sizeof(float));
    if(r){r->capacity=n;r->mask=n-1;}return r;
}
void w300_ring_destroy(W300AudioRing*r){free(r);}
uint32_t w300_ring_available(const W300AudioRing*r){
    uint32_t w=atomic_load_explicit(&r->write,memory_order_acquire);
    uint32_t q=atomic_load_explicit(&r->read,memory_order_acquire);
    uint32_t n=w-q;return n<=r->capacity?n:0;
}
uint32_t w300_ring_write(W300AudioRing*r,const float*x,uint32_t count){
    uint32_t w=atomic_load_explicit(&r->write,memory_order_relaxed);
    uint32_t q=atomic_load_explicit(&r->read,memory_order_acquire);
    uint32_t free=r->capacity-(w-q),n=count<free?count:free;
    uint32_t at=w&r->mask,first=n<r->capacity-at?n:r->capacity-at;
    if(first)memcpy(r->samples+at,x,(size_t)first*sizeof(float));
    if(n>first)memcpy(r->samples,x+first,(size_t)(n-first)*sizeof(float));
    atomic_store_explicit(&r->write,w+n,memory_order_release);
    atomic_fetch_add_explicit(&r->dropped,count-n,memory_order_relaxed);return n;
}
uint32_t w300_ring_read(W300AudioRing*r,float*x,uint32_t count){
    uint32_t epoch=atomic_load_explicit(&r->flush_epoch,memory_order_acquire);
    uint32_t q=atomic_load_explicit(&r->read,memory_order_relaxed);
    uint32_t w=atomic_load_explicit(&r->write,memory_order_acquire);
    if(epoch!=r->seen_flush_epoch){
        uint32_t target=atomic_load_explicit(&r->flush_to,memory_order_acquire);
        /* Never move backwards, even if a flush races an already completed read. */
        if(target-q<=w-q)q=target;
        r->seen_flush_epoch=epoch;
    }
    uint32_t available=w-q,n=count<available?count:available;
    uint32_t at=q&r->mask,first=n<r->capacity-at?n:r->capacity-at;
    if(first)memcpy(x,r->samples+at,(size_t)first*sizeof(float));
    if(n>first)memcpy(x+first,r->samples,(size_t)(n-first)*sizeof(float));
    if(count>n)memset(x+n,0,(size_t)(count-n)*sizeof(float));
    atomic_store_explicit(&r->read,q+n,memory_order_release);return n;
}
void w300_ring_flush(W300AudioRing*r){
    atomic_store_explicit(&r->flush_to,atomic_load_explicit(&r->write,memory_order_relaxed),memory_order_release);
    atomic_fetch_add_explicit(&r->flush_epoch,1,memory_order_release);
}
uint64_t w300_ring_dropped(const W300AudioRing*r){return atomic_load_explicit(&r->dropped,memory_order_relaxed);}
struct W300AudioControl {_Atomic int stop;};
W300AudioControl*w300_control_create(void){return calloc(1,sizeof(W300AudioControl));}
void w300_control_destroy(W300AudioControl*c){free(c);}
void w300_control_stop(W300AudioControl*c){atomic_store_explicit(&c->stop,1,memory_order_release);}
int w300_control_stopped(const W300AudioControl*c){return atomic_load_explicit(&c->stop,memory_order_acquire);}
