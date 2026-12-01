#ifndef CODEX_AUDIO_PATH_H
#define CODEX_AUDIO_PATH_H
#include "api.h"
/* R4EA031 AUC request ABI, NOT a proven local codec <-> SCO bridge.
 * Only an owning resident process may use these asynchronous requests.
 * HF worker exposes an explicit local baseline probe. All handles are six-byte descriptors.
 */
typedef struct { u8 bytes[6]; } AudioPathHandle;
typedef struct { int priority,source,sink,frequency,flag,gain; } AudioPathConfig;
enum { AP_IDLE, AP_OPENING, AP_OPEN, AP_CLOSING, AP_HELD };
typedef struct {
    u32 phase,tag,error,cancel;
    AudioPathHandle handle;
} AudioPath;
int audio_path_open(u32 tag,const AudioPathConfig *config);
int audio_path_close(u32 tag,const AudioPathHandle *handle);
int audio_path_begin(AudioPath *path,u32 tag,const AudioPathConfig *config);
int audio_path_stop(AudioPath *path);
/* Caller must check the sender is AUC, whose PID is at 0x4c0ba0bc. */
int audio_path_feed(AudioPath *path,const void *signal,u32 length);
#endif
