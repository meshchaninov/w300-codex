#ifndef CODEX_BT_NATIVE_H
#define CODEX_BT_NATIVE_H
#include "api.h"

/* R4EA031 only. These are asynchronous REQUEST bindings, not a headset.
 * Call from an owned OSE process whose signal queue is drained until all
 * resources are released. Never call from the MMI timer or AT process.
 * Service ownership exists; SCO event ownership is not yet enabled live.
 */
enum { BT_PENDING=1, BT_BAD_ARGUMENT=-1, BT_WRONG_FIRMWARE=-2 };
typedef struct { u8 bytes[316]; } BtServiceConfig;
typedef struct { u8 bytes[24]; } BtSyncConfig;
typedef struct { u8 bytes[6]; } BtAddress;
typedef struct {
    u32 signal, tag, status, handle;
    u8 service, channel;
} BtServiceResponse;

int bt_native_matches(void);
int bt_service_register(u32 tag, u8 channel);
int bt_service_deregister(u32 tag, u32 owned_handle);
/* Only our service33 RFCOMM ConnectionRef from authenticated CONNECTED. */
int bt_connection_disconnect(u32 tag,u32 owned_connection);
int bt_service_response(const void *signal, u32 length, u32 expected_tag,
                        BtServiceResponse *out);
/* FFFF creates a new link by peer address; other values refer to existing
 * synchronous handles, NEVER an ACL or RFCOMM handle. */
int bt_sync_connect(u32 tag, u16 sync_handle, const BtAddress *peer);
/* Marshalling only: caller must own a matching, non-null native pending SCO
 * indication. The stock accept consumes a global pointer without checking. */
int bt_sync_accept(u32 tag, u16 sync_handle, const BtAddress *peer);
/* Same request, submitted from the stock callback with our resident process
 * as reply owner. Caller must have excluded the original accept/reject path. */
int bt_sync_accept_as(u32 tag,const BtAddress *peer,u32 reply_owner);
int bt_sync_disconnect(u32 tag, const BtAddress *peer);

/* No PCM_Set or Audio_Set wrapper is exposed here: neither one has yet
 * been shown to route the local microphone and ear speaker to SCO.
 */
#endif
