/* AT thread uses only fixed files and stack-local state, never Book/UI/audio. */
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
    u32 op,sid=0,turn=0,off=0,count=0,words[32],i,size,crc,hi=0,lo=0,ms=0;
    char out[320],*p=out;u8 data[128];Link m,ready;int f,n,ok=0;
    const char *prefix="+ECODEX:";
    if(!parser || !dispatch || !result)return 1;
    *dispatch=0;*result=4;
    if(!number_at(parser,&op,6) || op==1 || op==2)return 1;
    if(op>=4){
        if(!number_at(parser,&sid,65535) || !sid || !number_at(parser,&turn,65535) || !turn)return 1;
        if(!number_at(parser,&off,REPLY_MAX))return 1;
        if(op!=6){if(!number_at(parser,&count,op==4?DOWNLOAD_CHUNK:UPLOAD_CHUNK) || !count)return 1;}
        if(op==5)for(i=0;i<32;i++)if(!number_at(parser,&words[i],65535))return 1;
        if(op==6 && (!number_at(parser,&hi,65535) || !number_at(parser,&lo,65535) || !number_at(parser,&ms,45000) || ms<500))return 1;
    }
    if(!AT_END(*(void**)parser))return 1;
    for(i=0;prefix[i];i++)*p++=prefix[i];
    if(op==0){const char *v="2,128,64";for(i=0;v[i];i++)*p++=v[i];ok=1;}
    else if(op==3){
        *p++='3';*p++=',';
        if(!read_link(control_name,&m)){*p++='B';ok=1;}
        else{for(i=0;i<8;i++)p=hex_at(p,((u32*)&m)[i],8);ok=1;}
    }else{
        if(!active_link(sid,turn,&m))return 1;
        if(op==4){
            if(m.size>INPUT_MAX || off>m.size || count>m.size-off)return 1;
            f=FOPEN(audio_dir,input_name,1,0x180,0);if(f<0)return 1;
            n=FSEEK(f,off,0)==(int)off?FREAD(f,data,count):-1;
            if(FCLOSE(f)<0 || n!=(int)count)return 1;
            *p++='4';*p++=',';p=hex_at(p,sid,4);*p++=',';p=hex_at(p,turn,4);*p++=',';p=hex_at(p,off,8);*p++=',';
            for(i=0;i<count;i++)p=hex_at(p,data[i],2);
            ok=1;
        }else if(op==5){
            if(off>REPLY_MAX-count || (off && file_size(audio_dir,reply_name)!=(int)off))return 1;
            for(i=0;i<64;i++)data[i]=(u8)(words[i>>1]>>((1-(i&1))*8));
            f=FOPEN(audio_dir,reply_name,off?2:0x302,0x180,0);if(f<0)return 1;
            n=FSEEK(f,off,0)==(int)off?FWRITE(f,data,count):-1;
            if(FCLOSE(f)<0 || n!=(int)count)return 1;
            *p++='5';*p++=',';p=hex_at(p,off+count,8);ok=1;
        }else{
            if(!off || !file_crc(reply_name,REPLY_MAX,&size,&crc) || size!=off || crc!=((hi<<16)|lo))return 1;
            if(!active_link(sid,turn,&m))return 1;
            ready=m;ready.size=size;ready.crc=crc;ready.ms=ms;
            if(!write_link(ready_name,&ready))return 1;
            *p++='6';*p++=',';p=hex_at(p,size,8);*p++=',';p=hex_at(p,crc,8);ok=1;
        }
    }
    if(ok && SEND(out,(u16)(p-out),CHANNEL(parser),16))*result=0;
    return 2;
}
