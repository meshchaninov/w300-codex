#ifndef CODEX_DSP_PORT_TRANSACTION_H
#define CODEX_DSP_PORT_TRANSACTION_H
#include "api.h"
/* Keep this in the persistent owner. A timeout/bad reply poisons further sends
 * until the outstanding operation has been explicitly reconciled. */
typedef struct {u32 uncertain,sends,replies,waits,status,opcode,reply_opcode,reply_slot,reply_port;} DspPortTransaction;
/* Only slot0 source/sink disconnect/reconnect. Must run in native AUC process.
 * Successful transport acknowledgement does NOT prove PCM IRQ quiescence. */
int dsp_port_transaction(DspPortTransaction*,u32 kind,u32 enabled);
#endif
