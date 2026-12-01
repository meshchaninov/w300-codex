/* A boot-lifetime RAM resident, separate from replaceable module banks.
 * Inner worker code, literals and owner data are copied and relocated before
 * OSE sees an entry point. Neither worker nor queue refers to this module,
 * its state, GUI or timer. Published allocation lives until phone reboot.
 * One unchanged AUC accessory request and callback observation. */
#include "api.h"
#include "auc_dispatch_owner.h"
#include "firmware.h"
#include "capsule_payload.h"
#define GET_ENV FN(0x44149d27,u32(*)(u32,const char*))
#define SET_ENV FN(0x44149d3b,u32(*)(u32,const char*,u32))
#define CURRENT FN(0x4418fdf0,u32(*)(void))
#define BID FN(0x4418fe28,u32(*)(u32))
#define CLEAN FN(0x441419ec,void(*)(u32,u32))
#define DRAIN FN(0x441419e0,void(*)(void))
#define INVALIDATE FN(0x44141a1c,void(*)(u32,u32))
#ifdef CODEX_DSP_PAUSE
#define MAGIC (0x43505030u+CODEX_DSP_PAUSE)
#elif defined(CODEX_DSP_SAME_VALUE)
#define MAGIC 0x43505731u
#elif defined(CODEX_DSP_BLOCK)
#define MAGIC 0x43504231u
#elif defined(CODEX_DSP_READ)
#define MAGIC (0x43504430u+CODEX_DSP_READ)
#else
#define MAGIC 0x43504131u
#endif
typedef struct {u32 magic,crc,size,code;AucDispatchOwner owner;} Capsule;
typedef struct {Capsule *capsule;u32 snapshot[26];} Module;
extern u32 ram_cpu_mode(void);
#ifdef CODEX_DSP_PAUSE
#if CODEX_DSP_PAUSE == 10
#ifdef CODEX_CALL_REPEAT
static const char key[]="codex_dsp_p20";
#elif defined(CODEX_MIC_CALL_PROBE)
static const char key[]="codex_dsp_p19";
#elif defined(CODEX_MIC_CANCEL)
static const char key[]="codex_dsp_p18";
#elif defined(CODEX_MIC_SPEAKING)
static const char key[]="codex_dsp_p17";
#elif defined(CODEX_MIC_INPUT)
static const char key[]="codex_dsp_p16";
#elif defined(CODEX_MIC_AUDIBLE)
static const char key[]="codex_dsp_p15";
#elif defined(CODEX_MIC_LONG)
static const char key[]="codex_dsp_p14";
#elif defined(CODEX_MIC_TAIL)
static const char key[]="codex_dsp_p13";
#elif defined(CODEX_SAMPLE_TRACE)
static const char key[]="codex_dsp_p12";
#elif defined(CODEX_CODEC_WINDOW)
static const char key[]="codex_dsp_p11";
#else
static const char key[]="codex_dsp_p10";
#endif
#elif CODEX_DSP_PAUSE == 9
static const char key[]="codex_dsp_p9";
#elif CODEX_DSP_PAUSE == 8
static const char key[]="codex_dsp_p8";
#elif CODEX_DSP_PAUSE == 7
static const char key[]="codex_dsp_p7";
#elif CODEX_DSP_PAUSE == 6
static const char key[]="codex_dsp_p6";
#elif CODEX_DSP_PAUSE == 5
static const char key[]="codex_dsp_p5";
#elif CODEX_DSP_PAUSE == 4
static const char key[]="codex_dsp_p4";
#elif CODEX_DSP_PAUSE == 3
static const char key[]="codex_dsp_p3";
#elif CODEX_DSP_PAUSE == 2
static const char key[]="codex_dsp_p2";
#else
static const char key[]="codex_dsp_p1";
#endif
#define MAX_READ 1u
#elif defined(CODEX_DSP_SAME_VALUE)
static const char key[]="codex_dsp_w1";
#define MAX_READ 1u
#elif defined(CODEX_DSP_BLOCK)
#include "dsp_block_regions.h"
static const char key[]="codex_dsp_b1";
#define MAX_READ DSP_READ_TARGET_COUNT
#elif defined(CODEX_DSP_READ)
#include "dsp_read_targets.h"
static const char key[]="codex_dsp_6";
#define MAX_READ DSP_READ_TARGET_COUNT
#else
static const char key[]="codex_auc_1";
#define MAX_READ 1u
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
static int probe(Capsule *c,u32 native){return FN(c->code+CAPSULE_PROBE,int(*)(AucDispatchOwner*,u32))(&c->owner,native);}
static int snapshot(Capsule *c,u32 *out){return FN(c->code+CAPSULE_SNAPSHOT,int(*)(AucDispatchOwner*,u32*))(&c->owner,out);}
static void cancel(Capsule *c){FN(c->code+CAPSULE_CANCEL,void(*)(AucDispatchOwner*))(&c->owner);}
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
            else if(!m->snapshot[6])s=m->snapshot[4]==1?L"AUC callback observed":L"RAM worker ready";
            a->title(a->context,s);
        }
        a->timer(a->context,200);
    }else if(event==RAM_MESSAGE){
        RamMessage *msg=data;
#ifdef CODEX_DSP_BLOCK
        if(m->capsule && msg && msg->request_size==1 && msg->request[0]>=32 && msg->request[0]<40){
            int n=FN(m->capsule->code+CAPSULE_COPY,int(*)(AucDispatchOwner*,u32,u32*))
              (&m->capsule->owner,msg->request[0]-32,(u32*)msg->response);
            if(n<32 || n>128 || (n&3))return -1;
            msg->response_size=(u32)n;return 0;
        }
#endif
        if(!m->capsule || !msg || msg->request_size!=1 || msg->request[0]>MAX_READ)return -1;
        if(msg->request[0] && probe(m->capsule,msg->request[0]))return -1;
        if(snapshot(m->capsule,m->snapshot))return -1;
        for(i=0;i<104;i++)msg->response[i]=((u8*)m->snapshot)[i];
        /* These extra fields allow a host to verify reuse, not just labels. */
        ((u32*)msg->response)[26]=m->capsule->owner.pid;
        ((u32*)msg->response)[27]=m->capsule->code;
        ((u32*)msg->response)[28]=CAPSULE_CRC;
        msg->response_size=116;
#if defined(CODEX_DSP_PAUSE) && CODEX_DSP_PAUSE == 3
        ((u32*)msg->response)[29]=m->capsule->owner.marker_writes;
        ((u32*)msg->response)[30]=m->capsule->owner.marker_state;
        ((u32*)msg->response)[31]=m->capsule->owner.marker_offset;
        msg->response_size=128;
#elif defined(CODEX_DSP_PAUSE) && CODEX_DSP_PAUSE >= 4
        for(i=0;i<3;i++)((u32*)msg->response)[29+i]=m->capsule->owner.monitor_io[i];
        msg->response_size=128;
#endif
    }
    return 0;
}
