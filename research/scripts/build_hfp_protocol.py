"""Build HFP protocol engine test only, without native Bluetooth registration."""
from build_ram_loader import ROOT,OUT,FLAGS,run,package
if __name__=='__main__':
    objects=[]
    for name in ('hfp_hf','hfp_protocol_test'):
        obj=OUT/(name+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,'-Wno-misleading-indentation','-c',str(ROOT/'native/ram'/(name+'.c')),'-o',str(obj))
    elf=OUT/'hfp-protocol-test.elf'
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),*objects)
    data,meta=package(elf,103,1024)
    (OUT/'hfp-protocol-test.ram').write_bytes(data);print(meta)
