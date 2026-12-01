#ifndef CODEX_BT_SERVICE_H
#define CODEX_BT_SERVICE_H
#include "bt_native.h"

enum { BTS_IDLE, BTS_REGISTERING, BTS_ALLOCATED, BTS_REMOVING, BTS_ERROR_HELD };
typedef struct {
    u32 phase, tag, handle, cancelling, timed_out, age_ms, error;
    u32 channel;
} BtService;
/* These functions belong to ONE OSE worker. A UI may only request stop
 * through that worker's queue. No calls to GUI or MMI APIs are made here.
 * ALLOCATED is a raw RFCOMM service, not an advertised HFP implementation.
 */
int bt_service_begin(BtService *s, u32 unique_tag, u8 channel);
int bt_service_stop(BtService *s);
int bt_service_feed(BtService *s, const void *signal, u32 size);
void bt_service_tick(BtService *s, u32 elapsed_ms);
int bt_service_releasable(const BtService *s);
#endif
