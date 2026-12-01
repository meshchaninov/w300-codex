#ifndef CODEX_AUDIO_CLOSE_BARRIER_H
#define CODEX_AUDIO_CLOSE_BARRIER_H
#include "audio_path.h"
#include "dsp_bridge_session.h"
#define CODEX_ROUTE_TYPES_ONLY
#include "route_owner.h"
#ifndef CODEX_ROUTE_PCM_LINE
#error "Audio close barrier requires route2"
#endif
/* All three objects must be validated, exclusively owned resident providers.
 * Only the owning HFP process may call feed/stop; in particular feed briefly
 * suppresses the stock helper's eager cancellation of a late open reply.
 * This helper does NOT initiate restoration. A persistent coordinator must
 * request DSP stop, then route cancellation, before this permits AUC close.
 */
typedef struct {
    AudioPath*path;
    const volatile DspBridgeSession*dsp;
    const volatile RouteOwner*route;
} AudioCloseBarrier;
int audio_barrier_ready(const AudioCloseBarrier*);
int audio_barrier_stop(AudioCloseBarrier*);
int audio_barrier_feed(AudioCloseBarrier*,const void*,u32);
#endif
