#ifndef CODEX_CONVERSATION_OWNER_H
#define CODEX_CONVERSATION_OWNER_H
#include "bt_hf_owner.h"
/* Trusted, immutable resident exports, resolved by a future native installer.
 * This offline candidate does not accept provider addresses over USB.
 * Do not deploy until code identity/relocations are independently validated.
 */
typedef struct {
    int (*dsp_create)(DspBridgeSession*);
    int (*dsp_request)(DspBridgeSession*,u32);
    int (*route_probe)(RouteOwner*,u32);
    void (*route_cancel)(RouteOwner*);
    int (*hf_probe)(BtHfOwner*,u32);
    int (*hf_bind)(BtHfOwner*,DspBridgeSession*,RouteOwner*);
    int (*hf_audio)(BtHfOwner*,u32);
    void (*hf_cancel)(BtHfOwner*);
    void (*guard_prepare)(BtScoGuard*);
} ConversationApi;
enum { CONV_NEW,CONV_INIT,CONV_LISTEN,CONV_AUDIO,CONV_ROUTE,CONV_DSP,
       CONV_TALK,CONV_STOP_DSP,CONV_STOP_PCM,CONV_STOP_HF,CONV_STOP_ROUTE,
       CONV_DONE,CONV_PINNED,CONV_REARM_HF,CONV_REARM_DSP };
enum { CONV_STOP=1,CONV_HEARTBEAT=2,CONV_RESTART=3 };
typedef struct {
    BtHfOwner hf;
    DspBridgeSession dsp;
    RouteOwner route;
    ConversationApi api;
    volatile u32 pid,ui_pid,phase,error,stop_requested;
    u32 ticks,ui_ticks,stable,keepalive,ignored,wait_phase;
    volatile u32 restart_requested;
    /* First stop trigger, retained until explicit rearm. Cached RAM only. */
    u32 stop_snapshot[8];
    u8 stop_paths[200]; /* Ten stock AUC records, copied at first stop. */
    u32 shared_audio[8]; /* entries,total ticks,current,max,recovered,refusal,count,mode */
} ConversationOwner;
int conversation_create(ConversationOwner*);
int conversation_request(ConversationOwner*,u32);
int conversation_begin(ConversationOwner*);
void conversation_step(ConversationOwner*);
void conversation_main(void);
void conversation_entry(void);
#endif
