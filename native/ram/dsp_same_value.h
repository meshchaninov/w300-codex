/* Fixed, single-use same-value write experiment. No arbitrary address/value API.
 * Must execute ONLY inside the serialized native AUC callback. The outer worker
 * checks callback ownership, AUC PID, accessory0 and stock BTroute0.
 * Require the live base PCM signatures and exact local8k recipe/enable flags.
 * This does not change a recipe, enable a channel or patch executable code.
 */
#define DSP_READ_TARGET_COUNT 1u
static const u32 dsp_read_targets[1]={0x2e2c};
#define DSP_CONTROL (*(volatile u32*)0xfa040024)
#define DSP_ADDRESS (*(volatile u32*)0xfa040028)
#define DSP_DATA (*(volatile u32*)0xfa04002c)
static const u32 dsp_local_recipe[13]={
 0x08000200,0,0,0x30101010,0,0,0x0cb20cb2,0,
 0x0001001e,0x00320000,0x00001f40,0,0x00010001
};
/* Returns0 only after a completed command. Never retries a timed-out write. */
static int same_wait(AucDispatchOwner *o){
 u32 value=1;
 for(u32 i=0;i<2048 && o->sample[6]<8192;i++){
  o->sample[6]++;value=DSP_CONTROL;if(!value)break;
 }
 o->sample[2]=value;
 if(value){o->sample[0]=3;return -1;}
 return 0;
}
static int same_ready(AucDispatchOwner *o){
 u32 value=DSP_CONTROL;o->sample[2]=value;
 if(value){o->sample[0]=1;return -1;}
 if(o->sample[6]>=8192){o->sample[0]=3;return -1;}
 if(o->cancel){o->sample[0]=5;return -1;}
 return 0;
}
static int same_read(AucDispatchOwner *o,u32 address,u32 *value){
 if(same_ready(o))return -1;
 DSP_ADDRESS=address;BARRIER();DSP_CONTROL=2;BARRIER();
 if(same_wait(o))return -1;
 *value=DSP_DATA;return 0;
}
static void dsp_read(AucDispatchOwner *o){
 volatile u16 *gate=(volatile u16*)0xf9090014;
 u32 initial_gate=*gate,value,before_left,before_right;
 for(u32 i=0;i<8;i++)o->sample[i]=0;
 o->sample[5]=initial_gate|(initial_gate<<16);
 o->sample[7]=o->write_issued;
 if(o->write_issued){o->sample[0]=8;return;}
 if(!*(volatile u8*)0x4c0495c2){o->sample[0]=7;return;}
 if(!(initial_gate&4)){*gate=(u16)(*gate|4);BARRIER();}
 o->sample[1]=1;
 if(same_read(o,0x80,&value))goto done;
 if(value!=0x4eff0602){o->sample[0]=4;goto done;}
 if(same_read(o,0xb10c,&value))goto done;
 if(value!=0x00000100){o->sample[0]=4;goto done;}
 o->sample[1]=2;
 for(u32 i=0;i<13;i++){
  if(same_read(o,0x2e2c+i*2,&value))goto done;
  if(!i)o->sample[3]=value;
  if(value!=dsp_local_recipe[i]){o->sample[0]=4;goto done;}
 }
 if(same_read(o,0x2e2a,&before_left) || same_read(o,0x2e46,&before_right))goto done;
 /* Live odd read must alias the same pair before using native write address. */
 o->sample[1]=3;
 if(same_read(o,0x2e2d,&value))goto done;
 if(value!=o->sample[3]){o->sample[0]=4;goto done;}
 o->sample[1]=4;
 if(same_ready(o))goto done;
 DSP_ADDRESS=0x2e2d;BARRIER();DSP_DATA=o->sample[3];BARRIER();
 /* Record uncertainty before issuing the command; no second attempt even if
  * the completion/readback fails or the host disconnects. */
 o->write_issued=1;o->sample[7]=1;BARRIER();DSP_CONTROL=1;BARRIER();
 if(same_wait(o))goto done;
 o->sample[1]=5;
 for(u32 i=0;i<13;i++){
  if(same_read(o,0x2e2c+i*2,&value))goto done;
  if(!i)o->sample[4]=value;
  if(value!=dsp_local_recipe[i]){o->sample[0]=6;goto done;}
 }
 if(same_read(o,0x2e2a,&value))goto done;
 if(value!=before_left){o->sample[0]=6;goto done;}
 if(same_read(o,0x2e46,&value))goto done;
 if(value!=before_right){o->sample[0]=6;goto done;}
 o->sample[1]=6;
done:
 if(!(initial_gate&4)){*gate=(u16)(*gate&~4u);BARRIER();}
 o->sample[5]=(initial_gate&65535)|((u32)*gate<<16);
}
