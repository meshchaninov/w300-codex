#ifndef CODEX_BT_SDP_H
#define CODEX_BT_SDP_H
#include "bt_service.h"

/* R4EA031 SR_ATTRIBUTE_SET uses a 1501-byte typed value, not an SDP
 * descriptor pointer. First byte is a native enum; the rest is wire data
 * including the length byte for sequences/strings. Owned OSE worker only.
 * This candidate is NOT linked into the installed resident. */
typedef struct { u8 bytes[1501]; } BtSdpValue;
enum { BT_HF_ATTRIBUTES=8 };
int bt_hf_attribute(u32 index,u8 channel,u16 *attribute,BtSdpValue *value);
int bt_sdp_set_hf(const BtService *owned,u32 tag,u32 index);
int bt_sdp_response(const void *signal,u32 size,u32 expected_tag);
int bt_sdp_remove_default(const BtService *owned,u32 tag,u32 index);
int bt_sdp_remove_response(const void*,u32,u32);
#endif
