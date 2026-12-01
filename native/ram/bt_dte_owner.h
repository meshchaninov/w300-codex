#ifndef CODEX_BT_DTE_OWNER_H
#define CODEX_BT_DTE_OWNER_H
#include "bt_service.h"
#include "bt_dte.h"

/* Resident storage and resident entry point only: no Book/GUI/module pointers.
 * One persistent process per boot. Closing the GUI cannot destroy its queue.
 */
typedef struct {
    volatile u32 pid, busy, cancel, generation;
    u32 controller_pid, bluetooth_pid;
    BtDte dte;
    u32 manager_pid;
    BtService service; /* worker-owned */
    volatile u32 sequence;
    volatile u32 snapshot[16];
} BtDteOwner;
int bt_dte_owner_probe(BtDteOwner *owner,u32 native_service);
void bt_dte_owner_cancel(BtDteOwner *owner);
int bt_dte_owner_snapshot(BtDteOwner *owner, u32 *out);
void bt_dte_owner_main(void);
void bt_dte_owner_entry(void);
#endif
