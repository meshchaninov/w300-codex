/* A boot-lifetime RAM resident, separate from replaceable module banks.
 * Inner worker code, literals and owner data are copied and relocated before
 * OSE sees an entry point. Neither worker nor queue refers to this module,
 * its state, GUI or timer. Published allocation lives until phone reboot.
 * Initial payload is the already-tested register/remove worker, no audio. */
#include "api.h"
#include "bt_hf_owner.h"
#include "firmware.h"
#include "capsule_payload.h"
#ifdef CODEX_CALL_REPEAT
#define STATUS_TEXT(full,compact) compact
#else
#define STATUS_TEXT(full,compact) full
#endif
#ifdef CODEX_DSP_BRIDGE
#define CODEX_PCM_BRIDGE
#include "auc_dispatch_owner.h"
typedef AucDispatchOwner ReaderOwner;
#ifdef CODEX_DSP_PAUSE
#define DSP_READ_TARGET_COUNT 1u
#if CODEX_DSP_PAUSE == 10
#ifdef CODEX_CALL_REPEAT
#define READER_KEY "codex_dsp_p20"
#elif defined(CODEX_MIC_CALL_PROBE)
#define READER_KEY "codex_dsp_p19"
#elif defined(CODEX_MIC_CANCEL)
#define READER_KEY "codex_dsp_p18"
#elif defined(CODEX_MIC_SPEAKING)
#define READER_KEY "codex_dsp_p17"
#elif defined(CODEX_MIC_INPUT)
#define READER_KEY "codex_dsp_p16"
#elif defined(CODEX_MIC_AUDIBLE)
#define READER_KEY "codex_dsp_p15"
#elif defined(CODEX_MIC_LONG)
#define READER_KEY "codex_dsp_p14"
#elif defined(CODEX_MIC_TAIL)
#define READER_KEY "codex_dsp_p13"
#elif defined(CODEX_SAMPLE_TRACE)
#define READER_KEY "codex_dsp_p12"
#elif defined(CODEX_CODEC_WINDOW)
#define READER_KEY "codex_dsp_p11"
#else
#define READER_KEY "codex_dsp_p10"
#endif
#elif CODEX_DSP_PAUSE == 9
#define READER_KEY "codex_dsp_p9"
#elif CODEX_DSP_PAUSE == 8
#define READER_KEY "codex_dsp_p8"
#elif CODEX_DSP_PAUSE == 7
#define READER_KEY "codex_dsp_p7"
#elif CODEX_DSP_PAUSE == 6
#define READER_KEY "codex_dsp_p6"
#elif CODEX_DSP_PAUSE == 5
#define READER_KEY "codex_dsp_p5"
#elif CODEX_DSP_PAUSE == 4
#define READER_KEY "codex_dsp_p4"
#elif CODEX_DSP_PAUSE == 3
#define READER_KEY "codex_dsp_p3"
#elif CODEX_DSP_PAUSE == 2
#define READER_KEY "codex_dsp_p2"
#else
#define READER_KEY "codex_dsp_p1"
#endif
#define READER_MAGIC (0x43505030u+CODEX_DSP_PAUSE)
#elif defined(CODEX_DSP_SAME_VALUE)
#define DSP_READ_TARGET_COUNT 1u
#define READER_KEY "codex_dsp_w1"
#define READER_MAGIC 0x43505731u
#elif defined(CODEX_DSP_BLOCK)
#include "dsp_block_regions.h"
#define READER_KEY "codex_dsp_b1"
#define READER_MAGIC 0x43504231u
#else
#include "dsp_read_targets.h"
#define READER_KEY "codex_dsp_6"
#define READER_MAGIC 0x43504436u
#endif
#else
#ifdef CODEX_PCM_BRIDGE
#include "bt_radio_owner.h"
typedef BtRadioOwner ReaderOwner;
#define READER_KEY "codex_bt_pcm_1"
#define READER_MAGIC 0x43504d31u
#endif
#endif
#ifdef CODEX_PCM_BRIDGE
#include "pcm_descriptor.h"
#endif
#define GET_ENV FN(0x44149d27,u32(*)(u32,const char*))
#define SET_ENV FN(0x44149d3b,u32(*)(u32,const char*,u32))
#define CURRENT FN(0x4418fdf0,u32(*)(void))
#define BID FN(0x4418fe28,u32(*)(u32))
#define CLEAN FN(0x441419ec,void(*)(u32,u32))
#define DRAIN FN(0x441419e0,void(*)(void))
#define INVALIDATE FN(0x44141a1c,void(*)(u32,u32))
#define MAGIC 0x4350483fu
typedef struct {u32 magic,crc,size,code;BtHfOwner owner;} Capsule;
typedef struct {Capsule *capsule;u32 snapshot[29],recovery_used;
#ifdef CODEX_MIC_SPEAKING
u32 speech_cue;
#endif
#ifdef CODEX_ORDERED_STOP
u32 stop_phase,stop_error,stop_ticks;
#endif
} Module;
extern u32 ram_cpu_mode(void);
static const char key[]="codex_bt_hf_15";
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
    FN((u32)code+CAPSULE_GUARD_PREPARE,void(*)(BtScoGuard*))(&c->owner.guard);
    c->crc=CAPSULE_CRC;c->size=CAPSULE_IMAGE_SIZE;c->code=(u32)code;c->magic=MAGIC;
    if(!SET_ENV(bid,key,(u32)c)){FREE(c);return 0;}
    /* On ambiguous publication, retain memory; never free a published object. */
    return GET_ENV(bid,key)==(u32)c?c:0;
}
static int probe(Capsule *c,u32 native){return FN(c->code+CAPSULE_PROBE,int(*)(BtHfOwner*,u32))(&c->owner,native);}
static int snapshot(Capsule *c,u32 *out){return FN(c->code+CAPSULE_SNAPSHOT,int(*)(BtHfOwner*,u32*))(&c->owner,out);}
static void cancel(Capsule *c){FN(c->code+CAPSULE_CANCEL,void(*)(BtHfOwner*))(&c->owner);}
#if defined(CODEX_PCM_BRIDGE) && defined(CODEX_ROUTE_BRIDGE)
static int route_ready(void);
#endif
#ifdef CODEX_PCM_BRIDGE
/* Reuse the verified, boot-lifetime read worker. Never allocate a second
 * worker here and never accept addresses or HCI bytes from the USB host. */
typedef struct {u32 magic,crc,size,code;ReaderOwner owner;} PcmCapsule;
static PcmCapsule *pcm_attach(void){
    u32 bid=BID(CURRENT()),p;PcmCapsule*c;
    if(!bid || bid==~0u)return 0;
    p=GET_ENV(bid,READER_KEY);
    if(!p || p==~0u || (p&3))return 0;
    c=(PcmCapsule*)p;
    if(c->magic!=READER_MAGIC || c->crc!=PCM_CRC || c->size!=PCM_IMAGE_SIZE ||
       c->code!=(((u32)(c+1)+31)&~31u) || !c->owner.pid)return 0;
    return c;
}
static void pcm_cancel(void){
    PcmCapsule*c=pcm_attach();
    if(c)FN(c->code+PCM_CANCEL,void(*)(ReaderOwner*))(&c->owner);
}
static int pcm_message(Module*m,RamMessage*msg){
    PcmCapsule*c=pcm_attach();u32 i;
    if(!c)return -1;
#ifdef CODEX_DSP_BLOCK
    if(msg->request[0]>=32 && msg->request[0]<40){
        int n=FN(c->code+PCM_COPY,int(*)(ReaderOwner*,u32,u32*))(&c->owner,msg->request[0]-32,(u32*)msg->response);
        if(n<32 || n>128 || (n&3))return -1;
        msg->response_size=(u32)n;return 0;
    }
#endif
    u32 index=msg->request[0]==18?1:0;
#ifdef CODEX_DSP_BRIDGE
    if(msg->request[0]>=20)index=msg->request[0]-18;
#endif
    #ifdef CODEX_ROUTE_BRIDGE
    if(index && !route_ready())return -1;
    #endif
    if(index && FN(c->code+PCM_PROBE,int(*)(ReaderOwner*,u32))(&c->owner,index))return -1;
    if(FN(c->code+PCM_SNAPSHOT,int(*)(ReaderOwner*,u32*))(&c->owner,m->snapshot))return -1;
    for(i=0;i<104;i++)msg->response[i]=((u8*)m->snapshot)[i];
    ((u32*)msg->response)[26]=c->owner.pid;
    ((u32*)msg->response)[27]=c->code;
    ((u32*)msg->response)[28]=PCM_CRC;
    msg->response_size=116;
#if defined(CODEX_DSP_PAUSE) && CODEX_DSP_PAUSE == 3
    ((u32*)msg->response)[29]=c->owner.marker_writes;
    ((u32*)msg->response)[30]=c->owner.marker_state;
    ((u32*)msg->response)[31]=c->owner.marker_offset;
    msg->response_size=128;
#elif defined(CODEX_DSP_PAUSE) && CODEX_DSP_PAUSE >= 4
    for(i=0;i<3;i++)((u32*)msg->response)[29+i]=c->owner.monitor_io[i];
    msg->response_size=128;
#endif
    return 0;
}
#endif
#ifdef CODEX_ROUTE_BRIDGE
#include "route_bridge.h"
#endif
static int recoverable(Capsule*c){
    BtHfOwner*o=&c->owner;
    return o->busy && o->cancel && o->record.phase==HFR_HELD &&
      o->record.service.phase==BTS_ERROR_HELD && o->record.service.error==3 &&
      o->record.service.handle && o->record.service.handle!=~0u &&
      !o->dte.slot[6] && !o->peer.connection && o->hf.phase==HF_OFF &&
      !o->guard.active && o->incoming.phase==BTI_OFF &&
      (o->sco.phase==SCO_IDLE || o->sco.phase==SCO_FAILED) &&
      o->audio.phase==AP_IDLE && !o->audio.handle.bytes[0];
}
#ifdef CODEX_ORDERED_STOP
#include "ordered_audio_stop.h"
#endif
int module_entry(const RamApi *a,void *state,u32 event,void *data){
    Module *m=state;u32 i;
    if(!a || a->version<3)return -1;
#ifdef CODEX_ORDERED_STOP
    /* An unrelated audio event must not return zero to a STOPPING loader. */
    if(event!=RAM_START && event!=RAM_MESSAGE && m->stop_phase){
        if(event==RAM_TICK)return clean_step(a,m);
        return m->stop_phase==CLEAN_DONE?0:1;
    }
#endif
    if(event==RAM_START){
        m->recovery_used=0;
#ifdef CODEX_ORDERED_STOP
        m->stop_phase=0;m->stop_error=0;m->stop_ticks=0;
#endif
#ifdef CODEX_MIC_SPEAKING
        m->speech_cue=0;
#endif
        m->capsule=attach();
        if(m->capsule && recoverable(m->capsule)){
            a->title(a->context,STATUS_TEXT(L"Bluetooth cleanup pending",L"Cleanup pending"));a->timer(a->context,200);return 0;
        }
        if(!m->capsule){a->title(a->context,STATUS_TEXT(L"RAM allocation unavailable",L"No RAM"));return -1;}
        /* Do not combine allocation/relocation/cache work with OSE creation.
         * Host can read the published allocation before explicitly starting
         * a worker, isolating startup faults without repeated automatic runs. */
        a->title(a->context,STATUS_TEXT(L"RAM worker staged",L"Staged"));a->timer(a->context,200);
    }else if(event==RAM_STOP){
#ifdef CODEX_ORDERED_STOP
        clean_begin(m);return clean_step(a,m);
#else
#ifdef CODEX_ROUTE_BRIDGE
        route_cancel();
#endif
#ifdef CODEX_PCM_BRIDGE
        pcm_cancel();
#endif
        if(m->capsule)cancel(m->capsule);
        /* Copied persistent worker drains responses even after forced close. */
        return 0;
#endif
    }else if(event==RAM_TICK){
#ifdef CODEX_CALL_REPEAT
        if(m->speech_cue>=3 && m->speech_cue<=5){
            a->title(a->context,m->speech_cue==3?L"Get ready: 3":m->speech_cue==4?L"Get ready: 2":L"Get ready: 1");
            a->timer(a->context,200);return 0;
        }
#endif
#ifdef CODEX_MIC_SPEAKING
        if(m->speech_cue){
            PcmCapsule *c=pcm_attach();
            if(!c || !c->owner.busy)m->speech_cue=2;
#ifdef CODEX_MIC_CALL_PROBE
            a->title(a->context,m->speech_cue==1?L"Voice call (15 sec)":STATUS_TEXT(L"Audio probe finished",L"Finished"));
#else
            a->title(a->context,m->speech_cue==1?L"Speak now (5 sec)":L"Audio probe finished");
#endif
            a->timer(a->context,200);return 0;
        }
#endif
        if(m->capsule && !snapshot(m->capsule,m->snapshot)){
            const u16 *s=STATUS_TEXT(L"Bluetooth worker busy",L"Busy");
            if(m->snapshot[2])s=STATUS_TEXT(L"RAM worker error",L"Error");
            else if(!m->snapshot[6])s=STATUS_TEXT(L"RAM worker ready",L"Ready");
            else if(m->snapshot[16]==HF_READY)s=STATUS_TEXT(L"Bluetooth control ready",L"BT ready");
            else if(m->snapshot[0]==HFR_PUBLISHED)s=STATUS_TEXT(L"Waiting for Bluetooth",L"Waiting for BT");
            a->title(a->context,s);
        }
        a->timer(a->context,200);
    }else if(event==RAM_MESSAGE){
        RamMessage *msg=data;
        if(!m->capsule || !msg || msg->request_size!=1)return -1;
#ifdef CODEX_CALL_REPEAT
        if(msg->request[0]>=67 && msg->request[0]<=69){
            PcmCapsule *c=pcm_attach();
            if(!c || c->owner.busy || c->owner.active || c->owner.calls || m->stop_phase || m->speech_cue==1 || m->speech_cue==2)return -1;
            m->speech_cue=msg->request[0]-64;
            a->title(a->context,m->speech_cue==3?L"Get ready: 3":m->speech_cue==4?L"Get ready: 2":L"Get ready: 1");
            msg->response_size=0;return 0;
        }
#endif
#ifdef CODEX_ORDERED_STOP
#ifdef CODEX_CALL_GUARD_DIAG
        if(msg->request[0]==66){
            PcmCapsule*c=pcm_attach();RouteCapsule*r=route_attach();if(!c || !r)return -1;
            volatile ReaderOwner*d=&c->owner;u32*out=(u32*)msg->response;
            out[0]=route_ready();
            out[1]=r->owner.phase | r->owner.cancel<<8 | r->owner.busy<<16 | r->owner.held<<24;
            out[2]=*(volatile u8*)0x4c0495c2 |
                (u32)*(volatile u8*)(0x4c0489e9+184)<<8 |
                (u32)*(volatile u8*)(0x4c0489e9+196)<<16 |
                (u32)*(volatile u8*)(0x4c0489e9+205)<<24;
            out[3]=CURRENT();out[4]=d->controller_pid;
            out[5]=d->generation;out[6]=d->busy | d->active<<16;
            out[7]=(*(volatile u32*)0x448fc948==0xb081b5f0) |
                (u32)(*(volatile u32*)0x44c03edc==0x3c76)<<1 |
                (u32)(*(volatile u32*)0x448ff53c==0x3cae)<<2;
            msg->response_size=32;return 0;
        }
#endif
        if(msg->request[0]==65){
            PcmCapsule*c=pcm_attach();if(!c)return -1;
            volatile ReaderOwner*d=&c->owner;u32*out=(u32*)msg->response;
            out[0]=d->busy;out[1]=d->active;out[2]=d->sample[1];
            out[3]=d->monitor_dirty;out[4]=d->monitor_writes;
            out[5]=d->port.sends;out[6]=d->cancel;out[7]=d->pause_used;
            /* Fixed software progress only. No DSP/codec transactions. */
            msg->response_size=32;return 0;
        }
        if(msg->request[0]==64){
            ((u32*)msg->response)[0]=m->stop_phase;
            ((u32*)msg->response)[1]=m->stop_error;
            ((u32*)msg->response)[2]=m->stop_ticks;
            msg->response_size=12;return 0;
        }
        if(msg->request[0]==2)clean_begin(m);
        if(m->stop_phase && msg->request[0]!=19 && msg->request[0]!=60 &&
           msg->request[0]!=16 && msg->request[0]!=17){
            if(msg->request[0]!=0 && msg->request[0]!=2)return -1;
            if(snapshot(m->capsule,m->snapshot))return -1;
            for(i=0;i<116;i++)msg->response[i]=((u8*)m->snapshot)[i];
            ((u32*)msg->response)[29]=m->capsule->owner.pid;
            ((u32*)msg->response)[30]=m->capsule->code;
            ((u32*)msg->response)[31]=CAPSULE_CRC;
            msg->response_size=128;return 0;
        }
#endif
#ifdef CODEX_ROUTE_BRIDGE
        if(msg->request[0]>=60 && msg->request[0]<=63)return route_message(m,msg);
        if(msg->request[0]==2)route_cancel();
#endif
#ifdef CODEX_CODEC_CACHE
        /* Fixed RAM cache pages only; no codec bus calls or register writes.
         * Cached values are evidence of software configuration, not physical
         * register readback. Do not combine this variant with DSP probes. */
        if(msg->request[0]>=50 && msg->request[0]<56){
            u32 offset=(msg->request[0]-50)*128;
            for(i=0;i<128;i++)msg->response[i]=((const volatile u8*)0x4c0489e9)[offset+i];
            msg->response_size=128;return 0;
        }
#ifdef CODEX_CODEC_STATE
        if(msg->request[0]==56){
            for(i=0;i<64;i++)msg->response[i]=((const volatile u8*)0x4c048797)[i];
            for(i=0;i<32;i++)msg->response[64+i]=((const volatile u8*)0x4c04a738)[i];
            msg->response_size=96;return 0;
        }
#endif
#endif
#ifdef CODEX_PCM_BRIDGE
#ifdef CODEX_DSP_BRIDGE
#ifdef CODEX_DSP_BLOCK
        if(msg->request[0]>=32 && msg->request[0]<40)return pcm_message(m,msg);
#endif
        if(msg->request[0]>=20 && msg->request[0]<=18+DSP_READ_TARGET_COUNT)return pcm_message(m,msg);
#endif
        if(msg->request[0]==18 || msg->request[0]==19){
            int result=pcm_message(m,msg);
#ifdef CODEX_MIC_SPEAKING
            if(msg->request[0]==18 && !result){
                m->speech_cue=1;
#ifdef CODEX_MIC_CALL_PROBE
                a->title(a->context,L"Voice call (15 sec)");
#else
                a->title(a->context,L"Speak now (5 sec)");
#endif
            }
#endif
            return result;
        }
        if(msg->request[0]==2)pcm_cancel();
#endif
        if(msg->request[0]>17)return -1;
        if(msg->request[0]>=14 && msg->request[0]<=15 && FN(m->capsule->code+CAPSULE_AUDIO,int(*)(BtHfOwner*,u32))
            (&m->capsule->owner,msg->request[0]==15))return -1;
        if(msg->request[0]==13 && probe(m->capsule,0))return -1;
        if(msg->request[0]==11){
            BtHfOwner*o=&m->capsule->owner;
            if(m->recovery_used || !recoverable(m->capsule))return -1;
            m->recovery_used=1;o->record.phase=HFR_PUBLISHED;o->record.error=0;o->record.service.error=0;
            if(FN(m->capsule->code+CAPSULE_SCO,int(*)(BtHfOwner*,u32))(o,1)){
                o->record.phase=HFR_HELD;o->record.service.error=3;return -1;
            }
            /* Worker handles this one explicit retry under the existing
             * cancellation flag, after both SCO and RFCOMM have closed. */
        }
        if(msg->request[0]==8)m->capsule->owner.guard.accept_mode=1;
        if(msg->request[0]==9)m->capsule->owner.guard.accept_mode=0;
        if(msg->request[0]==2)cancel(m->capsule);
        if(msg->request[0]==1 && probe(m->capsule,1))return -1;
        if(msg->request[0]>=3 && msg->request[0]<=4 && FN(m->capsule->code+CAPSULE_SCO,int(*)(BtHfOwner*,u32))
            (&m->capsule->owner,msg->request[0]==4))return -1;
        if(snapshot(m->capsule,m->snapshot))return -1;
        for(i=0;i<116;i++)msg->response[i]=((u8*)m->snapshot)[i];
        /* These extra fields allow a host to verify reuse, not just labels. */
        ((u32*)msg->response )[29]=m->capsule->owner.pid;
        ((u32*)msg->response )[30]=m->capsule->code;
        ((u32*)msg->response )[31]=CAPSULE_CRC;
        if(msg->request[0]==5){
            BtIncoming *b=&m->capsule->owner.incoming;
            ((u32*)msg->response)[21]=b->phase;
            ((u32*)msg->response)[22]=b->events;
            ((u32*)msg->response)[23]=b->last_type|(b->peer_matches<<8)|(b->exclusive<<9);
        }
#ifndef CODEX_CALL_REPEAT
        if(msg->request[0]==6){
            const volatile u32 *sub=*(const volatile u32*const volatile*)(0x4c0ab0cc+0xa5*4);
            u32 *out=(u32*)msg->response,n=0;
            for(i=21;i<29;i++)out[i]=0;
            if(sub)for(n=0;n<8 && sub[n*2];n++){
                if(n<3){out[22+n*2]=sub[n*2];out[23+n*2]=sub[n*2+1];}
            }
            out[21]=n;out[28]=*(const volatile u32*)0x4c04b580!=0;
        }
#else
        /* Subscription-table dump belongs to the diagnostic launcher. */
        if(msg->request[0]==6)return -1;
#endif
        if(msg->request[0]==7){
            BtScoGuard*g=&m->capsule->owner.guard;u32*out=(u32*)msg->response;
            out[21]=g->active;out[22]=g->calls;out[23]=g->matches;out[24]=g->caller;
            out[25]=g->error;out[26]=g->target;out[27]=g->prepared;out[28]=0;
        }
        if(msg->request[0]>=8 && msg->request[0]<=11){
            BtScoGuard*g=&m->capsule->owner.guard;u32*out=(u32*)msg->response;
            out[21]=g->active;out[22]=g->accept_mode;out[23]=g->accepts;out[24]=g->suppressed;
            out[25]=g->decision;out[26]=g->last_pending;out[27]=g->error;out[28]=g->stock_subscription_tag;
        }
        if(msg->request[0]==12){
            BtHfOwner*o=&m->capsule->owner;u32*out=(u32*)msg->response;
            out[21]=o->close_phase;out[22]=o->close_error;out[23]=o->close_tag;
        }
        if(msg->request[0]>=14 && msg->request[0]<=16){
            AudioPath*p=&m->capsule->owner.audio;u32*out=(u32*)msg->response;
            out[21]=p->phase;out[22]=p->error;out[23]=p->tag;out[24]=p->cancel;
            out[25]=word(p->handle.bytes);out[26]=p->handle.bytes[4]|(u32)p->handle.bytes[5]<<8;
            out[27]=m->capsule->owner.audio_generation;out[28]=0;
        }
        if(msg->request[0]==17){
            u32*out=(u32*)msg->response;
            /* Read-only cache/recipe evidence; not physical register readback. */
            out[21]=*(const volatile u8*)0x4c048aad|((u32)*(const volatile u8*)0x4c048ab0<<8);
            out[22]=*(const volatile u8*)0x4c0495c1|((u32)*(const volatile u8*)0x4c0495db<<8);
            for(i=0;i<6;i++)out[23+i]=((const volatile u32*)0x4c04a670)[i];
        }
        msg->response_size=128;
    }
    return 0;
}
