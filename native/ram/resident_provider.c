#include "resident_provider.h"
#include "firmware.h"
#define CURRENT FN(0x4418fdf0,u32(*)(void))
#define BID FN(0x4418fe28,u32(*)(u32))
#define GET FN(0x44149d27,u32(*)(u32,const char*))
#define SET FN(0x44149d3b,u32(*)(u32,const char*,u32))
#define MAGIC 0x43525031u
extern u32 ram_cpu_mode(void);
static u32 word(const u8*p){return p[0]|(u32)p[1]<<8|(u32)p[2]<<16|(u32)p[3]<<24;}
static int firmware(void){
    return *(volatile u32*)0x448fc948==0xb081b5f0 &&
        *(volatile u32*)0x44c03edc==0x3c76 && *(volatile u32*)0x448ff53c==0x3cae;
}
static int spec_valid(const ResidentSpec*s){
    if(!s || !s->kind || !s->size || s->size>16384 || (s->size&3) ||
       s->reloc_count>512 || !s->key || (s->reloc_count && !s->relocs))return 0;
    for(u32 i=0;i<s->reloc_count;i++)
        if((s->relocs[i]&3) || s->relocs[i]>s->size-4 || (i && s->relocs[i]<=s->relocs[i-1]))return 0;
    return 1;
}
static int image_valid(const ResidentSpec*s,const u8*code,u32 base){
    u32 hash=2166136261u,reloc=0,i=0;
    while(i<s->size){
        if(reloc<s->reloc_count && i==s->relocs[reloc]){
            u32 value=word(code+i);
            if(value<base || value-base>=s->size)return 0;
            value-=base;
            for(u32 k=0;k<4;k++){hash=(hash^(value&255))*16777619u;value>>=8;}
            i+=4;reloc++;
        }else hash=(hash^code[i++])*16777619u;
    }
    return hash==s->fnv && reloc==s->reloc_count;
}
int resident_provider_valid(const ResidentSpec*s,const ResidentProvider*p){
    u32 address=(u32)p;
    if(!spec_valid(s) || address<0x4c000000u || address>0x4dfff000u || (address&3))return 0;
    u32 code=(address+sizeof(*p)+31)&~31u;
    if(code>0x4e000000u-s->size || p->magic!=MAGIC || p->abi!=1 || p->kind!=s->kind ||
       p->size!=s->size || p->fnv!=s->fnv || p->code!=code)return 0;
    return image_valid(s,(const u8*)code,code);
}
ResidentProvider*resident_provider_find(const ResidentSpec*s){
    if(!firmware() || !spec_valid(s))return 0;
    u32 bid=BID(CURRENT());if(!bid || bid==~0u)return 0;
    ResidentProvider*p=(ResidentProvider*)GET(bid,s->key);
    return resident_provider_valid(s,p)?p:0;
}
ResidentProvider*resident_provider_install(const ResidentSpec*s,const u8*image,u32*status){
    if(!status)return 0;
    *status=RP_INVALID;
    if(!firmware() || !spec_valid(s) || !image || !image_valid(s,image,0))return 0;
    u32 mode=ram_cpu_mode();if(mode!=0x13 && mode!=0x1f)return 0;
    u32 bid=BID(CURRENT());if(!bid || bid==~0u)return 0;
    u32 existing=GET(bid,s->key);
    if(existing){
        ResidentProvider*p=(ResidentProvider*)existing;
        if(!resident_provider_valid(s,p))return 0;
        *status=RP_REUSED;return p;
    }
    ResidentProvider*p=ALLOC(sizeof(*p)+31+s->size,1,5);
    if(!p){*status=RP_NO_MEMORY;return 0;}
    u32 address=(u32)p,base=(address+sizeof(*p)+31)&~31u;
    if(address<0x4c000000u || address>0x4dfff000u || (address&3) || base>0x4e000000u-s->size){FREE(p);return 0;}
    u8*code=(u8*)base;
    for(u32 i=0;i<s->size;i++)code[i]=image[i];
    for(u32 i=0;i<s->reloc_count;i++)*(u32*)(code+s->relocs[i])+=base;
    p->magic=MAGIC;p->abi=1;p->kind=s->kind;p->size=s->size;p->fnv=s->fnv;p->code=base;
    if(!resident_provider_valid(s,p)){FREE(p);return 0;}
    FN(0x441419ec,void(*)(u32,u32))(base,base+s->size-1);
    FN(0x441419e0,void(*)(void))();
    FN(0x44141a1c,void(*)(u32,u32))(base,base+s->size-1);
    FN(0x441419e0,void(*)(void))();
    /* Never free after attempted publication, even if SET/GET disagree. */
    (void)SET(bid,s->key,address);
    if(GET(bid,s->key)!=address){*status=RP_UNCONFIRMED;return 0;}
    *status=RP_INSTALLED;return p;
}
