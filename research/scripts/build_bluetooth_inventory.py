"""Build the read-only Bluetooth inventory module; no device access."""
from build_ram_loader import ROOT, OUT, FLAGS, run, package

if __name__ == '__main__':
    stem='bluetooth-inventory'
    run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram/bluetooth_inventory.c'),'-o',str(OUT/(stem+'.o')))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(OUT/(stem+'.elf')),str(OUT/(stem+'.o')))
    data,meta=package(OUT/(stem+'.elf'),102,4)
    (OUT/(stem+'.ram')).write_bytes(data)
    print(meta)
