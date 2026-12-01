#ifndef CODEX_HFP_HF_H
#define CODEX_HFP_HF_H
#include "api.h"
enum {HF_OFF,HF_BRSF,HF_CIND_NAMES,HF_CIND_VALUES,HF_CMER,HF_READY,HF_FAILED};
enum {HF_OK,HF_BAD_LINE,HF_OVERFLOW,HF_REMOTE_ERROR,HF_TIMEOUT,HF_SEQUENCE};
typedef struct {
    u32 phase,error,age,features,seen,count;
    u32 call_index,setup_index,held_index;
    u8 call,setup,held,tx_size;
    u16 used;
    char tx[32],line[512];
} Hf;
void hf_begin(Hf *h);
void hf_stop(Hf *h);
void hf_feed(Hf *h,const u8 *data,u32 size);
void hf_tick(Hf *h,u32 milliseconds);
u32 hf_take(Hf *h,u8 *out);
#endif
