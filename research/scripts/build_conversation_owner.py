"""Offline persistent conversation coordinator; provider installation absent."""
import json,struct
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/conversation-owner-offline'
FIELDS=['pid','ui_pid','phase','error','stop_requested','ticks','ui_ticks','stable','keepalive','ignored','wait_phase','restart_requested','api',
 'stop_snapshot','stop_paths','shared_audio','hf','dsp','route','hf.pid','hf.busy','hf.cancel','hf.controller_pid','hf.bridge',
 'hf.bridge.path','hf.bridge.dsp','hf.bridge.route','hf.bridge_bound','hf.bridge_close_requested',
 'hf.audio.phase','hf.audio.tag','hf.audio.error','hf.audio.handle','hf.hf.phase','hf.sco.phase','hf.incoming.phase',
 'hf.record.phase','hf.record.error','hf.record.service.error','hf.incoming.error','hf.guard.error',
 'hf.guard.active','hf.guard.accept_mode','hf.peer.connection','hf.dte.claimed','hf.dte.slot[6]',
 'hf.close_error','dsp.phase','dsp.pending','dsp.controller_pid','dsp.lease.phase','dsp.lease.owner',
 'dsp.audio.pid','dsp.audio.bluetooth_pid','dsp.audio.busy','dsp.audio.active',
 'dsp.audio.monitor_dirty','dsp.audio.port.uncertain','dsp.audio.monitor_writes','dsp.audio.port.sends',
 'dsp.audio.pause_used','dsp.audio.sampled','dsp.audio.auc_calls','dsp.audio.callback_pid','dsp.audio.sample',
 'route.pid','route.controller_pid','route.auc_pid','route.phase','route.busy','route.held','route.touched',
 'route.cancel','route.error','route.native_status','route.backup','route.expected']
def build():
 OUT.mkdir(exist_ok=True);objects=[]
 flags=['-DCODEX_HF_CLOSE_BARRIER','-DCODEX_DSP_PAUSE=10','-DCODEX_ROUTE_PCM_LINE']
 for stem in ('conversation_owner','dsp_bridge_status','audio_close_barrier','audio_path'):
  obj=OUT/(stem+'.o');objects.append(str(obj))
  run('arm-none-eabi-gcc',*FLAGS,*flags,'-c',str(ROOT/'native/ram'/(stem+'.c')),'-o',str(obj))
 entry=OUT/'entry.o';objects.append(str(entry))
 run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/conversation_entry.S'),'-o',str(entry))
 elf=OUT/'owner.elf'
 run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-e','conversation_create','-o',str(elf),*objects)
 blob,meta=package(elf,225,0)
 (OUT/'offsets.c').write_text('#include "conversation_owner.h"\n#include <stddef.h>\nconst unsigned offsets[]={'+','.join('offsetof(ConversationOwner,'+n+')' for n in FIELDS)+',sizeof(ConversationOwner)};\n')
 run('arm-none-eabi-gcc',*FLAGS,*flags,'-I',str(ROOT/'native/ram'),'-c',str(OUT/'offsets.c'),'-o',str(OUT/'offsets.o'))
 run('arm-none-eabi-objcopy','-O','binary','--only-section=.rodata',str(OUT/'offsets.o'),str(OUT/'offsets.bin'))
 offsets=dict(zip(FIELDS+['size'],struct.unpack('<'+str(len(FIELDS)+1)+'I',(OUT/'offsets.bin').read_bytes())))
 (OUT/'offsets.json').write_text(json.dumps(offsets,indent=2)+'\n')
 (OUT/'plan.json').write_text(json.dumps(dict(offline_only=True,hardware_tested=False,
    provider_code_identity_validated=False,provider_installer_implemented=False,
    image_bytes=meta['image_bytes'],state_bytes=offsets['size'],sha256=sha(blob)),indent=2)+'\n')
 return blob,symbols(elf),offsets
if __name__=='__main__':
 blob,_,_=build();print(dict(offline_only=True,bytes=len(blob)))
