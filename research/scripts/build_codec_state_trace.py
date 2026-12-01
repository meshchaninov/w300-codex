"""Isolated tag186 voice tracing build; original voice module remains untouched."""
import json
from build_ram_loader import ROOT,FLAGS,run,package,sha
OUT=ROOT/'build/codec-state-trace-v1'
def build():
    OUT.mkdir(exist_ok=True)
    for name in ('voice','codec_state_trace'):
        obj=OUT/(name+'.o');elf=OUT/(name+'.elf')
        run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram'/(name+'.c')),'-o',str(obj))
        run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),str(obj))
        blob,meta=package(elf,100 if name=='voice' else 186,4096)
        if name=='voice':
            assert sha(blob)=='cadc1e759eebc828d53d79f1c0c78e515f8de6cd01321489d1c73cfe1637d797','Voice source no longer matches proven v2'
        else:
            (OUT/'trace.ram').write_bytes(blob)
            report={**meta,'package_bytes':len(blob),'sha256':sha(blob),'hardware_verified':False,
                'audio_route_writes':False,'SCO_enabled':False}
            (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n')
            print(report)
    return report
if __name__=='__main__':build()
