"""Offline resident dispatcher candidate; no installable RAM package."""
import json,struct
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/dsp-bridge-session-offline'
def build():
    OUT.mkdir(exist_ok=True);objects=[]
    extra=['-DCODEX_DSP_SPLIT','-DCODEX_DSP_PAUSE=10','-DCODEX_CODEC_WINDOW',
           '-DCODEX_MIC_TAIL','-DCODEX_MIC_INPUT',
           '-I',str(ROOT/'build/dsp-pcm-mic-tail-candidate')]
    for name in ('dsp_bridge_session','dsp_bridge_lease','dsp_port_transaction','dsp_bridge_status'):
        obj=OUT/(name+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,*extra,'-c',str(ROOT/'native/ram'/(name+'.c')),'-o',str(obj))
    entry=OUT/'entry.o';objects.append(str(entry))
    run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/dsp_bridge_session_entry.S'),'-o',str(entry))
    elf=OUT/'session.elf'
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),
        '-e','dsp_session_create','-o',str(elf),*objects)
    blob,meta=package(elf,220,0)
    fields=['phase','error','stop_requested','controller_pid','generation','pending','tag','seen',
            'callback_result','ack_ticks','idle_ticks','ignored','lease.phase','audio.pid',
            'audio.busy','audio.active','audio.monitor_dirty','audio.port.uncertain','audio.callback_pid','rearm_pending',
            'defer_ticks','defer_stable','deferrals']
    src=OUT/'offsets.c';obj=OUT/'offsets.o';raw=OUT/'offsets.bin'
    src.write_text('#include <stddef.h>\n#include "dsp_bridge_session.h"\nconst unsigned offsets[]={'+
                   ','.join('offsetof(DspBridgeSession,'+field+')' for field in fields)+',sizeof(DspBridgeSession)};\n')
    run('arm-none-eabi-gcc',*FLAGS,*extra,'-I',str(ROOT/'native/ram'),'-c',str(src),'-o',str(obj))
    run('arm-none-eabi-objcopy','-O','binary','--only-section=.rodata',str(obj),str(raw))
    (OUT/'offsets.json').write_text(json.dumps(dict(zip(fields+['size'],struct.unpack('<'+str(len(fields)+1)+'I',raw.read_bytes()))),indent=2)+'\n')
    (OUT/'plan.json').write_text(json.dumps(dict(offline_only=True,hardware_tested=False,
        close_barrier_integrated=False,image_bytes=meta['image_bytes'],sha256=sha(blob)),indent=2)+'\n')
    return blob,symbols(elf)
if __name__=='__main__':
    blob,_=build();print(dict(offline_only=True,bytes=len(blob)))
