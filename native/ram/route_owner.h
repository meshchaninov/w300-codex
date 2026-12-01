#ifndef CODEX_ROUTE_OWNER_H
#define CODEX_ROUTE_OWNER_H
#include "api.h"
#ifdef CODEX_ROUTE_PCM_LINE
#define ROUTE_FIELDS 5
#define ROUTE_WORDS 28
#define ROUTE_KEY "codex_route_2"
#define ROUTE_MAGIC 0x43525432u
#else
#define ROUTE_FIELDS 4
#define ROUTE_WORDS 26
#define ROUTE_KEY "codex_route_1"
#define ROUTE_MAGIC 0x43525431u
#endif
typedef struct {
 volatile u32 pid,busy,cancel,generation;
 u32 controller_pid,auc_pid;
 volatile u32 sequence,snapshot[ROUTE_WORDS];
 u32 phase,error,native_status,held,apply_sends,restore_sends,ignored,tag,backup_kind;
 u32 backup[ROUTE_FIELDS],expected[ROUTE_FIELDS],identity[4],step,touched;
} RouteOwner;
#ifdef CODEX_ROUTE_PCM_LINE
_Static_assert(sizeof(RouteOwner)==240,"route PCM owner ABI");
#else
_Static_assert(sizeof(RouteOwner)==224,"route owner ABI");
#endif
#ifndef CODEX_ROUTE_TYPES_ONLY
int bt_radio_probe(RouteOwner*,u32);
void bt_radio_cancel(RouteOwner*);
int bt_radio_snapshot(RouteOwner*,u32*);
void bt_radio_main(void);
void bt_radio_entry(void);
#endif
#endif
