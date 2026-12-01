/* Read-only kernel process-table inventory. No OSE CREATE/START, no MMIO. */
#include "api.h"
static int ram(u32 p,u32 bytes){return !(p&3) && p>=0x4c000000 && p<=0x4d000000-bytes;}
int module_entry(const RamApi*a,void*state,u32 event,void*data){
 (void)state;
 if(!a || a->version<3)return -1;
 if(event==RAM_START){a->title(a->context,L"Process capacity check");return 0;}
 if(event==RAM_MESSAGE){
  RamMessage*m=data;u32 v[14],i,limit=*(volatile u16*)0x4c0b60bc;
  u32 table=*(volatile u32*)0x4c0b60c0;
  u32 maximum=*(volatile u32*)0x4c0b60c4;
  /* 60bc is the allocated table extent, not its configured maximum.
   * Native44183224 first reuses6100, then compares60bc with60c4. */
  if(!m || m->request_size!=1 || m->request[0] || !limit || limit>4096 ||
     maximum<limit || maximum>4096 || !ram(table,limit*4))return -1;
  for(i=0;i<14;i++)v[i]=0;
  v[0]=limit;v[8]=table;
  for(i=0;i<limit;i++){
   u32 p=((volatile u32*)table)[i],name;u16 kind,index,generation;
   if(!p){v[6]++;continue;}
   if(!ram(p,68)){v[7]++;continue;}
   kind=*(volatile u16*)p;index=*(volatile u16*)(p+2);generation=*(volatile u16*)(p+4);
   if(kind!=0x5718 || index!=i || !generation){v[5]++;continue;}
   v[1]++;v[2]=i;name=*(volatile u32*)(p+64);
   if(ram(name,8) && ((volatile u8*)name)[0]=='C' && ((volatile u8*)name)[1]=='o' &&
      ((volatile u8*)name)[2]=='d' && ((volatile u8*)name)[3]=='e' && ((volatile u8*)name)[4]=='x'){
    v[3]++;v[4]=i;if(!v[9])v[9]=i|((u32)generation<<16);
   }
  }
  v[10]=*(volatile u8*)0x4c023834;
  v[11]=maximum;v[12]=*(volatile u32*)0x4c0b6100;
  for(i=0;i<56;i++)m->response[i]=((u8*)v)[i];
  m->response_size=56;
 }
 return 0;
}
