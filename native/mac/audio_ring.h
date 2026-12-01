#ifndef W300_AUDIO_RING_H
#define W300_AUDIO_RING_H
#include <stddef.h>
#include <stdint.h>
typedef struct W300AudioRing W300AudioRing;
/* One producer, one consumer. No allocation/locks in callback operations.
 * Full rings discard new samples. Reader zero-fills any audio underrun.
 * Flush is called only by producer and applied only by consumer. */
W300AudioRing *w300_ring_create(uint32_t capacity);
void w300_ring_destroy(W300AudioRing *ring);
uint32_t w300_ring_write(W300AudioRing *ring,const float *samples,uint32_t count);
uint32_t w300_ring_read(W300AudioRing *ring,float *samples,uint32_t count);
uint32_t w300_ring_available(const W300AudioRing *ring);
void w300_ring_flush(W300AudioRing *ring);
uint64_t w300_ring_dropped(const W300AudioRing *ring);
typedef struct W300AudioControl W300AudioControl;
W300AudioControl *w300_control_create(void);
void w300_control_destroy(W300AudioControl *control);
void w300_control_stop(W300AudioControl *control);
int w300_control_stopped(const W300AudioControl *control);
#endif
