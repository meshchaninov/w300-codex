#ifndef CODEX_BT_SCO_SESSION_H
#define CODEX_BT_SCO_SESSION_H
#include "bt_native.h"
#include "bt_sco_event.h"
enum { SCO_IDLE,SCO_CONNECTING,SCO_OPEN,SCO_CLOSING,SCO_FAILED };
typedef struct {
    u32 phase,tag,status,handle,events,cancel;
    BtAddress peer;
} BtScoSession;
/* Outgoing link only. No incoming accept, codec, PCM or audio writes.
 * Authenticate sender in the persistent owner before feeding events. */
int bt_sco_begin(BtScoSession*,u32,const u8 peer[6],int control_ready);
int bt_sco_accept_owned(BtScoSession*,u32,const u8 peer[6],u32 reply_owner);
void bt_sco_stop(BtScoSession*);
int bt_sco_feed(BtScoSession*,const void*,u32);
int bt_sco_releasable(const BtScoSession*);
#endif
