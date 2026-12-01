/* Emulator fixture ONLY. Installed v3 cannot finish this timer-based STOP. */
#include "../ram/api.h"
__attribute__((section(".text.entry")))
int module_entry(const RamApi *api,void *state,u32 event,void *payload){
    u32 *remaining=state;(void)payload;
    if(event==RAM_START){*remaining=0;return 0;}
    if(event==RAM_STOP){*remaining=2;api->timer(api->context,25);return 1;}
    if(event==RAM_TICK && *remaining){
        --*remaining;
        if(*remaining){api->timer(api->context,25);return 1;}
    }
    return 0;
}
