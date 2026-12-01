#ifndef CODEX_BT_SCO_EVENT_H
#define CODEX_BT_SCO_EVENT_H
#include "api.h"
typedef struct {
    u32 signal,tag;
    u8 peer[6],parameters[16];
    u16 handle;
    u8 reason;
} BtScoEvent;
/* Authenticate native sender before calling. Exact known event sizes only.
 * Successful parsing does not mean the local codec is routed to the link. */
int bt_sco_event(const void*,u32 length,u32 tag,const u8 peer[6],BtScoEvent*);
#endif
