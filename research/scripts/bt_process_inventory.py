"""Fixed RAM process-global inventory; no native OS/radio calls or writes."""
import argparse,json,struct
from datetime import datetime,timezone
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/bt-process-inventory'
ADDRESSES=(0x4c0ba03c,0x4c0ba014,0x4c03a0f8,0x4c04e47c,0x4c0b8218,0x4c0b821c,0x4c0ab360,0x4c04b580)
def build():
    from test_bt_native import NativeMachine,DATA,P
    from unicorn import UC_HOOK_MEM_WRITE
    from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_PC,UC_ARM_REG_LR
    OUT.mkdir(exist_ok=True);obj=OUT/'inventory.o';elf=OUT/'inventory.elf'
    run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram/bt_process_inventory.c'),'-o',str(obj))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),str(obj))
    blob,meta=package(elf,128,96)
    class Machine(NativeMachine):
        def hook(self,u,address,size,data):
            if address==0x120000:u.reg_write(UC_ARM_REG_R0,0);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
            return super().hook(u,address,size,data)
    m=Machine(blob,symbols(elf));u=m.u;u.mem_map(0x120000,4096)
    for page in sorted(set(a&~4095 for a in ADDRESSES)-{0x4c0ba000}):u.mem_map(page,4096)
    for i,a in enumerate(ADDRESSES):u.mem_write(a,P(100+i))
    u.mem_map(0x4c0b6000,4096);u.mem_map(0x4c100000,8192)
    u.mem_write(0x4c0b60c0,P(0x4c100000));u.mem_write(0x4c100000+243*4,P(0x4c101000))
    u.mem_write(0x4c101000,struct.pack('<3H',0x5718,0,1));u.mem_write(0x4c101040,P(0x4c101100));u.mem_write(0x4c101100,b'SyntheticBtOwner\0')
    def check(u,access,a,size,value,data):assert not 0x4c000000<=a<0x4e000000
    u.hook_add(UC_HOOK_MEM_WRITE,check)
    api=DATA+128;state=DATA+256;msg=DATA+1024
    u.mem_write(api,struct.pack('<5I',3,0,0x120001,0,1));u.mem_write(msg,P(1)+bytes(200))
    assert m.call('module_entry',api,state,1,0)==0
    assert m.call('module_entry',api,state,4,msg)==0
    assert m.word(msg+68)==96 and struct.unpack('<8I',u.mem_read(msg+72,32))==tuple(range(100,108))
    assert bytes(u.mem_read(msg+72+48,48))==b'SyntheticBtOwner'.ljust(48,b'\0')
    for op in (1,2):
        u.mem_write(msg,P(1)+bytes([op]))
        assert m.call('module_entry',api,state,4,msg)==0
        assert bytes(u.mem_read(msg+72,96))==bytes(u.mem_read(0x4c101000+(op-1)*96,96))
    u.mem_map(0x4c05c000,4096)
    # Null context must reject before following an arbitrary object pointer.
    u.mem_write(msg,P(1)+bytes([3]));assert m.call('module_entry',api,state,4,msg)==-1
    u.mem_write(0x4c05c278,P(0x4c101200))
    context=[0]*11;context[3]=0x4c101300;context[5]=0x4c101304
    u.mem_write(0x4c101200,struct.pack('<11I',*context))
    u.mem_write(0x4c101300,P(0x44500000)+P(0x44500040))
    for op,vt in ((3,0x44500000),(4,0x44500040)):
        expected=struct.pack('<13I',*range(op*100,op*100+13));u.mem_write(vt,expected)
        u.mem_write(msg,P(1)+bytes([op]));assert m.call('module_entry',api,state,4,msg)==0
        assert bytes(u.mem_read(msg+72,96))==struct.pack('<11I',*context)+expected
    u.mem_write(0x4c101300,P(0x80000000))
    u.mem_write(msg,P(1)+bytes([3]));assert m.call('module_entry',api,state,4,msg)==-1
    u.mem_write(0x4c101304,P(0x4c101400));u.mem_write(0x4c101400,P(0x4c101500)+bytes(range(92)))
    u.mem_write(0x4c101500,bytes(range(96)))
    for op,ptr in ((5,0x4c101400),(6,0x4c101500)):
        u.mem_write(msg,P(1)+bytes([op]));assert m.call('module_entry',api,state,4,msg)==0
        assert bytes(u.mem_read(msg+72,96))==bytes(u.mem_read(ptr,96))
    u.mem_write(0x4c101304,P(3));u.mem_write(msg,P(1)+bytes([5]))
    assert m.call('module_entry',api,state,4,msg)==-1
    assert not m.sent
    (OUT/'inventory.ram').write_bytes(blob)
    (OUT/'verification.json').write_text(json.dumps(dict(passed=True,sha256=sha(blob),no_firmware_global_writes=True,**meta),indent=2)+'\n')
    print('Fixed read-only process inventory ARM check passed')
def live(port):
    from ram_loader_host import RamSerial,RamPhone,validate_package
    from bt_capsule_host import VOICE_SHA
    blob=(OUT/'inventory.ram').read_bytes();v=json.loads((OUT/'verification.json').read_text());assert v['passed'] and v['sha256']==sha(blob);validate_package(blob)
    voice=(ROOT/'build/ram-loader/voice.ram').read_bytes();assert sha(voice)==VOICE_SHA
    report={'flash_writes':False};ser=RamSerial(port);p=RamPhone(ser);installed=False
    try:
        p.identify();s=p.state();assert s and s['open'] and s['mode'] in (0,1)
        sid=s['sid'];p.upload(sid,blob);installed=True;assert p.request(5,sid)==128
        assert p.request(8,sid,1,*([0]*32))==96
        r=p.command(9,sid,p.last_sequence);assert r.startswith('+ERAM:D,')
        raw=bytes.fromhex(r.split(',')[1]);assert len(raw)==96
        report['globals']={hex(a):v for a,v in zip(ADDRESSES,struct.unpack('<8I',raw[:32]))}
        pid,pcb,name,valid=struct.unpack('<4I',raw[32:48]);report['process']={'pid':pid,'pcb':hex(pcb),'name_pointer':hex(name),'identity_valid':bool(valid),'name':raw[48:].split(b'\0')[0].decode('ascii')}
        if valid:
            blocks=[]
            for op in (1,2):
                assert p.request(8,sid,1,op<<8,*([0]*31))==96
                r=p.command(9,sid,p.last_sequence);assert r.startswith('+ERAM:D,')
                block=bytes.fromhex(r.split(',')[1]);assert len(block)==96;blocks.append(block)
            report['pcb_hex']=b''.join(blocks).hex()
            for op in (3,4,5,6):
                count=p.request(8,sid,1,op<<8,*([0]*31))
                if count!=96:report['application_view_'+str(op)]={'error':count};continue
                r=p.command(9,sid,p.last_sequence);assert r.startswith('+ERAM:D,')
                rawview=bytes.fromhex(r.split(',')[1]);assert len(rawview)==96
                report['application_view_'+str(op)]=({'context':[hex(v) for v in struct.unpack('<11I',rawview[:44])],'vtable':[hex(v) for v in struct.unpack('<13I',rawview[44:])]} if op<5 else {'words':[hex(v) for v in struct.unpack('<24I',rawview)]})
        print(json.dumps({k:v for k,v in report.items() if k!='pcb_hex'},indent=2))
    finally:
        try:
            if installed:
                current=p.state()
                if current and current['sid']==sid and current['open'] and current['tag']==128:
                    p.upload(sid,voice);report['voice_restored_without_start']=True;report['final_state']=p.state()
        finally:
            ser.close();(ROOT/'reports'/('bt-process-inventory-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.json')).write_text(json.dumps(report,indent=2)+'\n')
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port');a=ap.parse_args()
    if a.port:live(a.port)
    else:build()
