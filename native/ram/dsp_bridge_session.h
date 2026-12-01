#ifndef CODEX_DSP_BRIDGE_SESSION_H
#define CODEX_DSP_BRIDGE_SESSION_H
#include "dsp_bridge_lease.h"
enum { DBS_NEW, DBS_READY, DBS_STARTING, DBS_RUNNING, DBS_STOPPING, DBS_DONE, DBS_PINNED, DBS_WAIT_PATH };
enum { DBS_START=1, DBS_STOP=2, DBS_KEEPALIVE=3, DBS_REARM=4 };
typedef struct {
    AucDispatchOwner audio;
    DspBridgeLease lease;
    volatile u32 phase,error,stop_requested;
    u32 controller_pid,generation,pending,tag,seen,callback_result;
    u32 ack_ticks,idle_ticks,ignored;
    volatile u32 rearm_pending;
    u32 defer_ticks,defer_stable,deferrals;
} DspBridgeSession;
/* Storage AND this code must remain resident until the phone reboots. The
 * controller is another persistent process, never a GUI module address. */
int dsp_session_create(DspBridgeSession*);
int dsp_session_request(DspBridgeSession*,u32);
void dsp_session_main(void);
void dsp_session_entry(void);
int dsp_session_releasable(const volatile DspBridgeSession*);
#endif
