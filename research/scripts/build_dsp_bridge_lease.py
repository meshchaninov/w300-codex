"""Build an OFFLINE library; deliberately no installable RAM package."""
import json
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/dsp-bridge-lease-offline'
def build():
    OUT.mkdir(exist_ok=True)
    extra=['-DCODEX_DSP_SPLIT','-DCODEX_DSP_PAUSE=10','-DCODEX_CODEC_WINDOW',
           '-DCODEX_MIC_TAIL','-DCODEX_MIC_INPUT',
           '-I',str(ROOT/'build/dsp-pcm-mic-tail-candidate')]
    objects=[]
    for name in ('dsp_bridge_lease','dsp_port_transaction'):
        obj=OUT/(name+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,*extra,'-c',str(ROOT/'native/ram'/(name+'.c')),'-o',str(obj))
    elf=OUT/'lease.elf'
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),
        '-e','dsp_lease_start','-o',str(elf),*objects)
    blob,meta=package(elf,219,0)
    (OUT/'plan.json').write_text(json.dumps(dict(offline_only=True,hardware_tested=False,
        missing=['persistent AUC start/stop dispatcher','HFP route close barrier'],
        sha256=sha(blob),image_bytes=meta['image_bytes']),indent=2)+'\n')
    return blob,symbols(elf)
if __name__=='__main__':
    blob,names=build();print(dict(offline_only=True,bytes=len(blob),entries={k:v for k,v in names.items() if k.startswith('dsp_lease_')}))
