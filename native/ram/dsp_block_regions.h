#ifndef CODEX_DSP_BLOCK_REGIONS_H
#define CODEX_DSP_BLOCK_REGIONS_H
#define DSP_READ_TARGET_COUNT 4u
#define DSP_BLOCK_PAIRS 192u
#define DSP_BLOCK_CHUNK 24u
/* DSP word addresses; each transaction reads an aligned pair of16-bit words.
 * Fixed code/configuration regions only, never host-supplied addresses. */
static const u32 dsp_block_regions[DSP_READ_TARGET_COUNT][2]={
 {0x80,192}, /* Base PCM IRQ handler byte100..3d6, rounded up to byte400. */
 {0x2e2c,16}, /* PCM recipe, bank selector and enable flags. */
 {0x2b70,16}, /* Base PCM frame counters and RX/TX pointers. */
 {0xb0f0,24} /* Base PCM function descriptors. */
};
#endif
