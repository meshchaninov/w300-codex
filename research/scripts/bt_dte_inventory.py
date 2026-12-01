"""Build/test read-only DTE protocol inventory; --port performs one live read."""
import argparse,json,struct,hashlib
from datetime import datetime,timezone
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/bt-dte-inventory'
def build():
 OUT.mkdir(exist_ok=True);obj=OUT/'inventory.o';elf=OUT/'inventory.elf'
 run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram/bt_dte_inventory.c'),'-o',str(obj))
 run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),str(obj))
 blob,meta=package(elf,116,228);(OUT/'inventory.ram').write_bytes(blob);return blob,symbols(elf)
def test(blob,names):
 from test_bt_native import NativeMachine,DATA,P
 from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_PC,UC_ARM_REG_LR
 class Machine(NativeMachine):
  def hook(self,u,a,size,data):
   if a==0x120000:u.reg_write(UC_ARM_REG_R0,0);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
   return super().hook(u,a,size,data)
 m=Machine(blob,names);u=m.u
 for a in (0x4c023000,0x4c04e000,0x4c050000,0x120000):u.mem_map(a,4096)
 u.mem_write(DATA+128,struct.pack('<5I',3,0,0x120001,0,1));expected=[]
 for i in range(19):
  ptr=0x4c050000+i*4;pid=0x1234+i;dyn=0
  if i==2:ptr=0;pid=0xffffffff
  if i==3:ptr=0x12345678;pid=0xffffffff
  u.mem_write(0x4c023030+i*4,P(ptr));u.mem_write(0x4c04e434+i*4,P(dyn))
  if i not in (2,3):u.mem_write(ptr,P(pid))
  expected.append([ptr,pid,dyn])
 assert m.call('module_entry',DATA+128,DATA+256,1,0)==0
 rows=[]
 for group in range(3):
  u.mem_write(DATA+1024,P(1)+bytes([group])+bytes(199))
  assert m.call('module_entry',DATA+128,DATA+256,4,DATA+1024)==0
  n=m.word(DATA+1024+68);v=struct.unpack('<'+str(n//4)+'I',u.mem_read(DATA+1024+72,n))
  rows.extend([list(v[i:i+3]) for i in range(0,len(v),3)])
 assert rows==expected
 u.mem_write(DATA+1024,P(1)+b'\3');assert m.call('module_entry',DATA+128,DATA+256,4,DATA+1024)==-1
 assert m.call('module_entry',DATA+128,DATA+256,3,0)==0
 (OUT/'verification.json').write_text(json.dumps({'passed':True,'sha256':sha(blob),'hardware_access':False,
  'checks':['19 slots','invalid/null pointer not dereferenced','3 bounded reply pages','bad page rejected','stop']},indent=2)+'\n')
def live(port):
 from ram_loader_host import RamPhone,RamSerial,validate_package
 from bt_capsule_host import VOICE_SHA
 blob=(OUT/'inventory.ram').read_bytes();v=json.loads((OUT/'verification.json').read_text());assert v['passed'] and v['sha256']==sha(blob)
 voice=(ROOT/'build/ram-loader/voice.ram').read_bytes();assert sha(voice)==VOICE_SHA
 validate_package(blob);report={'status':'started','flash_writes':False,'table_writes':False};serial=None
 path=ROOT/'reports'/('bt-dte-inventory-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
 try:
  serial=RamSerial(port);p=RamPhone(serial);p.identify();s=p.state();report['initial_state']=s
  if not s or not s['open'] or s['mode'] not in (0,1):raise RuntimeError('Idle open screen required')
  sid=s['sid'];p.upload(sid,blob);assert p.request(5,sid)==116;rows=[]
  for group in range(3):
   s=p.state();assert s['sid']==sid and s['open'] and s['tag']==116 and s['mode']==2
   n=p.request(8,sid,1,group<<8,*([0]*31));r=p.command(9,sid,p.last_sequence);assert r.startswith('+ERAM:D,')
   b=bytes.fromhex(r.split(',')[1]);assert len(b)==n==(36 if group==2 else 96)
   for at in range(0,n,12):
    ptr,pid,dyn=struct.unpack_from('<III',b,at);rows.append({'protocol':len(rows)+1,'PID_pointer':hex(ptr),'PID':pid,'dynamic_PID':dyn})
  report['slots']=rows;print(json.dumps(rows),flush=True)
  p.upload(sid,voice);report['final_state']=p.state();report['status']='completed'
 except BaseException as exc:report['error']=str(exc);report['status']='failed';raise
 finally:
  if serial:serial.close()
  report['USB_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print(path,flush=True)
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('--port');args=ap.parse_args()
 if args.port:live(args.port)
 else:blob,names=build();test(blob,names);print('Inventory ARM checks passed')
