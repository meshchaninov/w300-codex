/* Single changed-value bus-address experiment, only while PCM is paused.
 * Only a diagnostic string is touched: Pcmif_InterruptFunc -> Qcmif_... .
 * Native writer address is requested word+1. A bounded enclosing text window
 * detects unexpected aligned/unaligned placement and permits exact rollback
 * through the SAME write register address only when placement is unambiguous.
 * No executable code, function pointer or PCM configuration is written.
 */
static const u32 marker_original[20]={
 0x006d0069,0x0066005f,0x0064006c,0x005f0070,0x0072006f,0x00630000,
 0x00500063,0x006d0069,0x0066005f,0x0049006e,0x00740065,0x00720072,
 0x00750070,0x00740046,0x0075006e,0x00630000,0x004d004d,0x0041005f,
 0x00440065,0x0063006f
};
static int marker_write(AucDispatchOwner *o,u32 value){
 u32 busy=PA_CONTROL;
 if(busy || o->marker_writes>=2 || o->sample[6]>=8192){o->sample[0]=10;return -1;}
 PA_ADDRESS=0xb1c5;BARRIER();PA_DATA=value;BARRIER();
 o->marker_writes++;BARRIER();PA_CONTROL=1;BARRIER();
 for(u32 i=0;i<2048 && o->sample[6]<8192;i++){
  o->sample[6]++;busy=PA_CONTROL;if(!busy)break;
 }
 o->sample[2]=busy;if(busy){o->sample[0]=3;return -1;}
 return 0;
}
static u32 marker_word(u32 index){
 u32 v=marker_original[index/2];return (index&1)?v&65535:v>>16;
}
static int pause_name_marker(AucDispatchOwner *o){
 u32 value,after[20],matches=0,offset=0;
 if(o->marker_writes || o->marker_state){o->sample[0]=10;return -1;}
 for(u32 i=0;i<20;i++){
  if(pause_read(o,0xb1b8+2*i,&value))return -1;
  if(value!=marker_original[i]){o->sample[0]=4;return -1;}
 }
 if(o->cancel){o->sample[0]=5;return -1;}
 o->marker_state=1;
 if(marker_write(o,0x00510063))return -1;
 for(u32 i=0;i<20;i++)if(pause_read(o,0xb1b8+2*i,&after[i]))return -1;
 for(u32 candidate=0;candidate<39;candidate++){
  u32 equal=1;
  for(u32 i=0;i<40;i++){
   u32 expected=i==candidate?0x51:i==candidate+1?0x63:marker_word(i);
   u32 actual=(i&1)?after[i/2]&65535:after[i/2]>>16;
   if(expected!=actual){equal=0;break;}
  }
  if(equal){matches++;offset=candidate;}
 }
 /* No speculative second write if the changed data cannot be localized. */
 if(matches!=1){o->sample[0]=10;return -1;}
 o->marker_offset=offset;o->marker_state=2;
 value=(marker_word(offset)<<16)|marker_word(offset+1);
 o->marker_state=3;
 if(marker_write(o,value))return -1;
 for(u32 i=0;i<20;i++){
  if(pause_read(o,0xb1b8+2*i,&value))return -1;
  if(value!=marker_original[i]){o->sample[0]=11;return -1;}
 }
 o->marker_state=4;
 if(offset!=12){o->sample[0]=12;return -1;}
 return 0;
}
