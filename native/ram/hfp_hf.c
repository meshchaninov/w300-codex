/* Minimal HFP-HF service-level negotiation; CVSD only, no call commands.
 * Transport-independent. This does not register SDP or open SCO by itself.
 */
#include "hfp_hf.h"
static int eq(const char *a,const char *b){while(*a && *a==*b){a++;b++;}return *a==*b;}
static const char *prefix(const char *a,const char *b){while(*b){if(*a++!=*b++)return 0;}return a;}
static void spaces(const char **p){while(**p==' ')(*p)++;}
static int number(const char **p,u32 *v){
    u32 n=0,count=0;spaces(p);
    while(**p>='0' && **p<='9'){
        if(++count>5)return 0;
        n=n*10u+(u32)(*(*p)++-'0');if(n>65535u)return 0;
    }
    if(!count)return 0;
    *v=n;spaces(p);return 1;
}
static int token(const char **p,char c){spaces(p);if(**p!=c)return 0;(*p)++;return 1;}
static void fail(Hf *h,u32 error){h->phase=HF_FAILED;h->error=error;h->tx_size=0;h->used=0;}
static void queue(Hf *h,const char *s,u32 phase){
    u32 i=0;if(h->tx_size){fail(h,HF_SEQUENCE);return;}
    while(s[i]){if(i>=sizeof(h->tx)){fail(h,HF_OVERFLOW);return;}h->tx[i]=s[i];i++;}
    h->tx_size=(u8)i;h->phase=phase;h->seen=0;h->age=0;
}
void hf_stop(Hf *h){u32 i;for(i=0;i<sizeof(*h);i++)((u8*)h)[i]=0;}
void hf_begin(Hf *h){hf_stop(h);queue(h,"AT+BRSF=0\r",HF_BRSF);}
u32 hf_take(Hf *h,u8 *out){u32 i,n=h->tx_size;for(i=0;i<n;i++)out[i]=(u8)h->tx[i];h->tx_size=0;return n;}
static int names(Hf *h,const char *p){
    u32 n=0,call=0,setup=0,held=0,v;char name[24];
    do{
        u32 i=0;if(++n>16 || !token(&p,'(') || !token(&p,'"'))return 0;
        while(*p && *p!='"'){if(i+1>=sizeof(name))return 0;name[i++]=*p++;}name[i]=0;
        if(!token(&p,'"') || !token(&p,',') || !token(&p,'(') || !number(&p,&v))return 0;
        while(*p==',' || *p=='-'){p++;if(!number(&p,&v))return 0;}
        if(!token(&p,')') || !token(&p,')'))return 0;
        if(eq(name,"call")){if(call)return 0;call=n;}
        if(eq(name,"callsetup")){if(setup)return 0;setup=n;}
        if(eq(name,"callheld")){if(held)return 0;held=n;}
        spaces(&p);if(!*p)break;if(!token(&p,','))return 0;spaces(&p);if(!*p)return 0;
    }while(*p);
    if(!call || !setup || !held)return 0;
    h->count=n;h->call_index=call;h->setup_index=setup;h->held_index=held;return 1;
}
static int value(Hf *h,u32 index,u32 v){
    if(index==h->call_index){if(v>1)return 0;h->call=(u8)v;}
    if(index==h->setup_index){if(v>3)return 0;h->setup=(u8)v;}
    if(index==h->held_index){if(v>2)return 0;h->held=(u8)v;}
    return 1;
}
static int values(Hf *h,const char *p){
    u32 i,v;for(i=1;i<=h->count;i++){
        if(!number(&p,&v) || !value(h,i,v))return 0;
        if(i<h->count && !token(&p,','))return 0;
    }return !*p;
}
static void line(Hf *h,const char *s){
    const char *p;u32 v,index;
    if(!*s)return;
    if(eq(s,"ERROR") || prefix(s,"+CME ERROR:")){fail(h,HF_REMOTE_ERROR);return;}
    if(eq(s,"OK")){
        if(h->phase==HF_CMER){h->phase=HF_READY;h->age=0;return;}
        if(!h->seen){fail(h,HF_SEQUENCE);return;}
        switch(h->phase){
            case HF_BRSF:queue(h,"AT+CIND=?\r",HF_CIND_NAMES);break;
            case HF_CIND_NAMES:queue(h,"AT+CIND?\r",HF_CIND_VALUES);break;
            case HF_CIND_VALUES:queue(h,"AT+CMER=3,0,0,1\r",HF_CMER);break;
            default:fail(h,HF_SEQUENCE);
        }return;
    }
    if((p=prefix(s,"+BRSF:"))){
        if(h->phase!=HF_BRSF || !number(&p,&v) || *p){fail(h,HF_BAD_LINE);return;}
        h->features=v;h->seen=1;return;
    }
    if((p=prefix(s,"+CIND:"))){
        int ok=h->phase==HF_CIND_NAMES?names(h,p):h->phase==HF_CIND_VALUES?values(h,p):0;
        if(!ok){fail(h,HF_BAD_LINE);return;}h->seen=1;return;
    }
    if((p=prefix(s,"+CIEV:"))){
        if(h->phase!=HF_READY || !number(&p,&index) || !index || index>h->count ||
           !token(&p,',') || !number(&p,&v) || *p || !value(h,index,v))fail(h,HF_BAD_LINE);
    }
    /* Unknown unsolicited notifications (including RING) cause no action. */
}
void hf_feed(Hf *h,const u8 *data,u32 size){
    u32 i;if(h->phase==HF_OFF || h->phase==HF_FAILED)return;
    for(i=0;i<size;i++){
        u8 c=data[i];
        if(c=='\r' || c=='\n'){
            if(h->used){h->line[h->used]=0;h->used=0;line(h,h->line);}
        }else{
            if(c<32 || c>126){fail(h,HF_BAD_LINE);return;}
            if(h->used>=sizeof(h->line)-1){fail(h,HF_OVERFLOW);return;}
            h->line[h->used++]=(char)c;
        }
        if(h->phase==HF_FAILED)return;
    }
}
void hf_tick(Hf *h,u32 ms){
    if(h->phase<=HF_OFF || h->phase>=HF_READY)return;
    if(ms>=5000u || h->age>=5000u-ms)fail(h,HF_TIMEOUT);else h->age+=ms;
}
