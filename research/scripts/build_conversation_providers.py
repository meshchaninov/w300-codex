"""Freeze verified resident images and build code-only RAM provisioners.

No devices or network. Each provider has a content-specific environment key.
Published code never stores pointers into the replaceable provisioner module.
"""
import json,struct
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/conversation-providers'
CONFIG={
 'hf':('bt-hf-interlock-offline','worker.elf',224,'worker_sha256',
       {'PROBE':'bt_hf_owner_probe','BIND':'bt_hf_owner_bind_audio','AUDIO':'bt_hf_owner_audio',
        'CANCEL':'bt_hf_owner_cancel','PREPARE':'bt_sco_guard_prepare'}),
 'dsp':('dsp-bridge-session-offline','session.elf',220,'library_sha256',
        {'CREATE':'dsp_session_create','REQUEST':'dsp_session_request'}),
 'route':('route-capsule-v2','worker.elf',206,None,
          {'PROBE':'bt_radio_probe','CANCEL':'bt_radio_cancel'}),
 'owner':('conversation-owner-offline','owner.elf',225,'worker_sha256',
          {'CREATE':'conversation_create','REQUEST':'conversation_request'})}
def fnv(data):
 value=2166136261
 for byte in data:value=((value^byte)*16777619)&0xffffffff
 return value
def spec_text(name,prefix,item):
 relocs=','.join(str(x)+'u' for x in item['relocations']) or '0u'
 return (f'static const u32 {prefix}_relocs[]={{'+relocs+'};\n'+
   f'static const ResidentSpec {prefix}_spec={{'+
   f'{item["kind"]}u,{item["image_bytes"]}u,{item["image_fnv"]}u,{len(item["relocations"])}u,'+
   f'{prefix}_relocs,"{item["key"]}"'+'};\n'+
   ''.join(f'#define {name.upper()}_EXPORT_{k} {v}u\n' for k,v in item['exports'].items()))
def build():
 OUT.mkdir(exist_ok=True);manifest={};headers=[]
 for kind,(name,(folder,filename,tag,hashkey,exports)) in enumerate(CONFIG.items(),1):
  directory=ROOT/'build'/folder;verification=json.loads((directory/'verification.json').read_text())
  assert verification['passed'],name
  blob,meta=package(directory/filename,tag,0)
  if hashkey:assert sha(blob)==verification[hashkey],(name,'unverified image')
  else:
   assert sha((directory/'capsule.ram').read_bytes())==verification['launcher_sha256']
   assert sha(blob)==json.loads((directory/'plan.json').read_text())['worker_sha256']
  names=symbols(directory/filename);image=blob[32:32+meta['image_bytes']]
  offsets={k:names[v]|1 for k,v in exports.items()}
  assert all(0<v<len(image) and v&1 for v in offsets.values())
  item=dict(kind=kind,key='cdx_'+name[:2]+'_'+sha(blob)[:8],package_sha256=sha(blob),
    image_bytes=len(image),image_fnv=fnv(image),relocations=meta['relocations'],exports=offsets,
    source_elf=str(directory/filename),source_verification=str(directory/'verification.json'))
  headers.append(spec_text(name,name,item));dest=OUT/name;dest.mkdir(exist_ok=True)
  (dest/'provider_spec.h').write_text(spec_text(name,'provider',item))
  (dest/'provider_image.h').write_text('static const u8 provider_image[]={'+','.join(map(str,image))+'};\n')
  (dest/'image.bin').write_bytes(image)
  objects=[]
  for stem in ('resident_provider','provider_provisioner'):
   obj=dest/(stem+'.o');objects.append(str(obj))
   run('arm-none-eabi-gcc',*FLAGS,'-I',str(dest),'-c',str(ROOT/'native/ram'/(stem+'.c')),'-o',str(obj))
  obj=dest/'cpu.o';objects.append(str(obj))
  run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/cpu.S'),'-o',str(obj))
  elf=dest/'provisioner.elf'
  run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),*objects)
  provisioner,pmeta=package(elf,225+kind,20)
  (dest/'provisioner.ram').write_bytes(provisioner)
  item.update(provisioner_tag=225+kind,provisioner_sha256=sha(provisioner),provisioner_image_bytes=pmeta['image_bytes'])
  manifest[name]=item
 (OUT/'conversation_manifest.h').write_text('\n'.join(headers))
 flags=['-DCODEX_HF_CLOSE_BARRIER','-DCODEX_DSP_PAUSE=10','-DCODEX_ROUTE_PCM_LINE']
 objects=[]
 for stem in ('resident_provider','conversation_exports'):
  obj=OUT/(stem+'.o');objects.append(str(obj))
  run('arm-none-eabi-gcc',*FLAGS,*flags,'-I',str(OUT),'-c',str(ROOT/'native/ram'/(stem+'.c')),'-o',str(obj))
 obj=OUT/'cpu.o';objects.append(str(obj))
 run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/cpu.S'),'-o',str(obj))
 elf=OUT/'exports.elf'
 run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-e','conversation_resolve','-o',str(elf),*objects)
 library,meta=package(elf,230,0) # In-memory test envelope, not a deployable app.
 report=dict(providers=manifest,exports_sha256=sha(library),exports_image_bytes=meta['image_bytes'],
   hardware_tested=False,workers_started=False,full_provider_integration_tested=False)
 (OUT/'manifest.json').write_text(json.dumps(report,indent=2)+'\n')
 return library,symbols(elf),report
if __name__=='__main__':
 _,_,m=build();print({k:v['provisioner_image_bytes'] for k,v in m['providers'].items()})
