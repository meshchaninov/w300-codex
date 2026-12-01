#include "api.h"
#ifndef DEMO_VERSION
#define DEMO_VERSION 1
#endif
static const u16 first[]=L"Hello from RAM v1";
static const u16 second[]=L"Hello from RAM v2";
static const u16 ticked[]=L"RAM timer works";
/* Static pointer table intentionally exercises ABS32 relocation. */
static const u16 *const labels[]={first,second,ticked};
__attribute__((section(".text.module_entry")))
int module_entry(const RamApi *api,void *state,u32 event,void *data){
 u32 *ticks=state;(void)data;
 if(api->version<1)return -1;
 if(event==RAM_START){*ticks=0;api->title(api->context,labels[DEMO_VERSION-1]);api->timer(api->context,3000);}
 if(event==RAM_TICK){(*ticks)++;api->title(api->context,(*ticks&1)?labels[2]:labels[DEMO_VERSION-1]);api->timer(api->context,3000);}
 return 0;
}
