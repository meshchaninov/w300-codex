#ifndef CODEX_BT_ROM_OWNER_H
#define CODEX_BT_ROM_OWNER_H
#include "api.h"
/* Persistent, read-only controller probe. No audio or generic HCI access. */
typedef struct {
 volatile u32 pid,busy,cancel,generation;
 u32 controller_pid,bluetooth_pid;
 volatile u32 sequence;
 volatile u32 snapshot[26]; /* header[8], revision[64], cached PCM[5]+padding */
 volatile u32 address; /* aligned low ROM address; never MMIO */
} BtRadioOwner;
int bt_radio_probe(BtRadioOwner*,u32);
void bt_radio_cancel(BtRadioOwner*);
int bt_radio_snapshot(BtRadioOwner*,u32*);
void bt_radio_main(void);
void bt_radio_entry(void);
#endif
