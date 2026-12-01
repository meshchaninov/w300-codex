#ifndef CODEX_BT_SCO_GUARD_H
#define CODEX_BT_SCO_GUARD_H
#include "api.h"
#define BT_SCO_ADMIT 0x43445816u
/* Boot-lifetime scoped SCO gate. Foreign/nonadmitted requests retain stock policy.
 * The copied vtable and trampoline remain valid after the GUI bank is erased. */
typedef struct {
    u32 prepared, target, active, error;
    volatile u32 calls, matches, caller;
    u8 peer[8];
    u32 table[17];
    u32 trampoline[4];
    volatile u32 accept_mode, accepts, suppressed, last_pending, decision;
    u32 stock_subscription_tag;
    volatile u32 deferred_pending,requests;
} BtScoGuard;
_Static_assert(sizeof(BtScoGuard)==152,"SCO policy gate ABI");
void bt_sco_guard_prepare(BtScoGuard*);
int bt_sco_guard_install(BtScoGuard*,const u8 peer[6]);
int bt_sco_guard_restore(BtScoGuard*);
void bt_sco_guard_accept_pending(BtScoGuard*);
u32 bt_sco_guard_callback(void*,void*,BtScoGuard*);
#endif
