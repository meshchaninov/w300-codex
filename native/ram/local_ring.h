/* Local earpiece ringback. No recording, no SCO, no callbacks into a
 * replaceable module. Uses the same AudioControl vtable as verified v5.
 * Start of the conversation waits for handle disappearance + 500ms settle. */
typedef struct {void*audio;u32 handle,flags,stopping,wait,quiet;u8 volume;} LocalRing;
#define RING_AUDIO FN(0x450db95d,void*(*)(void))
#define RING_GAIN FN(0x453e0f3d,int(*)(u32,signed char*,u8*))
#define RING_VOLUME_CONTROL FN(0x450e2715,void(*)(int))
#define RING_IS_VOLUME_BOOK FN(0x455cba29,int(*)(Book*))
#define RING_METHOD(o,offset,t) ((t)((*(const u32*const*)(o))[(offset)/4]))
static int local_ring_alive(LocalRing*r){
 signed char gain=0;u8 type=0;
 return r->handle && RING_GAIN(r->handle,&gain,&type)>=0;
}
static void local_ring_restore(LocalRing*r){
 if(r->flags&1)RING_METHOD(r->audio,0xd0,int(*)(void*,int,u8))(r->audio,3,r->volume);
 if(r->flags&2)RING_VOLUME_CONTROL((r->flags>>2)&1);
 r->flags=0;
}
static void local_ring_play(LocalRing*r){
 u32 handle=0;
 int result=RING_METHOD(r->audio,0xa4,int(*)(void*,void*,int,int,const u16*,int,u32*))
   (r->audio,0,0x30d6,0,L"/usb/audio/codex-ringback.mp3",0,&handle);
 if(result>=0 && handle)r->handle=handle;
 else{r->stopping=1;local_ring_restore(r);}
}
static void local_ring_begin(LocalRing*r){
 Book*b;r->audio=RING_AUDIO();if(!r->audio){r->stopping=1;return;}
 if(RING_METHOD(r->audio,0xd4,int(*)(void*,int,u8*))(r->audio,3,&r->volume)<0 ||
    r->volume<18 || r->volume>33){r->stopping=1;return;}
 r->flags=1;b=FIND_BOOK(RING_IS_VOLUME_BOOK);
 if(b){r->flags|=2|((((u8*)b)[32]!=0)<<2);RING_VOLUME_CONTROL(1);}
 if(RING_METHOD(r->audio,0xd0,int(*)(void*,int,u8))(r->audio,3,30)<0){
  local_ring_restore(r);r->stopping=1;return;}
 local_ring_play(r);
}
static void local_ring_tick(LocalRing*r){
 if(!r->stopping && r->audio && !local_ring_alive(r)){r->handle=0;local_ring_play(r);}
}
static int local_ring_stop(LocalRing*r){
 if(!r->stopping){r->stopping=1;
  if(r->handle)RING_METHOD(r->audio,0xa8,int(*)(void*,u32))(r->audio,r->handle);}
 if(local_ring_alive(r)){r->quiet=0;return ++r->wait>200?-1:0;}
 r->handle=0;local_ring_restore(r);
 return ++r->quiet>=20?1:0;
}
static void local_ring_force_stop(LocalRing*r){
 if(r->audio && r->handle && !r->stopping)
  RING_METHOD(r->audio,0xa8,int(*)(void*,u32))(r->audio,r->handle);
 r->stopping=1;local_ring_restore(r);
}
