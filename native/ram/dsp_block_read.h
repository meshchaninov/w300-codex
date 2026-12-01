/* Included by the worker, after firmware primitives. One callback/region. */
#include "dsp_block_regions.h"
static void dsp_read(AucDispatchOwner *o){
 volatile u32 *control=(volatile u32*)0xfa040024,*address=(volatile u32*)0xfa040028;
 volatile u16 *gate=(volatile u16*)0xf9090014;
 u32 index=o->sample[7],start,count,initial_gate,after,polls,total=0;
 o->block_count=0;o->block_generation=0;o->block_index=0;
 for(u32 i=0;i<8;i++)o->sample[i]=0;
 if(!index || index>DSP_READ_TARGET_COUNT){o->sample[0]=4;return;}
 start=dsp_block_regions[index-1][0];count=dsp_block_regions[index-1][1];
 o->sample[7]=index;o->sample[4]=*(volatile u8*)0x4c023834;
 initial_gate=*gate;o->sample[5]=initial_gate;
 if(!(initial_gate&4)){*gate=(u16)(*gate|4);BARRIER();}
 o->block_index=index;
 for(u32 i=0;i<count;i++){
  after=*control;if(!i)o->sample[1]=after;
  if(after){o->sample[0]=1;o->sample[2]=after;goto restore_gate;}
  if(total>=8192){o->sample[0]=3;goto restore_gate;}
  if(o->cancel){o->sample[0]=5;goto restore_gate;}
  *address=start+i*2;BARRIER();*control=2;BARRIER();
  for(polls=0;polls<2048 && total<8192;polls++){
   total++;after=*control;if(!after)break;
  }
  o->sample[2]=after;
  if(after){o->sample[0]=3;goto restore_gate;}
  o->block[i]=*(volatile u32*)0xfa04002c;o->block_count=i+1;
 }
 o->block_generation=o->generation;
restore_gate:
 if(!(initial_gate&4)){*gate=(u16)(*gate&~4u);BARRIER();}
 o->sample[3]=o->block_count;o->sample[6]=total;o->sample[5]|=(u32)*gate<<16;
}
int bt_radio_block_copy(AucDispatchOwner *o,u32 chunk,u32 *out){
 u32 seq,generation,index,offset,n,i;
 if(!o || !out || chunk>=8 || o->busy || o->active || o->error || !o->sampled || o->sample[0])return -1;
 seq=o->sequence;generation=o->generation;index=o->block_index;BARRIER();
 if((seq&1) || !index || index>DSP_READ_TARGET_COUNT || o->block_generation!=generation ||
    o->block_count!=dsp_block_regions[index-1][1] || o->snapshot[4]!=1 || o->snapshot[2] ||
    o->snapshot[24]!=ORIGINAL || (o->sample[5]&65535)!=(o->sample[5]>>16))return -1;
 offset=chunk*DSP_BLOCK_CHUNK;if(offset>=o->block_count)return -1;
 n=o->block_count-offset;if(n>DSP_BLOCK_CHUNK)n=DSP_BLOCK_CHUNK;
 out[0]=0x43590000u|generation;out[1]=index;out[2]=offset;out[3]=o->block_count;
 out[4]=n;out[5]=dsp_block_regions[index-1][0]+2*offset;out[6]=o->sample[5];out[7]=o->pid;
 for(i=0;i<n;i++)out[8+i]=o->block[offset+i];
 BARRIER();
 if(seq!=o->sequence || generation!=o->generation || o->busy || o->active)return -1;
 return (int)((8+n)*4);
}
