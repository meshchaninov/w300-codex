#ifndef CODEX_BT_PEER_H
#define CODEX_BT_PEER_H
#include "api.h"
typedef struct {
    u32 connection,opens,closes;
    u8 address[6],mapped_type,reason;
} BtPeer;
_Static_assert(sizeof(BtPeer)==20,"Peer ABI");
/* Only authenticated native Bluetooth sender. These are service33 RFCOMM
 * indications, not HCI ACL/SCO handles. Returns 1 on change, 0 duplicate,
 * -1 unrelated/malformed. No pointers into the signal are retained. */
int bt_peer_feed(BtPeer*,const void*,u32 length,u32 registration_tag,u32 service_handle);
#endif
