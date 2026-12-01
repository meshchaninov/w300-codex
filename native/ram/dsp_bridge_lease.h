#ifndef CODEX_DSP_BRIDGE_LEASE_H
#define CODEX_DSP_BRIDGE_LEASE_H
#include "auc_dispatch_owner.h"
/* Experimental split transaction. Must reside with the owner until restored.
 * This is NOT a standalone deployable worker: an AUC-context dispatcher and
 * a persistent HFP/route close barrier are required before handset use.
 */
enum { DSP_LEASE_IDLE, DSP_LEASE_ACTIVE, DSP_LEASE_STOPPING,
       DSP_LEASE_PINNED, DSP_LEASE_DONE, DSP_LEASE_STARTING, DSP_LEASE_WAIT_PATH };
/* WAIT_PATH means STOP touched no DSP ports/program/registers. It may be
 * reconsidered only after the native path count returns to one; all guards
 * execute again. It is never a retry of an uncertain DSP transaction. */
typedef struct { volatile u32 phase; u32 owner; } DspBridgeLease;
int dsp_lease_start(AucDispatchOwner*,DspBridgeLease*);
int dsp_lease_stop(AucDispatchOwner*,DspBridgeLease*);
#endif
