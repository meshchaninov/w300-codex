/* Included after commit/module/stop. Every local file is pinned by size/CRC,
 * then passes the SAME relocation, privilege and cache checks as RAM upload.
 * A provider's synchronous code-only result is checked before advancing. */
#define LOCAL_OPEN FN(0x4553c701,int(*)(const u16*,const u16*,u32,u32,void*))
#define LOCAL_STAT FN(0x4553cf75,int(*)(const u16*,const u16*,void*))
#define LOCAL_CLOSE FN(0x4553d939,int(*)(int))
#define LOCAL_READ FN(0x4553db99,int(*)(int,void*,int))
#define LOCAL_SEEK FN(0x4553df41,int(*)(int,int,int))
static void local_prepare(Host*h){
 Shared*s=h->shared;u32 i;int fd=-1,n,ok=0;
 const LocalPackage*p=&local_packages[h->local_step];
 if(LOCAL_STAT(L"/usb/other",p->name,0)<0)goto done;
 fd=LOCAL_OPEN(L"/usb/other",p->name,1,0x180,0);if(fd<0)goto done;
 if(LOCAL_SEEK(fd,0,2)!=(int)p->size || LOCAL_SEEK(fd,0,0)!=0)goto done;
 s->staging=s->valid?1-s->active:0;
 n=LOCAL_READ(fd,bank(s,s->staging),p->size);
 if(n!=(int)p->size)goto done;
 if(LOCAL_CLOSE(fd)<0){fd=-1;goto done;}fd=-1;
 s->received=s->total=p->size;s->expected_crc=p->crc;s->uploading=1;
 if(commit(s)!=OK || s->tag!=p->tag)goto done;
 if(h->local_step<4){
  for(i=0;i<MAX_STATE;i++)s->state[i]=0;
  s->mode=RUNNING;
  if(module(h,RAM_START,0)<0)goto done;
  const u32*result=(const u32*)s->state;
  if(result[0]!=1 || (result[1]!=1 && result[1]!=2) ||
     (result[2]&31) || result[2]<0x4c000000 || result[2]>0x4e000000-p->image_size ||
     result[3]!=p->kind || result[4]!=p->image_size)goto done;
  if(module(h,RAM_STOP,0)!=0)goto done;
  s->mode=4;h->local_step++;label(h,L"Calling Codex");
 }else{s->mode=READY;label(h,L"Calling Codex");}
 ok=1;
 done:
 if(fd>=0)(void)LOCAL_CLOSE(fd);
 if(!ok){s->mode=4;s->valid=0;s->error=MODULE_FAILED;s->uploading=0;
  (void)local_ring_stop(&h->ring);label(h,L"Codex files unavailable");}
}
