"""Upload a bounded native RAM module through the resident W300 USB host. No flash/OBEX."""
import argparse,datetime,json,os,re,struct,time,zlib
from pathlib import Path
from at_channel_probe import Serial,sony_ports
from build_ram_loader import ROOT,OUT,sha

class ResidentError(RuntimeError):
 def __init__(self,code,operation,value,message):
  super().__init__(message);self.code=code;self.operation=operation;self.value=value

def validate_package(data):
 if not 32<=len(data)<=24576:raise ValueError('RAM package size outside limits')
 magic,abi,size,entry,n,state,tag,reserved=struct.unpack_from('<8I',data)
 if magic!=0x314d4152 or abi!=1 or not 4<=size<=16384 or size%4 or not entry&1 or entry>=size or n>512 or state>4096 or not tag or reserved or len(data)!=32+size+4*n:raise ValueError('Invalid RAM package header')
 reloc=list(struct.unpack_from('<'+'I'*n,data,32+size))
 if reloc!=sorted(set(reloc)):raise ValueError('Relocations must be sorted and unique')
 for off in reloc:
  if off%4 or off>size-4 or struct.unpack_from('<I',data,32+off)[0]>=size:raise ValueError('Invalid internal relocation')
 return {'bytes':len(data),'image_bytes':size,'entry_offset':entry,'relocations':n,'state_bytes':state,'tag':tag,'sha256':sha(data),'crc32':zlib.crc32(data)}

def allowed(command):
 if command in ('AT','AT+CGMI','AT+CGMR'):return True
 if len(command)>=256 or not re.fullmatch(r'AT\*ECODEX=[0-9](?:,[0-9]{1,5})*',command):return False
 a=list(map(int,command.split('=')[1].split(',')))
 if a[0] in (0,1):return len(a)==1
 if len(a)<2 or not 1<=a[1]<=65535:return False
 if a[0]==2:return len(a)==5 and 32<=a[2]<=24576 and all(n<=65535 for n in a[3:])
 if a[0]==3:return len(a)==36 and 0<=a[2]<24576 and 1<=a[3]<=64 and a[2]+a[3]<=24576 and all(n<=65535 for n in a[4:])
 if a[0]==8:return len(a)==35 and 1<=a[2]<=64 and all(n<=65535 for n in a[3:])
 if a[0] in (7,9):return len(a)==3 and 1<=a[2]<=65535
 return len(a)==2

class RamSerial(Serial):
 command_allowed=staticmethod(allowed);transaction_limit=5000
 def __init__(self,port):super().__init__(port);self.deadline=time.monotonic()+600;self.previous=0
 def query(self,command):
  if command.startswith('AT*ECODEX=') and command != 'AT*ECODEX=0' and not getattr(self, 'ram_protocol_verified', False):
   raise RuntimeError('RAM loader v1 hardware test suspended after handset reboot; only version identification is available')
  if time.monotonic()>self.deadline:raise TimeoutError('RAM host session expired')
  time.sleep(max(0,.01-(time.monotonic()-self.previous)))
  try:return super().query(command)
  finally:self.previous=time.monotonic()

class RamPhone:
 def __init__(self,serial):self.serial=serial
 def command(self,*args):
  response=self.serial.query('AT*ECODEX='+','.join(map(str,args)))
  lines=[s.strip() for s in response.splitlines() if s.strip().startswith('+ERAM:')]
  if len(lines)!=1:raise ValueError('Expected one resident-loader response')
  return lines[0]
 def identify(self):
  self.serial.query('AT')
  if 'Sony Ericsson' not in self.serial.query('AT+CGMI'):raise ValueError('Wrong manufacturer')
  v=self.serial.query('AT+CGMR')
  if 'R4EA031' not in v or 'prgCXC1123260_GENERIC_JE' not in v:raise ValueError('Wrong firmware')
  version = self.command(0)
  if version == '+ERAM:1,64,24576':raise ValueError('RAM loader v1 is disabled after hardware reboot; install the corrected resident first')
  local=re.fullmatch(r'\+ERAM:4,64,24576,([0-9a-f]{64})',version)
  self.local_bundle_id=local[1] if local else None
  if version not in ('+ERAM:2,64,24576','+ERAM:3,64,24576') and not local:raise ValueError('Corrected resident RAM host is not installed')
  self.serial.ram_protocol_verified = True
  self.version = int(version.split(':')[1].split(',')[0])
 def state(self):
  response=self.command(1)
  if response=='+ERAM:S,B':return None
  if not re.fullmatch(r'\+ERAM:S,[0-9a-f]{8}(?:,[0-9a-f]{8}){6}',response):raise ValueError('Invalid resident state')
  return dict(zip(('sid','open','mode','tag','received','total','error'),[int(s,16) for s in response.split(',')[1:]]))
 def request(self,op,sid,*args):
  q=self.command(op,sid,*args)
  if not re.fullmatch(r'\+ERAM:Q,[0-9a-f]{8}',q):raise ValueError('Queue did not acknowledge request')
  seq=int(q.split(',')[1],16);self.last_sequence=seq;deadline=time.monotonic()+(20 if op==5 and getattr(self,'version',0)==4 else 8)
  while time.monotonic()<deadline:
   time.sleep(.025);reply=self.command(7,sid,seq)
   if reply=='+ERAM:B':continue
   if not re.fullmatch(r'\+ERAM:R,[0-9a-f]{8},[0-9a-f]{8}',reply):raise ValueError('Invalid queue result')
   result,value=[int(s,16) for s in reply.split(',')[1:]]
   if result:
    errors={1:'Screen/session not ready',2:'Upload offset/size rejected',3:'Package CRC mismatch',4:'Package format or relocation rejected',5:'CPU is unprivileged; cache maintenance refused, module not executed',6:'Module startup failed' if op==5 else 'Module request failed'}
    raise ResidentError(result,op,value,errors.get(result,'Resident error '+str(result)))
   return value
  raise TimeoutError('MMI queue timed out; no retry')
 def stop(self,sid):
  mode=self.request(6,sid);deadline=time.monotonic()+8
  while mode==3:
   if time.monotonic()>deadline:raise TimeoutError('Module cleanup still pending; update refused')
   time.sleep(.1);s=self.state()
   if not s or s['sid']!=sid or not s['open']:raise RuntimeError('Loader screen closed')
   mode=s['mode']
 def upload(self,sid,data):
  meta=validate_package(data);self.stop(sid)
  c=meta['crc32'];self.request(2,sid,len(data),c>>16,c&65535)
  for off in range(0,len(data),64):
   b=data[off:off+64];words=struct.unpack('>32H',b.ljust(64,b'\0'))
   if self.request(3,sid,off,len(b),*words)!=off+len(b):raise ValueError('RAM upload offset mismatch')
  if self.request(4,sid)!=meta['tag']:raise ValueError('Committed module tag mismatch')
  return meta

def main():
 os.umask(0o077)
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--port');p.add_argument('--list-ports',action='store_true')
 p.add_argument('--module',type=Path);p.add_argument('--run',action='store_true');p.add_argument('--stop',action='store_true')
 p.add_argument('--wait',type=int,default=0);a=p.parse_args()
 if a.list_ports:print('\n'.join(sony_ports()));return
 if not a.port or not 0<=a.wait<=300:p.error('Specify Sony AT --port; --wait 0..300')
 data=a.module.read_bytes() if a.module else None
 if data is not None:validate_package(data)
 report={'started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'flash_writes':False,'obex_used':False,'status':'started'}
 path=ROOT/'reports'/('ram-session-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json');serial=None
 try:
  serial=RamSerial(a.port);phone=RamPhone(serial);phone.identify();print('Resident RAM protocol verified.',flush=True)
  s=phone.state();deadline=time.monotonic()+a.wait
  while a.wait and (not s or not s['open']) and time.monotonic()<deadline:
   time.sleep(1);s=phone.state()
  report['initial_state']=s
  if data is not None or a.run or a.stop:
   if not s or not s['open']:raise RuntimeError('Open Codex → USB conversation (resident RAM screen) first')
   sid=s['sid']
   if data is not None:report['module']=phone.upload(sid,data);print('Module uploaded, checked, relocated and committed in RAM.',flush=True)
   elif a.stop:phone.stop(sid)
   if a.run:report['running_tag']=phone.request(5,sid);print('RAM module started, tag:',report['running_tag'],flush=True)
  report['final_state']=phone.state();report['status']='completed';print('State:',report['final_state'],flush=True)
 except BaseException as exc:report.update(status='failed',error=str(exc));raise
 finally:
  try:
   if serial:serial.close()
  finally:report['usb_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print('Report:',path,flush=True)
if __name__=='__main__':main()
