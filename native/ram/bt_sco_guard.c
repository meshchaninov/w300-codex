#include "bt_sco_guard.h"
#include "bt_hf_owner.h"
#define FN(a,t) ((t)(a))
#define ORIGINAL 0x444a87ecu
#define CALLBACK 0x45136191u
static int ram(u32 a){return a>=0x4c000000 && a<0x4dfff000 && !(a&3);}
static int pending_peer(const u8 peer[6]){
    u32 found=0;
    for(u32 n=0;n<7;n++){
        const volatile u8*p=(const volatile u8*)(0x4c04b408+n*52);u32 same=1;
        for(u32 i=0;i<6;i++)if(p[20+i]!=peer[i])same=0;
        if(!same)continue;
        if(p[38]!=1 || (p[28]|(u32)p[29]<<8)!=0xffff || (p[26]|(u32)p[27]<<8)>0x0eff)return 0;
        found++;
    }
    return found==1;
}
static u32 target(void){
    u32 context=*(const volatile u32*)0x4c05c278,object,common,root;
    if(!ram(context))return 0;
    object=((const volatile u32*)context)[3];if(!ram(object))return 0;
    common=((const volatile u32*)object)[1];if(!ram(common))return 0;
    root=*(const volatile u32*)common;if(!ram(root))return 0;
    if(((const volatile u32*)root)[7]!=common)return 0;
    return root+24;
}
static int admitted(BtHfOwner*o,BtScoGuard*g,u32 pending){
    const volatile u32*sub=*(const volatile u32*const volatile*)0x4c0ab360;
    u32 count=0,ours=0,stock=0,stock_tag=0;
    if(ram((u32)sub))for(;count<3 && sub[count*2];count++){
        if(sub[count*2]==65779 && sub[count*2+1]){stock++;stock_tag=sub[count*2+1];}
        if(sub[count*2]==o->pid && sub[count*2+1]==o->incoming.tag)ours++;
    }
    g->decision=4;
    if(count!=2 || stock!=1 || ours!=1 ||
       (g->stock_subscription_tag && g->stock_subscription_tag!=stock_tag))return 0;
    g->stock_subscription_tag=stock_tag;g->decision=5;
    if(!ram(pending) || pending!=*(const volatile u32*)0x4c04b580)return 0;
    for(u32 i=0;i<6;i++)if(((const volatile u8*)pending)[17-i]!=g->peer[i])return 0;
    if(target()!=g->target || *(const volatile u32*)g->target!=(u32)g->table)return 0;
    /* Native busy state may still describe the previous attempt. Recheck it
     * only in the owner after that attempt has reached its terminal event. */
    return 1;
}
void bt_sco_guard_accept_pending(BtScoGuard*g){
    BtHfOwner*o=(BtHfOwner*)((u8*)g-__builtin_offsetof(BtHfOwner,guard));
    if(FN(0x4418fdf0,u32(*)(void))()!=o->pid || !g->deferred_pending)return;
    if(o->cancel || !g->active || !g->accept_mode || o->hf.phase!=HF_READY ||
       !o->peer.connection || o->incoming.phase!=BTI_ON || o->incoming.stop){g->deferred_pending=0;return;}
    if(!bt_sco_releasable(&o->sco))return;
    u32 pending=g->deferred_pending;g->deferred_pending=0;
    if(!admitted(o,g,pending))return;
    if(!pending_peer(g->peer)){g->decision=9;return;}
    if(o->sco_generation>=0x0fffffffu){g->decision=12;return;}
    u32 tag=0x60000000u|++o->sco_generation;
    int r=bt_sco_accept_owned(&o->sco,tag,g->peer,o->pid);
    if(r==BT_PENDING){g->accepts++;g->last_pending=pending;g->decision=8;}
    else g->decision=7; /* Retain stock pending request; no retry loop. */
}
u32 bt_sco_guard_callback(void*self,void*device,BtScoGuard*g){
    u8 peer[8];u32 matched=0;
    BtHfOwner*o=(BtHfOwner*)((u8*)g-__builtin_offsetof(BtHfOwner,guard));
    g->calls++;g->caller=FN(0x4418fdf0,u32(*)(void))();
    /* This is precisely the getter called by the original callback. */
    if(device && *(const u32*)device==0x443d5e08u &&
       !FN(0x44967385,int(*)(void*,u8*))(device,peer)){
        matched=1;
        for(u32 i=0;i<6;i++)if(peer[i]!=g->peer[i])matched=0;
        if(matched)g->matches++;
    }
    g->decision=matched?2:1;
    if(matched && g->accept_mode && g->active && (u32)self==g->target && g->caller==65779){
        g->decision=3;
        if(!o->cancel && o->busy && o->hf.phase==HF_READY && o->peer.connection &&
           o->incoming.phase==BTI_ON && !o->incoming.stop){
            /* A second indication cannot re-enter the stock rejection path
             * while this gate already owns an outstanding request/link. */
            if(o->sco.phase==SCO_OPEN || o->sco.phase==SCO_CLOSING){
                g->decision=6;g->suppressed++;return 0;
            }
            u32 pending=*(const volatile u32*)0x4c04b580;
            if(admitted(o,g,pending)){
                void*signal=FN(0x4418fcdc,void*(*)(u32,u32))(4,BT_SCO_ADMIT);
                if(signal){
                    if(!bt_sco_releasable(&o->sco))g->suppressed++;
                    g->deferred_pending=pending;g->requests++;g->decision=10;
                    FN(0x4418fce8,void(*)(void**,u32))(&signal,o->pid);return 0;
                }
                g->decision=7;
            }
        }
    }
    /* Foreign peers and failed admission retain the original stock policy. */
    return FN(CALLBACK,u32(*)(void*,void*))(self,device);
}
void bt_sco_guard_prepare(BtScoGuard*g){
    for(u32 i=0;i<17;i++)g->table[i]=((const u32*)ORIGINAL)[i];
    /* Thumb: ldr r2,[pc,#4]; ldr r3,[pc,#8]; bx r3; nop; g; callback. */
    g->trampoline[0]=0x4b024a01;g->trampoline[1]=0x46c04718;
    g->trampoline[2]=(u32)g;g->trampoline[3]=(u32)bt_sco_guard_callback;
    g->table[4]=(u32)g->trampoline|1;
    FN(0x441419ec,void(*)(u32,u32))((u32)g->trampoline,(u32)g->trampoline+15);
    FN(0x441419e0,void(*)(void))();
    FN(0x44141a1c,void(*)(u32,u32))((u32)g->trampoline,(u32)g->trampoline+15);
    FN(0x441419e0,void(*)(void))();g->prepared=1;
}
int bt_sco_guard_install(BtScoGuard*g,const u8 peer[6]){
    if(g->active)return 0;
    u32 p=target();
    if(!g->prepared || !p || *(const volatile u32*)p!=ORIGINAL){g->error=1;return -1;}
    for(u32 i=0;i<6;i++)g->peer[i]=peer[i];
    g->target=p;g->calls=0;g->matches=0;g->caller=0;g->error=0;
    g->accepts=0;g->suppressed=0;g->last_pending=0;g->decision=0;
    g->stock_subscription_tag=0;
    g->deferred_pending=0;g->requests=0;
    __asm__ volatile("" ::: "memory");
    *(volatile u32*)p=(u32)g->table;g->active=1;return 0;
}
int bt_sco_guard_restore(BtScoGuard*g){
    g->deferred_pending=0;
    if(!g->active)return 0;
    if(target()!=g->target || *(const volatile u32*)g->target!=(u32)g->table){g->error=2;return -1;}
    *(volatile u32*)g->target=ORIGINAL;
    __asm__ volatile("" ::: "memory");g->active=0;return 0;
}
