#include "bt_service.h"

static int remove_owned(BtService *s) {
    int result;
    /* Keep the handle until a matching successful removal response. */
    s->phase=BTS_REMOVING; s->age_ms=0; s->timed_out=0;
    result=bt_service_deregister(s->tag,s->handle);
    if (result!=BT_PENDING) { s->phase=BTS_ERROR_HELD; s->error=(u32)result; }
    return result;
}
int bt_service_begin(BtService *s, u32 unique_tag, u8 channel) {
    int result;
    if (!s || !unique_tag || s->phase!=BTS_IDLE || s->handle)
        return BT_BAD_ARGUMENT;
    s->tag=unique_tag; s->phase=BTS_REGISTERING; s->cancelling=0;
    s->age_ms=0; s->timed_out=0; s->error=0; s->channel=0;
    result=bt_service_register(unique_tag,channel);
    if (result!=BT_PENDING) { s->phase=BTS_IDLE; s->error=(u32)result; }
    return result;
}
int bt_service_stop(BtService *s) {
    if (!s) return BT_BAD_ARGUMENT;
    s->cancelling=1;
    if (s->phase==BTS_ALLOCATED || (s->phase==BTS_ERROR_HELD && s->handle))
        return remove_owned(s);
    return s->phase==BTS_IDLE ? 0 : BT_PENDING;
}
int bt_service_feed(BtService *s, const void *signal, u32 size) {
    BtServiceResponse response;
    if (!s || bt_service_response(signal,size,s->tag,&response)) return BT_BAD_ARGUMENT;
    if (s->phase==BTS_REGISTERING && response.signal==0x3ec8) {
        s->age_ms=0;
        if (response.status) {
            s->error=response.status; s->phase=BTS_IDLE;
            return 0;
        }
        /* A malformed successful reply does NOT prove no resource exists. */
        if (!response.handle || response.handle==~0u || response.service!=33) {
            s->error=(u32)BT_BAD_ARGUMENT; s->phase=BTS_ERROR_HELD;
            return BT_BAD_ARGUMENT;
        }
        s->handle=response.handle; s->channel=response.channel;
        s->phase=BTS_ALLOCATED;
        if (s->cancelling) return remove_owned(s);
        return 0;
    }
    if (s->phase==BTS_REMOVING && response.signal==0x3ec9) {
        s->error=response.status;
        if (response.status) s->phase=BTS_ERROR_HELD;
        else { s->handle=0; s->channel=0; s->phase=BTS_IDLE; }
        return response.status ? BT_BAD_ARGUMENT : 0;
    }
    return BT_BAD_ARGUMENT;
}
void bt_service_tick(BtService *s, u32 elapsed_ms) {
    if (!s || (s->phase!=BTS_REGISTERING && s->phase!=BTS_REMOVING)) return;
    if (elapsed_ms>=5000 || s->age_ms>=5000-elapsed_ms) {
        s->age_ms=5000; s->timed_out=1; s->cancelling=1;
        /* A timeout can't cancel an already-sent native request. Stay
         * pinned and drain its eventual reply; never unload on timeout. */
    } else s->age_ms+=elapsed_ms;
}
int bt_service_releasable(const BtService *s) {
    return s && s->phase==BTS_IDLE && !s->handle;
}
