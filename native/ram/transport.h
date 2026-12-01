static const char digits[]="0123456789abcdef";
static int num(void *p,u32 *v,u32 max){return PARSE(p,v,0,1)==1 && *v<=max;}
static char *hex(char *p,u32 v){int i;for(i=7;i>=0;i--)*p++=digits[(v>>(i*4))&15];return p;}
__attribute__((section(".text.at_entry")))
u32 codex_at_entry(void *parser,u8 *dispatch,u8 *result){
 u32 op,sid=0,a=0,b=0,hi=0,lo=0,count=0,words[32],i;Shared *s;char out[320],*p=out;const char *prefix="+ERAM:";
 if(!parser || !dispatch || !result)return 1;
 *dispatch=0;*result=4;
 if(!num(parser,&op,9))return 1;
 if(op>=2){if(!num(parser,&sid,65535) || !sid)return 1;}
 if(op==2){if(!num(parser,&a,MAX_PACKAGE) || a<32 || !num(parser,&hi,65535) || !num(parser,&lo,65535))return 1;b=(hi<<16)|lo;}
 if(op==3){
  if(!num(parser,&a,MAX_PACKAGE) || !num(parser,&count,64) || !count || a>MAX_PACKAGE-count)return 1;
  for(i=0;i<32;i++)if(!num(parser,&words[i],65535))return 1;
 }
 if(op==8){
  if(!num(parser,&count,64) || !count)return 1;
  for(i=0;i<32;i++)if(!num(parser,&words[i],65535))return 1;
 }
 if(op==9 && (!num(parser,&a,65535) || !a))return 1;
 if(op==7 && (!num(parser,&a,65535) || !a))return 1;
 if(!AT_END(*(void**)parser))return 1;
 for(i=0;prefix[i];i++)*p++=prefix[i];
 if(op==0){const char *v=
#ifdef CODEX_LOCAL_APP
 "4,64,24576," LOCAL_BUNDLE_ID;
#else
 "3,64,24576";
#endif
 for(i=0;v[i];i++)*p++=v[i];}
 else{
  s=shared();
  if(op==1){
   *p++='S';*p++=',';
   if(!s)*p++='B';
   else{
    p=hex(p,s->sid);*p++=',';p=hex(p,s->open);*p++=',';p=hex(p,s->mode);*p++=',';p=hex(p,s->tag);*p++=',';
    p=hex(p,s->received);*p++=',';p=hex(p,s->total);*p++=',';p=hex(p,s->error);
   }
  }else if(op==9){
   if(!s || !s->open || s->sid!=sid || s->seq!=a || s->op!=8 || s->flag!=0 || s->result || s->message.response_size>128)return 1;
   *p++='D';*p++=',';
   for(i=0;i<s->message.response_size;i++){
    *p++=digits[s->message.response[i]>>4];*p++=digits[s->message.response[i]&15];
   }
  }else if(op==7){
   if(!s || s->sid!=sid || s->request_sid!=sid || s->seq!=a)return 1;
   if(s->flag!=3){*p++='B';}
   else{BARRIER();*p++='R';*p++=',';p=hex(p,s->result);*p++=',';p=hex(p,s->value);BARRIER();s->flag=0;BARRIER();}
  }else{
#ifdef CODEX_LOCAL_APP
   /* Installed packages are immutable through the normal control channel. */
   if(op>=2 && op<=4)return 1;
   if(s && s->mode==4)return 1;
#endif
   if(!s || !s->open || s->sid!=sid || (s->flag!=0 && s->flag!=3) || s->seq>=65535)return 1;
   if(op!=6 && op!=8 && (s->mode==RUNNING || s->mode==STOPPING))return 1;
   s->op=op;s->request_sid=sid;s->a=a;s->b=b;s->count=count;s->seq++;
   if(op==3 || op==8)for(i=0;i<64;i++)s->bytes[i]=(u8)(words[i>>1]>>((1-(i&1))*8));
   BARRIER();s->flag=1;BARRIER();*p++='Q';*p++=',';p=hex(p,s->seq);
  }
 }
 if(SEND(out,(u16)(p-out),CHANNEL(parser),16))*result=0;
 return 2;
}
