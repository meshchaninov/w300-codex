#ifndef CODEX_AUC_SHARED_PATH_H
#define CODEX_AUC_SHARED_PATH_H
#include "audio_path.h"
/* Pure classifier for a stable snapshot, not an admission/reconfiguration API.
 * R4EA031 only. The caller must bound coexistence, retain its DSP lease, and
 * stop on changing snapshots, route/codec changes or unknown native paths.
 * STOP still requires the original exclusive-path restoration preflight.
 */
static u32 auc_row_word(const u8*p){
 return p[0]|(u32)p[1]<<8|(u32)p[2]<<16|(u32)p[3]<<24;
}
static int auc_shared_path(const u8*table,const u8*slots,u32 pid,const AudioPath*path){
 if(!table || !slots || !path || !pid || path->phase!=AP_OPEN || path->error || path->cancel ||
    !path->handle.bytes[0] || path->handle.bytes[1] || path->handle.bytes[2] ||
    path->handle.bytes[3]!=255 || path->handle.bytes[4] || path->handle.bytes[5]!=255)return 0;
 /* Mono mic0/ear0; no alternative physical endpoint, new digital source1. */
 if(slots[3] || slots[4] || slots[5]!=255 || slots[6]!=255 || slots[7]!=255 ||
    slots[9]!=1 || slots[10]!=1 || slots[16]!=1 ||
    (slots[2]!=1 && slots[2]!=2))return 0;
 u32 owned=0,stock=0;
 for(u32 i=0;i<10;i++){
  const u8*r=table+20*i;
  if(!r[0])continue;
  if(r[0]!=1 || !r[1] || r[2] || r[7] || r[8])return 0;
  if(auc_row_word(r+16)==pid && auc_row_word(r+12)==path->tag){
   for(u32 j=0;j<6;j++)if(r[j+1]!=path->handle.bytes[j])return 0;
   if(++owned!=1)return 0;
  }else{
   /* Fixed boot process @AUDIO, generation1/index226, observed repeatedly.
    * Permit precisely source1/ear0, not a second microphone or new sink. */
   if(auc_row_word(r+16)!=65762 || r[1]==path->handle.bytes[0] ||
      r[3]!=1 || r[4]!=255 || r[5] || r[6]!=255 || ++stock!=1)return 0;
  }
 }
 return owned==1 && stock==1;
}
#endif
