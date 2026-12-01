#ifndef CODEX_BT_DTE_H
#define CODEX_BT_DTE_H
#include "api.h"
/* R4EA031 native DTE structures. All storage and callbacks must remain alive
 * for the entire OSE worker lifetime, including after its GUI is closed. */
typedef struct {
    u32 slot[13]; /* Must be first: incoming open callback supplies this pointer. */
    u32 context[5];
    u32 config[12];
    u32 initialized, claimed, pid, accepting, echo;
    u32 opens, closes, rx_bytes, tx_bytes, errors, flow_events, last_flow;
    u32 last_size;
    u8 last[512];
} BtDte;
void bt_dte_init(BtDte *d);
int bt_dte_claim(BtDte *d,u32 pid);
int bt_dte_release(BtDte *d);
int bt_dte_feed(BtDte *d,void **signal,u32 size,u32 sender,u32 bt_pid,u32 manager_pid);
int bt_dte_write(BtDte *d,const u8 *data,u32 size);
#endif
