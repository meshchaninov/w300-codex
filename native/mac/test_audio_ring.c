#include "audio_ring.h"
#include <assert.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#define TOTAL 1000000u
static void*produce(void*p){
    W300AudioRing*r=p;
    for(uint32_t i=0;i<TOTAL;){float f=(float)i;if(w300_ring_write(r,&f,1))i++;else sched_yield();}
    return NULL;
}
int main(void){
    assert(!w300_ring_create(0));assert(!w300_ring_create(100));
    W300AudioRing*r=w300_ring_create(32);assert(r);
    float source[64],out[64];for(int i=0;i<64;i++)source[i]=(float)i+1;
    assert(w300_ring_write(r,source,40)==32);assert(w300_ring_dropped(r)==8);
    assert(w300_ring_read(r,out,20)==20);for(int i=0;i<20;i++)assert(out[i]==i+1);
    assert(w300_ring_write(r,source+32,20)==20);
    assert(w300_ring_read(r,out,40)==32);for(int i=0;i<32;i++)assert(out[i]==i+21);
    for(int i=32;i<40;i++)assert(out[i]==0);
    assert(w300_ring_write(r,source,12)==12);w300_ring_flush(r);
    assert(w300_ring_write(r,source+12,8)==8);
    assert(w300_ring_read(r,out,16)==8);for(int i=0;i<8;i++)assert(out[i]==i+13);
    for(int i=8;i<16;i++)assert(out[i]==0);
    w300_ring_flush(r);assert(w300_ring_read(r,out,16)==0);
    w300_ring_destroy(r);r=w300_ring_create(1024);pthread_t producer;
    assert(pthread_create(&producer,NULL,produce,r)==0);
    for(uint32_t i=0;i<TOTAL;){
        uint32_t n=w300_ring_read(r,out,64);
        for(uint32_t j=0;j<n;j++)assert(out[j]==(float)i++);
        if(!n)sched_yield();
    }
    assert(pthread_join(producer,NULL)==0);assert(w300_ring_available(r)==0);
    w300_ring_destroy(r);puts("Audio ring: capacity, wrap, flush, silence and 1000000 concurrent samples passed");
}
