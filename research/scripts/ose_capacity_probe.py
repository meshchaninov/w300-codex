"""Kernel table inventory without creating another resident OSE process."""
import argparse,json,struct
from datetime import datetime,timezone
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/ose-capacity'
def build():
 from test_bt_native import NativeMachine,DATA,P
 from unicorn import UC_HOOK_MEM_WRITE
 from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_PC,UC_ARM_REG_LR
 OUT.mkdir(exist_ok=True);obj=OUT/'inventory.o';elf=OUT/'inventory.elf'
 run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram/ose_capacity.c'),'-o',str(obj))
 run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),str(obj))
 blob,meta=package(elf,151,4)
 class Machine(NativeMachine):
  def hook(self,u,address,size,data):
   if address==0x120000:u.reg_write(UC_ARM_REG_R0,0);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
   return super().hook(u,address,size,data)
 m=Machine(blob,symbols(elf));u=m.u;u.mem_map(0x120000,4096);u.mem_map(0x4c0b6000,4096);u.mem_map(0x4c023000,4096);u.mem_map(0x4c100000,8192)
 table,pcb=0x4c100000,0x4c101000
 u.mem_write(0x4c0b60bc,struct.pack('<H',300));u.mem_write(0x4c0b60c4,P(512));u.mem_write(0x4c0b60c0,P(table));u.mem_write(table+299*4,P(pcb))
 u.mem_write(pcb,struct.pack('<3H',0x5718,299,1));u.mem_write(pcb+64,P(pcb+128));u.mem_write(pcb+128,b'CodexSynthetic\0')
 u.mem_write(table+5*4,P(3))
 def no_writes(u,access,a,size,value,data):assert not 0x4c000000<=a<0x4e000000
 u.hook_add(UC_HOOK_MEM_WRITE,no_writes)
 api,state,msg=DATA+128,DATA+256,DATA+1024
 u.mem_write(api,struct.pack('<5I',3,0,0x120001,0,1));u.mem_write(msg,P(1)+bytes(200))
 assert m.call('module_entry',api,state,1,0)==0
 assert m.call('module_entry',api,state,4,msg)==0
 assert struct.unpack('<14I',u.mem_read(msg+72,56))==(300,1,299,1,299,0,298,1,table,65835,0,512,0,0)
 cases=1
 for limit in (0,4097):
  u.mem_write(0x4c0b60bc,struct.pack('<H',limit));assert m.call('module_entry',api,state,4,msg)==-1;cases+=1
 u.mem_write(0x4c0b60bc,struct.pack('<H',300));u.mem_write(0x4c0b60c0,P(3));assert m.call('module_entry',api,state,4,msg)==-1;cases+=1
 u.mem_write(0x4c0b60c0,P(table));u.mem_write(pcb,struct.pack('<3H',0x5718,298,1));assert m.call('module_entry',api,state,4,msg)==0
 assert m.word(msg+76)==0 and m.word(msg+92)==1;cases+=1
 for maximum in (299,4097):
  u.mem_write(0x4c0b60c4,P(maximum));assert m.call('module_entry',api,state,4,msg)==-1;cases+=1
 u.mem_write(0x4c0b60c4,P(300));u.mem_write(0x4c0b6100,P(pcb))
 assert m.call('module_entry',api,state,4,msg)==0
 assert m.word(msg+72+11*4)==300 and m.word(msg+72+12*4)==pcb;cases+=1
 assert not m.sent
 (OUT/'inventory.ram').write_bytes(blob);(OUT/'verification.json').write_text(json.dumps({'passed':True,'cases':cases,'sha256':sha(blob),'hardware_executed':False,'kernel_writes':False,**meta},indent=2)+'\n')
 print(cases,'read-only capacity cases passed')
def live(port):
 from ram_loader_host import RamPhone,RamSerial,validate_package
 from bt_capsule_host import VOICE_SHA
 blob=(OUT/'inventory.ram').read_bytes();v=json.loads((OUT/'verification.json').read_text());voice=(ROOT/'build/ram-loader/voice.ram').read_bytes()
 assert v['passed'] and v['sha256']==sha(blob) and sha(voice)==VOICE_SHA;validate_package(blob)
 report={'status':'started','new_processes_created':False,'flash_writes':False};ser=None
 path=ROOT/'reports'/('ose-capacity-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
 try:
  ser=RamSerial(port);p=RamPhone(ser);p.identify();s=p.state();report['initial']=s
  if not s or not s['open'] or s['mode'] not in (0,1):raise RuntimeError('Open idle RAM screen required')
  sid=s['sid'];p.upload(sid,blob);assert p.request(5,sid)==151
  assert p.request(8,sid,1,*([0]*32))==56;r=p.command(9,sid,p.last_sequence);assert r.startswith('+ERAM:D,')
  b=bytes.fromhex(r.split(',')[1]);assert len(b)==56
  report['result']=dict(zip(('allocated_extent','process_records','highest_index','codex_records','highest_codex_index','other_records','null_entries','invalid_pointers','table','first_codex_PID','DSP_manager_byte','configured_maximum','reusable_record_head','reserved'),struct.unpack('<14I',b)))
  p.upload(sid,voice);report['final']=p.state();report['voice_restored_without_start']=True;report['status']='completed';print(report['result'])
 except BaseException as exc:
  report.update(status='failed',error=str(exc));raise
 finally:
  if ser:ser.close()
  report['USB_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print('Report:',path)
if __name__=='__main__':
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port');a=ap.parse_args()
 if a.port:live(a.port)
 else:build()
