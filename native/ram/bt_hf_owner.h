#ifndef CODEX_BT_HF_OWNER_H
#define CODEX_BT_HF_OWNER_H
#include "bt_hf_record.h"
#include "hfp_hf.h"
#include "bt_dte.h"
#include "bt_peer.h"
#include "bt_sco_session.h"
#include "bt_incoming.h"
#include "bt_sco_guard.h"
#include "audio_path.h"
#ifdef CODEX_HF_CLOSE_BARRIER
#include "audio_close_barrier.h"
#endif

/* Resident storage and resident entry point only: no Book/GUI/module pointers.
 * One persistent process per boot. Closing the GUI cannot destroy its queue.
 */
typedef struct {
    volatile u32 pid, busy, cancel, generation;
    u32 controller_pid, bluetooth_pid;
    BtDte dte;
    u32 manager_pid;
    BtHfRecord record; /* worker-owned */
    volatile u32 sequence;
    volatile u32 snapshot[29];
    Hf hf;
    u32 ready_count;
    BtPeer peer;
    BtScoSession sco;
    BtIncoming incoming;
    BtScoGuard guard;
    u32 close_tag,close_phase,close_error;
    u32 close_connection,close_dte_generation;
    u32 sco_generation;
    AudioPath audio;
    u32 audio_generation;
#ifdef CODEX_HF_CLOSE_BARRIER
    AudioCloseBarrier bridge;
    volatile u32 bridge_bound,bridge_close_requested,bridge_sco_stop;
#endif
} BtHfOwner;
#ifdef CODEX_HF_CLOSE_BARRIER
_Static_assert(sizeof(BtHfOwner)==1796,"HF interlocked audio owner ABI");
int bt_hf_owner_bind_audio(BtHfOwner*,DspBridgeSession*,RouteOwner*);
#else
_Static_assert(sizeof(BtHfOwner)==1772,"HF audio owner ABI");
#endif
int bt_hf_owner_probe(BtHfOwner *owner,u32 native_service);
void bt_hf_owner_cancel(BtHfOwner *owner);
int bt_hf_owner_sco(BtHfOwner*,u32 stop);
int bt_hf_owner_audio(BtHfOwner*,u32 stop);
int bt_hf_owner_snapshot(BtHfOwner *owner, u32 *out);
void bt_hf_owner_main(void);
void bt_hf_owner_entry(void);
#endif
