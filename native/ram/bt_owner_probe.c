#include "api.h"
typedef struct { u32 values[8]; } Probe;
static void show(const RamApi *a,Probe *p) {
    const u16 *label=L"BT worker waiting";
    if (a->bt_snapshot(a->context,p->values)) label=L"BT snapshot busy";
    else if (p->values[0]==1) label=L"BT registering";
    else if (p->values[0]==3) label=L"BT removing service";
    else if (p->values[0]==4 || p->values[2]) label=L"BT probe error";
    else if (!p->values[6] && p->values[4]==2) label=L"BT worker ready";
    else if (!p->values[6] && p->values[4]==1) label=L"BT worker probe OK";
    a->title(a->context,label);
}
int module_entry(const RamApi *a,void *state,u32 event,void *data) {
    Probe *p=state;u32 i;
    if (!a || a->version<3) return -1;
    if (event==RAM_START) {
        if (a->bt_probe(a->context,0)) { a->title(a->context,L"BT worker unavailable");return -1; }
        a->title(a->context,L"Starting BT worker");a->timer(a->context,200);
    } else if (event==RAM_TICK) {
        show(a,p);a->timer(a->context,200);
    } else if (event==RAM_STOP) {
        a->bt_cancel(a->context);
        /* The resident worker owns its data/code and finishes independently. */
        return 0;
    } else if (event==RAM_MESSAGE) {
        RamMessage *m=data;
        if (!m || m->request_size!=1 || m->request[0]>1) return -1;
        if (m->request[0]==1 && a->bt_probe(a->context,1)) return -1;
        if (a->bt_snapshot(a->context,p->values)) return -1;
        for (i=0;i<32;i++) m->response[i]=((u8*)p->values)[i];
        m->response_size=32;
    }
    return 0;
}
