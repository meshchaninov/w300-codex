/* A boot-lifetime RAM resident, separate from replaceable module banks.
 * Inner worker code, literals and owner data are copied and relocated before
 * OSE sees an entry point. Neither worker nor queue refers to this module,
 * its state, GUI or timer. Published allocation lives until phone reboot.
 * Read-only FD10 bounded ROM/fixed SRAM reads. No PCM changes or audio. */
#include "api.h"
#include "bt_rom_owner.h"
#include "firmware.h"
#include "capsule_payload.h"
#define GET_ENV FN(0x44149d27,u32(*)(u32,const char*))
#define SET_ENV FN(0x44149d3b,u32(*)(u32,const char*,u32))
#define CURRENT FN(0x4418fdf0,u32(*)(void))
#define BID FN(0x4418fe28,u32(*)(u32))
#define CLEAN FN(0x441419ec,void(*)(u32,u32))
#define DRAIN FN(0x441419e0,void(*)(void))
#define INVALIDATE FN(0x44141a1c,void(*)(u32,u32))
#ifdef CODEX_BT_ROM_BOARD_DIAGNOSTICS
#define MAGIC 0x43505238u
#elif defined(CODEX_BT_ROM_CLOCK_DIAGNOSTICS)
#define MAGIC 0x43505237u
#else
#define MAGIC 0x43505236u
#endif
typedef struct {u32 magic,crc,size,code;BtRadioOwner owner;} Capsule;
typedef struct {Capsule *capsule;u32 snapshot[26];} Module;
extern u32 ram_cpu_mode(void);
#ifdef CODEX_BT_ROM_BOARD_DIAGNOSTICS
static const char key[]="codex_bt_rom_8";
#elif defined(CODEX_BT_ROM_CLOCK_DIAGNOSTICS)
static const char key[]="codex_bt_rom_7";
#else
static const char key[]="codex_bt_rom_6";
#endif
static u32 word(const u8 *p){return p[0]|(u32)p[1]<<8|(u32)p[2]<<16|(u32)p[3]<<24;}
static Capsule *attach(void){
    u32 bid=BID(CURRENT()),address,size,i,mode;Capsule *c;u8 *code;
    if(!bid || bid==~0u)return 0;
    address=GET_ENV(bid,key);
    if(address && address!=~0u){
        if(address&3)return 0;
        c=(Capsule*)address;
        return c->magic==MAGIC && c->crc==CAPSULE_CRC && c->size==CAPSULE_IMAGE_SIZE &&
          c->code==(((u32)(c+1)+31)&~31u)?c:0;
    }
    mode=ram_cpu_mode();if(mode!=0x13 && mode!=0x1f)return 0;
    size=sizeof(Capsule)+31+CAPSULE_IMAGE_SIZE;
    c=ALLOC(size,1,5);if(!c)return 0;
    for(i=0;i<size;i++)((u8*)c)[i]=0;
    code=(u8*)(((u32)(c+1)+31)&~31u);
    for(i=0;i<CAPSULE_IMAGE_SIZE;i++)code[i]=capsule_payload[32+i];
    for(i=0;i<CAPSULE_RELOCS;i++){
        u32 off=word(capsule_payload+32+CAPSULE_IMAGE_SIZE+i*4);
        if((off&3) || off>CAPSULE_IMAGE_SIZE-4 || word(code+off)>=CAPSULE_IMAGE_SIZE){FREE(c);return 0;}
        *(u32*)(code+off)+=(u32)code;
    }
    CLEAN((u32)code,(u32)code+CAPSULE_IMAGE_SIZE-1);DRAIN();
    INVALIDATE((u32)code,(u32)code+CAPSULE_IMAGE_SIZE-1);DRAIN();
    c->crc=CAPSULE_CRC;c->size=CAPSULE_IMAGE_SIZE;c->code=(u32)code;c->magic=MAGIC;
    if(!SET_ENV(bid,key,(u32)c)){FREE(c);return 0;}
    /* On ambiguous publication, retain memory; never free a published object. */
    return GET_ENV(bid,key)==(u32)c?c:0;
}
static int probe(Capsule *c,u32 native){return FN(c->code+CAPSULE_PROBE,int(*)(BtRadioOwner*,u32))(&c->owner,native);}
static int snapshot(Capsule *c,u32 *out){return FN(c->code+CAPSULE_SNAPSHOT,int(*)(BtRadioOwner*,u32*))(&c->owner,out);}
static void cancel(Capsule *c){FN(c->code+CAPSULE_CANCEL,void(*)(BtRadioOwner*))(&c->owner);}
int module_entry(const RamApi *a,void *state,u32 event,void *data){
    Module *m=state;u32 i;
    if(!a || a->version<3)return -1;
    if(event==RAM_START){
        m->capsule=attach();
        if(!m->capsule || probe(m->capsule,0)){a->title(a->context,L"RAM worker unavailable");return -1;}
        a->title(a->context,L"Starting RAM worker");a->timer(a->context,200);
    }else if(event==RAM_STOP){
        if(m->capsule)cancel(m->capsule);
        /* Copied persistent worker drains responses even after forced close. */
        return 0;
    }else if(event==RAM_TICK){
        if(m->capsule && !snapshot(m->capsule,m->snapshot)){
            const u16 *s=L"RAM worker busy";
            if(m->snapshot[2])s=L"RAM worker error";
            else if(!m->snapshot[6])s=m->snapshot[4]==1?L"Radio ROM ready":L"RAM worker ready";
            a->title(a->context,s);
        }
        a->timer(a->context,200);
    }else if(event==RAM_MESSAGE){
        RamMessage *msg=data;
        if(!m->capsule || !msg || !msg->request_size || msg->request[0]>1)return -1;
        if(msg->request[0]){
            u32 address;
            if(msg->request_size!=5 || m->capsule->owner.busy)return -1;
            address=word(msg->request+1);
            if((address&3) || !(address<=0x47fbc || (address>=0x010004d8 && address<=0x010005f0) || address==0x01001040 || address==0x01001080 || address==0x0100516c
#ifdef CODEX_BT_ROM_CLOCK_DIAGNOSTICS
             || address==0x01000a20 || address==0x01000f40 || address==0x0100549c
#endif
#ifdef CODEX_BT_ROM_BOARD_DIAGNOSTICS
             || address==0x01009284
#endif
             ))return -1;
            m->capsule->owner.address=address;
            if(probe(m->capsule,1))return -1;
        }else if(msg->request_size!=1)return -1;
        if(snapshot(m->capsule,m->snapshot))return -1;
        for(i=0;i<104;i++)msg->response[i]=((u8*)m->snapshot)[i];
        /* These extra fields allow a host to verify reuse, not just labels. */
        ((u32*)msg->response)[26]=m->capsule->owner.pid;
        ((u32*)msg->response)[27]=m->capsule->code;
        ((u32*)msg->response)[28]=CAPSULE_CRC;
        msg->response_size=116;
    }
    return 0;
}
