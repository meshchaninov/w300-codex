"""Validate original-byte PCM stop/start paths and native ARM packet ABI.

DSP instructions are statically checked, not executed. This identifies the
next pause/resume experiment; it does not assert IRQ quiescence on hardware.
"""
import hashlib,json,struct,subprocess
from pathlib import Path
from analyze_dsp_port_commands import execute,BASE,SHA
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/dsp-images'
def main():
 raw=(ROOT/'build/main.raw').read_bytes();assert hashlib.sha256(raw).hexdigest()==SHA
 image=(OUT/'443e66cc.bin').read_bytes();valid=(OUT/'443e66cc.valid').read_bytes()
 code=bytearray(image);code[::2],code[1::2]=code[1::2],code[::2]
 checks=[]
 def check(address,expected,meaning):
  data=bytes.fromhex(expected);assert all(valid[address:address+len(data)])
  assert code[address:address+len(data)]==data,hex(address)
  checks.append({'byte_address':hex(address),'bytes':expected,'meaning':meaning})
 # Mixer opcode dispatch and zero-port branches.
 check(0x13976,'760902b8','compare source-connect opcode0902')
 check(0x13981,'760904b8','compare sink-connect opcode0904')
 check(0x13cf7,'6c013885','source zero-port branch calls disconnect')
 check(0x13cc3,'6c0137c8','sink zero-port branch calls disconnect')
 check(0x1389a,'76070258','source disconnect creates internal0702')
 check(0x137ea,'76070458','sink disconnect creates internal0704')
 check(0x13929,'76070158','source connect creates internal0701')
 check(0x1386e,'76070358','sink connect creates internal0703')
 # Internal stop execution is separate from the external mixer response.
 check(0x6ba,'6c016f806c016d08','0702 stops source then checks all enable flags')
 check(0x68a,'6c016fab6c016d08','0704/index0 stops sink then checks all flags')
 check(0x846,'6c016f0c','0701 starts source')
 check(0x824,'6c016f46','0703 starts sink')
 # TI SPRU374G BNOT encoding is EC AAAA-AAAI FSSS-011x, not BCLR001x.
 for a,encoding,bit in ((0x16f8c,'ec10a6',8),(0x16f91,'ec00a6',0),
                        (0x16fb7,'ec16a6',11),(0x16fbc,'ec06a6',3)):
  check(a,encoding,'BNOT/toggle bit%d; not idempotent clear'%bit)
  b=bytes.fromhex(encoding);assert b[0]==0xec and (b[2]&0xe)==6 and b[1]>>1==bit
 check(0x16f9b,'e63100002e44','source stop clears localRX software flag')
 check(0x16fa3,'e63100002e42','source stop clears BTRX software flag')
 check(0x16fc6,'e63100002e45','sink stop clears localTX software flag')
 check(0x16fce,'e63100002e43','sink stop clears BTTX software flag')
 for a,w in ((0x16d08,0x2e42),(0x16d10,0x2e44),(0x16d18,0x2e43),(0x16d20,0x2e45)):
  check(a,'a93100'+format(w,'04x'),'test enable flag before global disable')
 check(0x16d27,'764000b8a961997dfffe09c0619a4804','all flags0: clear IO4000 bit0 and return')
 check(0x15926,'764005b8e661009a764006b8e661009a','config reset zeros interrupt masks4005/4006')
 check(0x159eb,'764000b8a931002e2d7dfffe09c0619a','config apply clears global enable independently of recipe bit0')
 packets=[]
 for kind,opcode in ((0,0x902),(1,0x904)):
  for enable in (0,1):
   row=execute(raw,0x449006cc,(kind,0,enable))
   assert row=={'result':0,'packets':[struct.pack('<3H',opcode,0,enable).hex()],'freed':[0x106000],'wait_ms':[500]}
   packets.append({'kind':kind,'slot':0,'enable':enable,**row})
 paths=[('pcm-disable-all',0x16d08,0x2e),('pcm-stop-start',0x16f0c,0xca),
        ('pcm-mixer-disconnect',0x137c8,0x177),('pcm-task-controls',0x683,0x47)]
 for name,a,n in paths:
  result=subprocess.run([str(OUT/'c55-disasm'),str(OUT/'443e66cc.bin'),hex(a),str(n),'1','1'],check=True,capture_output=True,text=True)
  (OUT/(name+'.c55x.txt')).write_text(result.stdout)
 report={'MAIN_sha256':SHA,'DSP_image_sha256':hashlib.sha256(image).hexdigest(),
  'hardware_executed':False,'DSP_instructions_executed':False,'original_ARM_packet_wrappers_executed':True,
  'static_checks':checks,'slot0_packets':packets,
  'primary_instruction_reference':{'url':'https://www.ti.com/lit/ug/spru374g/spru374g.pdf','section':'5-108 BNOT; 5-100 BCLR'},
  'stop_non_idempotent':True,'external_ACK_is_not_proof_of_internal_PCM_stop':True,
  'AUC_ownership_must_remain_open':True,
  'candidate_preconditions':['Only own quiet localAUC path; count1, local source/sink slots0, BTroute0',
    'Exact base-image and local8k configuration; RX/TX software flags initially1',
    'Serialized native AUC process, no active recorder/player or competing caller'],
  'candidate_sequence':['0902 slot0 port0 once; verify localRX flag0',
    '0904 slot0 port0 once; verify all four channel flags0',
    'Read code plus repeated counters while AUC ownership stays open',
    '0902 slot0 port1 once, then0904 slot0 port1 once; verify local flags1/1',
    'Close only after restoration; do not retry any ambiguous command'],
  'unresolved':['Live stopped PCM clock/IRQ state and DSP-window availability',
    'Late-response and partial-stop recovery before enabling hardware pause probe',
    'Restoration of mixer/buffer ownership on reconnect',
    'No executable bridge patch or useful duplex SCO audio implemented']}
 (ROOT/'research/w300-dsp-pcm-quiescence.json').write_text(json.dumps(report,indent=2)+'\n')
 print('%d original-byte checks and4 native slot0 stop/start packet cases passed; no handset changes'%len(checks))
if __name__=='__main__':main()
