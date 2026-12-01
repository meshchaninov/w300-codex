#ifndef CODEX_BT_INCOMING_H
#define CODEX_BT_INCOMING_H
#include "bt_native.h"
enum { BTI_OFF, BTI_STARTING, BTI_ON, BTI_STOPPING, BTI_FAILED, BTI_STUCK };
typedef struct { u32 phase,tag,error,events,last_type,peer_matches,exclusive,stop; } BtIncoming;
int bt_incoming_begin(BtIncoming*,u32);
void bt_incoming_stop(BtIncoming*);
int bt_incoming_feed(BtIncoming*,const void*,u32,const u8*,u32);
int bt_incoming_released(const BtIncoming*);
#endif
