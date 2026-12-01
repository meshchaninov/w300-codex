#ifndef CODEX_RESIDENT_PROVIDER_H
#define CODEX_RESIDENT_PROVIDER_H
#include "api.h"
/* Manifest pointers are used only during this call; none are stored in the
 * published descriptor. Code and descriptor live until handset reboot. */
typedef struct {
    u32 kind,size,fnv,reloc_count;
    const u32*relocs;
    const char*key;
} ResidentSpec;
typedef struct {u32 magic,abi,kind,size,fnv,code;} ResidentProvider;
enum { RP_NONE,RP_INSTALLED,RP_REUSED,RP_NO_MEMORY,RP_INVALID,RP_UNCONFIRMED };
ResidentProvider*resident_provider_find(const ResidentSpec*);
ResidentProvider*resident_provider_install(const ResidentSpec*,const u8*,u32*);
int resident_provider_valid(const ResidentSpec*,const ResidentProvider*);
#endif
