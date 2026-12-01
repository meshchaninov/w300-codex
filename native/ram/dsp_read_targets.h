/* Fixed DSP word addresses, never host-supplied addresses. Read pairs only. */
#ifndef CODEX_DSP_READ_TARGETS_H
#define CODEX_DSP_READ_TARGETS_H
#define DSP_READ_TARGET_COUNT 9u
static const u32 dsp_read_targets[DSP_READ_TARGET_COUNT]={
 0x80,0xaf16,0xb10c,0x9e4f,0x1422,0x130e,0x2e30,0x2b80,0x2b84
};
#endif
