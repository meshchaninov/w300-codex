#ifndef CODEX_BT_HF_RECORD_H
#define CODEX_BT_HF_RECORD_H
#include "bt_sdp.h"
enum { HFR_IDLE,HFR_ALLOCATING,HFR_ATTRIBUTES,HFR_PUBLISHED,HFR_REMOVING,HFR_HELD,HFR_CLEARING };
typedef struct {
    BtService service;
    u32 phase,tag,index,cancel,error,age,timed_out;
} BtHfRecord;
/* Isolated candidate: caller owns a persistent OSE worker, authenticates
 * the Bluetooth sender, drains late replies and supplies a monotonic tick.
 * transport_ready means RFCOMM accept/read/write and HF negotiation already
 * work. Publishing a record does NOT establish SCO or an audio route.
 * Use a fresh tag range [tag,tag+12] on every invocation. */
int bt_hf_record_begin(BtHfRecord *s,u32 tag,u8 channel,int transport_ready);
int bt_hf_record_feed(BtHfRecord *s,const void *signal,u32 size);
int bt_hf_record_stop(BtHfRecord *s);
void bt_hf_record_tick(BtHfRecord *s,u32 elapsed_ms);
int bt_hf_record_releasable(const BtHfRecord *s);
#endif
