#ifndef CODEX_BT_OWNER_H
#define CODEX_BT_OWNER_H
#include "bt_service.h"

/* Resident storage and resident entry point only: no Book/GUI/module pointers.
 * One persistent process per boot. Closing the GUI cannot destroy its queue.
 */
typedef struct {
    volatile u32 pid, busy, cancel, generation;
    u32 controller_pid, bluetooth_pid;
    BtService service; /* worker-owned */
    volatile u32 sequence;
    volatile u32 snapshot[8];
} BtOwner;
int bt_owner_probe(BtOwner *owner,u32 native_service);
void bt_owner_cancel(BtOwner *owner);
int bt_owner_snapshot(BtOwner *owner, u32 *out);
void bt_owner_main(void);
void bt_owner_entry(void);
#endif
