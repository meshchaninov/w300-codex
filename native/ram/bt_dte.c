#include "bt_dte.h"
#define F(a,t) ((t)(a))
#define INIT F(0x449a1d1d,void(*)(void*,u32))
#define FEED F(0x449a2745,int(*)(void*,void**))
#define READ F(0x449a21fd,int(*)(void*,u32,u8*,u32))
#define WRITE F(0x449a2131,void(*)(void*,u32,const u8*,u32))
#define FLUSH F(0x449a21c1,void(*)(void*,u32))
#define REGISTER F(0x449a294d,int(*)(u32,u32))
#define PRIMARY ((volatile u32*)0x4c023078)
#define DYNAMIC ((volatile u32*)0x4c04e47c)
#define EMPTY 0x443d9ce0u
static u16 half(const void *p,u32 n){const u8 *s=p;return s[n]|(u16)s[n+1]<<8;}
static int opened(u32 index,u16 *mtu,void *slot){
    BtDte *d=slot;
    if(index || !d->accepting || !d->claimed)return 0;
    *mtu=256;d->slot[0]=(u32)d;d->opens++;return 1;
}
static void closed(u32 index,BtDte *d){if(!index && d)d->closes++;}
static void flow(u32 index,BtDte *d,u32 state){
    if(!index && d){d->flow_events++;d->last_flow=state;}
}
static void modem(u32 index,BtDte *d,u32 state){(void)index;(void)d;(void)state;}
static int reopen(u32 index,BtDte *d){(void)index;(void)d;return 0;}
static void received(u32 index,BtDte *d,u32 size){
    int n;
    if(index || !d)return;
    n=READ(d->context,0,d->last,sizeof(d->last));
    if(n<0 || (u32)n!=size){d->errors++;return;}
    d->last_size=(u32)n;d->rx_bytes+=(u32)n;
    if(d->echo && n>0 && bt_dte_write(d,d->last,(u32)n))d->errors++;
}
void bt_dte_init(BtDte *d){
    static const char name[]="Codex DTE";u32 i;
    if(d->initialized)return;
    for(i=0;i<sizeof(name);i++)((u8*)d->config)[i]=name[i];
    ((u8*)d->config)[20]=19;
    d->config[6]=(u32)opened;d->config[7]=(u32)closed;
    d->config[8]=(u32)received;d->config[9]=(u32)flow;
    d->config[10]=(u32)modem;d->config[11]=(u32)reopen;
    d->context[0]=255;d->context[1]=(u32)d->config;d->context[2]=(u32)d->slot;
    INIT(d->context,512);d->initialized=1;
}
int bt_dte_claim(BtDte *d,u32 pid){
    if(!d->initialized || d->claimed || !pid || pid==~0u ||
       *PRIMARY!=EMPTY || *(const u32*)EMPTY || *DYNAMIC)return -1;
    if(!REGISTER(19,pid))return -1;
    if(*PRIMARY!=(u32)DYNAMIC || *DYNAMIC!=pid)return -2;
    d->pid=pid;d->claimed=1;return 0;
}
/* Caller must first remove its service and drain all native events. */
int bt_dte_release(BtDte *d){
    if(!d->claimed || d->accepting || d->slot[6] || d->slot[1] || d->slot[2] ||
       *PRIMARY!=(u32)DYNAMIC || *DYNAMIC!=d->pid)return -1;
    *PRIMARY=EMPTY;__asm__ volatile("" ::: "memory");*DYNAMIC=0;
    d->claimed=0;return 0;
}
int bt_dte_write(BtDte *d,const u8 *data,u32 size){
    int credits=(short)half(d->slot,22);
    if(!d->slot[6] || !data || !size || size>256 || credits<(int)size)return -1;
    WRITE(d->context,0,data,size);FLUSH(d->context,0);d->tx_bytes+=size;return 0;
}
int bt_dte_feed(BtDte *d,void **signal,u32 size,u32 sender,u32 bt_pid,u32 manager_pid){
    u32 id;u8 *p;
    if(!d->initialized || !signal || !*signal || size<4)return -1;
    p=*signal;id=*(u32*)p;
    if(id==0x41b){
        if(sender!=bt_pid || size<32 || p[4]>12)return -1;
        if(p[4]==0){
            if(!*(u32*)(p+8) || half(p,16)==0)return -1;
        }else if(!d->slot[6] || *(u32*)(p+8)!=d->slot[6])return -1;
    }else if(id==0x41c){
        if(sender!=manager_pid || size<8 || p[4]!=7)return -1;
    }else if(id==0x420){
        /* Only introspection; no manager debug mutations. */
        if(sender!=manager_pid || size<8 || (p[4]!=1 && p[4]!=2))return -1;
    }else if(d->slot[6] && id==d->slot[6]){
        if(sender!=bt_pid || size<6 || half(p,4)>512 ||
           half(p,4)>size-6 || d->slot[1])return -1;
    }else return 0;
    return FEED(d->context,signal);
}
