#ifndef CODEX_PROFILE_OWNER_H
#define CODEX_PROFILE_OWNER_H
#include "api.h"
typedef struct {
 volatile u32 pid,busy,cancel,generation;
 u32 controller_pid,auc_pid;
 volatile u32 sequence,snapshot[26];
 u32 phase,error,native_status,held,apply_sends,restore_sends,ignored,tag,backup_kind;
} ProfileOwner;
_Static_assert(sizeof(ProfileOwner)==168,"profile owner ABI");
int bt_radio_probe(ProfileOwner*,u32);
void bt_radio_cancel(ProfileOwner*);
int bt_radio_snapshot(ProfileOwner*,u32*);
void bt_radio_main(void);
void bt_radio_entry(void);
#endif
