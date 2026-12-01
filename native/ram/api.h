#ifndef CODEX_RAM_API_H
#define CODEX_RAM_API_H
typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;
enum {RAM_START=1,RAM_TICK=2,RAM_STOP=3,RAM_MESSAGE=4};
/* Only resident callbacks may be registered with firmware. Module returns 1
 * from STOP while asynchronous cleanup is pending; later event returns 0 when
 * cleanup finishes. Module code must not retain callbacks outside this host. */
typedef struct {
 u32 version;void *context;
 void (*title)(void*,const u16*);
 void (*timer)(void*,u32);
 u32 session;
#ifdef CODEX_BT_OWNER
 /* API 3. Resident Bluetooth broker: no module callbacks are registered. */
 int (*bt_probe)(void*,u32);
 int (*bt_snapshot)(void*,u32*);
 void (*bt_cancel)(void*);
#endif
} RamApi;
typedef struct {
 u32 request_size; u8 request[64];
 u32 response_size; u8 response[128];
} RamMessage;
typedef int (*RamEntry)(const RamApi*,void*,u32,void*);
#endif
