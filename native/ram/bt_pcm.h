#ifndef CODEX_BT_PCM_H
#define CODEX_BT_PCM_H
#include "api.h"
/* R4EA031 transport only. PCM configuration is NOT a local codec/SCO bridge.
 * Caller must own a persistent Bluetooth signal receiver and authenticate
 * response sender. Do not call from AT/MMI. Not linked into resident v4.
 */
typedef struct {u8 bytes[5];} BtPcmConfig;
enum {PCM_IDLE,PCM_SETTING,PCM_SET,PCM_RESTORING,PCM_HELD};
typedef struct {
    u32 phase,tag,cancel,error,restore_error;
    BtPcmConfig saved;
} BtPcm;
int bt_pcm_request(u32 tag,const BtPcmConfig *config);
int bt_pcm_begin(BtPcm*,u32 tag,const BtPcmConfig *saved,const BtPcmConfig *desired);
int bt_pcm_stop(BtPcm*);
int bt_pcm_feed(BtPcm*,const void *signal,u32 length);
#endif
