#include "bt_hf_record.h"
static int remove_record(BtHfRecord *s){
    int r;s->phase=HFR_REMOVING;s->age=0;
    r=bt_service_stop(&s->service);
    if(r!=BT_PENDING)s->phase=bt_service_releasable(&s->service)?HFR_IDLE:HFR_HELD;
    return r;
}
static int send_attribute(BtHfRecord *s){
    int r;s->phase=HFR_ATTRIBUTES;s->age=0;
    r=bt_sdp_set_hf(&s->service,s->tag+s->index,s->index);
    if(r!=BT_PENDING){s->error=(u32)r;return remove_record(s);}
    return r;
}
static int clear_attribute(BtHfRecord *s){
    int r;s->phase=HFR_CLEARING;s->age=0;
    r=bt_sdp_remove_default(&s->service,s->tag+8+s->index,s->index);
    if(r!=BT_PENDING){s->error=(u32)r;return remove_record(s);}
    return r;
}
int bt_hf_record_begin(BtHfRecord *s,u32 tag,u8 channel,int transport_ready){
    int r;
    if(!s || s->phase!=HFR_IDLE || !bt_service_releasable(&s->service) ||
       !tag || tag>0xfffffff3u || !transport_ready)return -1;
    s->tag=tag;s->index=0;s->cancel=0;s->error=0;s->age=0;s->timed_out=0;
    s->phase=HFR_ALLOCATING;r=bt_service_begin(&s->service,tag+12,channel);
    if(r!=BT_PENDING){s->phase=HFR_IDLE;s->error=(u32)r;}
    return r;
}
int bt_hf_record_feed(BtHfRecord *s,const void *signal,u32 size){
    int r;
    if(!s)return -1;
    if(s->phase==HFR_ALLOCATING || s->phase==HFR_REMOVING){
        r=bt_service_feed(&s->service,signal,size);
        if(r<0){if(s->service.phase==BTS_ERROR_HELD)s->phase=HFR_HELD;return r;}
        if(bt_service_releasable(&s->service)){
            if(!s->error)s->error=s->service.error;
            s->phase=HFR_IDLE;return 0;
        }
        if(s->service.phase==BTS_ALLOCATED){
            if(s->cancel)return remove_record(s);
            return clear_attribute(s);
        }
        if(s->service.phase==BTS_REMOVING)s->phase=HFR_REMOVING;
        return r;
    }
    if(s->phase==HFR_CLEARING){
        r=bt_sdp_remove_response(signal,size,s->tag+8+s->index);
        if(r<0)return r;
        if(r){s->error=0x60000u|(u32)r;return remove_record(s);}
        if(s->cancel)return remove_record(s);
        if(++s->index<3)return clear_attribute(s);
        s->index=0;return send_attribute(s);
    }
    if(s->phase!=HFR_ATTRIBUTES)return -1;
    if(!signal || size!=12)return -1;
    {
        const u8 *p=signal;
        u32 expected=(s->index==4 || s->index==5)?0x3ec3:0x3ec5;
        if((p[0]|(u32)p[1]<<8|(u32)p[2]<<16|(u32)p[3]<<24)!=expected)return -1;
    }
    r=bt_sdp_response(signal,size,s->tag+s->index);
    if(r<0)return r;
    if(r){s->error=(u32)r;return remove_record(s);}
    if(s->cancel)return remove_record(s);
    s->index++;
    if(s->index==BT_HF_ATTRIBUTES){s->phase=HFR_PUBLISHED;s->age=0;return 0;}
    return send_attribute(s);
}
int bt_hf_record_stop(BtHfRecord *s){
    if(!s)return -1;
    s->cancel=1;
    if(s->phase==HFR_PUBLISHED)return remove_record(s);
    /* Await in-flight attribute/registration replies before removing.
     * HELD requires explicit recovery, never blind unload/retry. */
    return s->phase==HFR_IDLE?0:BT_PENDING;
}
void bt_hf_record_tick(BtHfRecord *s,u32 elapsed){
    if(!s)return;
    if(s->phase==HFR_ALLOCATING || s->phase==HFR_REMOVING)bt_service_tick(&s->service,elapsed);
    if(s->phase!=HFR_ALLOCATING && s->phase!=HFR_ATTRIBUTES && s->phase!=HFR_REMOVING && s->phase!=HFR_CLEARING)return;
    if(elapsed>=5000 || s->age>=5000-elapsed){s->age=5000;s->timed_out=1;s->cancel=1;}
    else s->age+=elapsed;
}
int bt_hf_record_releasable(const BtHfRecord *s){
    return s && s->phase==HFR_IDLE && bt_service_releasable(&s->service);
}
