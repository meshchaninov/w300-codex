/* AT thread: OSE environment lookup, checked copies, parser/output only.
 * File work is queued for the MMI screen timer, never performed here. */
#define PARSE FN(0x44926339,u32(*)(void*,u32*,u32,u32))
#define AT_END FN(0x44926185,u32(*)(void*))
#define CHANNEL FN(0x449263d5,u32(*)(void*))
#define SEND FN(0x4492cad9,u32(*)(const char*,u16,u32,u32))
const char codex_at_name[]="*ECODEX=";
static const char hex_digits[]="0123456789abcdef";
static int number_at(void *p,u32 *n,u32 max){return PARSE(p,n,0,1)==1 && *n<=max;}
static char *hex_at(char *p,u32 n,int digits){int i;for(i=digits-1;i>=0;i--)*p++=hex_digits[(n>>(i*4))&15];return p;}
__attribute__((section(".text.at_entry")))
u32 codex_at_entry(void *parser,u8 *dispatch,u8 *result){
    u32 op,sid=0,turn=0,off=0,count=0,words[32],i,hi=0,lo=0,ms=0;
    char out[320],*p=out;Link m;Mailbox *b;const char *prefix="+ECODEX:";
    if(!parser || !dispatch || !result)return 1;
    *dispatch=0;*result=4;
    if(!number_at(parser,&op,7) || op==1 || op==2)return 1;
    if(op>=4){
        if(!number_at(parser,&sid,65535) || !sid || !number_at(parser,&turn,65535) || !turn)return 1;
        if(!number_at(parser,&off,REPLY_MAX))return 1;
        if(op==4 || op==5){if(!number_at(parser,&count,op==4?DOWNLOAD_CHUNK:UPLOAD_CHUNK) || !count)return 1;}
        if(op==5)for(i=0;i<32;i++)if(!number_at(parser,&words[i],65535))return 1;
        if(op==6 && (!number_at(parser,&hi,65535) || !number_at(parser,&lo,65535) || !number_at(parser,&ms,45000) || ms<500))return 1;
    }
    if(!AT_END(*(void**)parser))return 1;
    for(i=0;prefix[i];i++)*p++=prefix[i];
    if(op==0){const char *v="3,128,64";for(i=0;v[i];i++)*p++=v[i];}
    else{
        b=mailbox();
        if(op==3){
            *p++='3';*p++=',';
            if(!snapshot(b,&m))*p++='B';
            else for(i=0;i<8;i++)p=hex_at(p,((u32*)&m)[i],8);
        }else if(op==7){
            if(!b || b->seq!=off || b->sid!=sid || b->turn!=turn)return 1;
            if(b->flag!=3){*p++='7';*p++=',';*p++='B';}
            else{
                BARRIER();
                if(!b->result){*p++='7';*p++=',';*p++='E';}
                else if(b->op==4){
                    *p++='4';*p++=',';p=hex_at(p,sid,4);*p++=',';p=hex_at(p,turn,4);*p++=',';p=hex_at(p,b->off,8);*p++=',';
                    for(i=0;i<b->count;i++)p=hex_at(p,b->data[i],2);
                }else{
                    *p++=b->op==5?'5':'6';*p++=',';p=hex_at(p,b->size,8);
                    if(b->op==6){*p++=',';p=hex_at(p,b->result_crc,8);}
                }
                BARRIER();b->flag=0;BARRIER();
            }
        }else{
            if(!snapshot(b,&m) || m.state!=LINK_WAITING || m.sid!=sid || m.turn!=turn || (b->flag!=0 && b->flag!=3))return 1;
            if(op==4 && (m.size>INPUT_MAX || off>m.size || count>m.size-off))return 1;
            if(op==5 && off>REPLY_MAX-count)return 1;
            if(b->seq>=131072)return 1;
            b->op=op;b->sid=sid;b->turn=turn;b->off=off;b->count=count;b->crc=(hi<<16)|lo;b->ms=ms;b->seq++;
            if(op==5)for(i=0;i<64;i++)b->data[i]=(u8)(words[i>>1]>>((1-(i&1))*8));
            BARRIER();b->flag=1;BARRIER();
            *p++='Q';*p++=',';p=hex_at(p,b->seq,8);
        }
    }
    if(SEND(out,(u16)(p-out),CHANNEL(parser),16))*result=0;
    return 2;
}
