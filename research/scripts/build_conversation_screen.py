"""Build the GUI against independently verified persistent provider exports.

Does not install on the handset. Reopen reuses a completed persistent session.
"""
import json
from build_conversation_providers import build as providers,OUT as PROVIDERS
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/conversation-screen'
def build():
 _,_,manifest=providers();OUT.mkdir(exist_ok=True)
 verified=json.loads((PROVIDERS/'call-verification.json').read_text())
 assert verified['passed']
 hashes={n:p['package_sha256'] for n,p in manifest['providers'].items()}
 assert hashes==verified['provider_packages']
 key='cdx_call_'+sha(json.dumps(hashes,sort_keys=True).encode())[:8]
 (OUT/'conversation_screen_identity.h').write_text('#define CONVERSATION_SESSION_KEY "'+key+'"\n')
 objects=[];flags=['-DCODEX_HF_CLOSE_BARRIER','-DCODEX_DSP_PAUSE=10','-DCODEX_ROUTE_PCM_LINE']
 for stem in ('resident_provider','conversation_exports','conversation_screen'):
  obj=OUT/(stem+'.o');objects.append(str(obj))
  run('arm-none-eabi-gcc',*FLAGS,*flags,'-I',str(PROVIDERS),'-I',str(OUT),'-c',str(ROOT/'native/ram'/(stem+'.c')),'-o',str(obj))
 obj=OUT/'cpu.o';objects.append(str(obj));run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/cpu.S'),'-o',str(obj))
 elf=OUT/'screen.elf';run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),*objects)
 blob,meta=package(elf,231,16);(OUT/'screen.ram').write_bytes(blob)
 report=dict(tag=231,image_bytes=meta['image_bytes'],state_bytes=16,key=key,sha256=sha(blob),
   provider_packages=hashes,single_use_per_boot=False,hardware_executed=False)
 (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n')
 return blob,symbols(elf),report
if __name__=='__main__':print(build()[2])
