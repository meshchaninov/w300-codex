#include "bt_dte_owner.h"
#define OSE(a,t) ((t)(a))
#define O_ALLOC OSE(0x4418fcdc,void*(*)(u32,u32))
#define O_RECEIVE OSE(0x4418fcf8,void*(*)(const u32*))
#define O_SEND OSE(0x4418fce8,void(*)(void**,u32))
#define O_SENDER OSE(0x4418fd38,u32(*)(void**))
#define O_FREE OSE(0x4418fd08,void(*)(void**))
#define O_CURRENT OSE(0x4418fdf0,u32(*)(void))
#define O_CREATE OSE(0x4418fdd4,u32(*)(u32,const char*,void(*)(void),u32,u8,u32,u32,void*,u16,u32))
#define O_START OSE(0x4418fff4,void(*)(u32))
#define BARRIER() __asm__ volatile("" ::: "memory")
enum { INIT=0x43445810, PROBE=0x43445811, CANCEL=0x43445812, PING=0x43445813 };
typedef struct { u32 id; BtDteOwner *owner; } InitSignal;
static void publish(BtDteOwner *o, u32 registered, u32 ignored) {
    o->sequence++; BARRIER();
    o->snapshot[0]=o->service.phase;
    o->snapshot[1]=o->service.tag;
    o->snapshot[2]=o->service.error;
    o->snapshot[3]=o->service.channel;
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
    BARRIER(); o->sequence++;
}
static int send_simple(BtDteOwner *o,u32 id) {
    void *signal=O_ALLOC(4,id);
    if (!signal) return -1;
    O_SEND(&signal,o->pid);
    return 0;
}
int bt_dte_owner_probe(BtDteOwner *o,u32 native_service) {
    InitSignal *init;
    u32 pid;
    if (!o || native_service>1 || o->busy || o->generation>=65535 || !bt_native_matches()) return -1;
    if (!o->pid) {
        o->bluetooth_pid=*(const volatile u32 *)0x4c0ba03c;
        if (!o->bluetooth_pid || o->bluetooth_pid==~0u) return -1;
        o->controller_pid=O_CURRENT();
        init=O_ALLOC(sizeof(*init),INIT);
        if (!init) return -1;
        init->owner=o;
        pid=O_CREATE(0,"CodexBtDteOwner",bt_dte_owner_entry,16384,30,0,0,0,0,0);
        if (!pid || pid==~0u) { O_FREE((void**)&init); return -1; }
        o->pid=pid; BARRIER();
        O_START(pid);
        O_SEND((void**)&init,pid);
    }
    /* Commands are submitted by the MMI owner, never by AT callbacks. */
    if (O_CURRENT()!=o->controller_pid) return -1;
    o->generation++; o->cancel=0; o->busy=1; BARRIER();
    if (send_simple(o,native_service?PROBE:PING)) { o->busy=0; return -1; }
    return 0;
}
void bt_dte_owner_cancel(BtDteOwner *o) {
    if (!o || !o->pid || !o->busy || o->cancel) return;
    o->cancel=1; BARRIER();
    /* If alloc fails, the flag still takes effect on the next native reply. */
    (void)send_simple(o,CANCEL);
}
int bt_dte_owner_snapshot(BtDteOwner *o,u32 *out) {
    u32 before,i;
    if (!o || !out) return -1;
    before=o->sequence; BARRIER();
    if (before&1) return -1;
    for (i=0;i<16;i++) out[i]=o->snapshot[i];
    BARRIER();
    if (before!=o->sequence) return -1;
    /* Busy/cancel are control-plane fields, intentionally read separately. */
    out[6]=o->busy; out[7]=o->cancel;
    return 0;
}
void bt_dte_owner_main(void) {
    static const u32 first[]={1,INIT};
    static const u32 all[]={0};
    BtDteOwner *o;
    void *signal=O_RECEIVE(first);
    u32 registered=0,ignored=0,id,source,handled;
    o=((InitSignal*)signal)->owner;
    O_FREE(&signal);
    o->manager_pid=*(const volatile u32*)0x4c03a0f8;
    for (;;) {
        signal=O_RECEIVE(all);
        source=O_SENDER(&signal); id=*(u32*)signal;
        handled=0;
        if (source==o->controller_pid && id==PING && o->busy &&
            bt_service_releasable(&o->service)) {
            registered=2; ignored=0; handled=1;
        } else if (source==o->controller_pid && id==PROBE && o->busy &&
            bt_service_releasable(&o->service)) {
            registered=0; ignored=0;
            bt_dte_init(&o->dte);
            if(bt_dte_claim(&o->dte,o->pid))o->service.error=0xd001;
            else {
                o->dte.accepting=1;o->dte.echo=1;
                bt_service_begin(&o->service,0x43440000u|o->generation,0);
            }
            handled=1;
        } else if (source==o->controller_pid && id==CANCEL) {
            o->dte.accepting=0;bt_service_stop(&o->service);
        } else if (source==o->bluetooth_pid && (id==0x3ec8 || id==0x3ec9)) {
            /* The exact stock producer emits 20 bytes for 3ec8 and a status
             * at +8 for 3ec9. Never parse arbitrary senders as native replies. */
            if (bt_service_feed(&o->service,signal,id==0x3ec8?20:9)) ignored++;
            handled=1;
            if (o->service.phase==BTS_ALLOCATED) registered=1;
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
        if(o->cancel){o->dte.accepting=0;bt_service_stop(&o->service);}
        if(bt_service_releasable(&o->service)){
            o->dte.accepting=0;
            if(o->dte.claimed && !o->dte.slot[6])bt_dte_release(&o->dte);
            if(!o->dte.claimed && (handled || o->cancel))o->busy=0;
        }
        publish(o,registered,ignored);
    }
}
