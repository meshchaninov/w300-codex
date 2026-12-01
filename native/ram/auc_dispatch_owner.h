#ifndef CODEX_AUC_DISPATCH_OWNER_H
#define CODEX_AUC_DISPATCH_OWNER_H
#include "api.h"
#ifdef CODEX_DSP_PAUSE
#include "dsp_port_transaction.h"
#endif
typedef struct {
 volatile u32 pid,busy,cancel,generation;
 u32 controller_pid,bluetooth_pid; /* second PID is AUC for this owner */
 volatile u32 sequence,snapshot[26];
 u32 prepared,active,error;
 volatile u32 calls,auc_calls,last_type,last_value,callback_pid,sampled;
 u32 trampoline[4];
 u32 sample[8];
#ifdef CODEX_DSP_PAUSE
 DspPortTransaction port;
 u32 pause_used;
#if CODEX_DSP_PAUSE == 3
 u32 marker_writes,marker_state,marker_offset;
#elif CODEX_DSP_PAUSE >= 4
 u32 monitor_writes,monitor_dirty,monitor_io[3];
#endif
#endif
#ifdef CODEX_DSP_SAME_VALUE
 u32 write_issued; /* one write command maximum per boot-lifetime owner */
#endif
#ifdef CODEX_DSP_BLOCK
 u32 block_index,block_count,block_generation;
 u32 block[192];
#endif
} AucDispatchOwner;
#ifdef CODEX_DSP_PAUSE
#if CODEX_DSP_PAUSE == 3
_Static_assert(sizeof(AucDispatchOwner)==268,"persistent DSP marker ABI");
#elif CODEX_DSP_PAUSE >= 4
_Static_assert(sizeof(AucDispatchOwner)==276,"persistent DSP monitor ABI");
#else
_Static_assert(sizeof(AucDispatchOwner)==256,"persistent DSP pause ABI");
#endif
#elif defined(CODEX_DSP_SAME_VALUE)
_Static_assert(sizeof(AucDispatchOwner)==220,"persistent DSP same-value ABI");
#elif defined(CODEX_DSP_BLOCK)
_Static_assert(sizeof(AucDispatchOwner)==996,"persistent DSP block reader ABI");
int bt_radio_block_copy(AucDispatchOwner*,u32,u32*);
#else
_Static_assert(sizeof(AucDispatchOwner)==216,"persistent AUC observer ABI");
#endif
int bt_radio_probe(AucDispatchOwner*,u32);
void bt_radio_cancel(AucDispatchOwner*);
int bt_radio_snapshot(AucDispatchOwner*,u32*);
void bt_radio_main(void);
void bt_radio_entry(void);
#endif
