"""Execute resident ARM plus relocated RAM modules with actual MAIN AT parser."""
from emulate_ram_loader import *
import zlib
results=[]
def passed(name):results.append({'scenario':name,'passed':True})
def send(m,raw,crc=None,sid=1):
 c=zlib.crc32(raw) if crc is None else crc;m.queued(f'2,{sid},{len(raw)},{c>>16},{c&65535}')
 for off in range(0,len(raw),64):
  b=raw[off:off+64];words=struct.unpack('>32H',b.ljust(64,b'\0'))
  args=','.join(map(str,(3,sid,off,len(b),*words)));assert len('AT*ECODEX='+args)<256
  assert m.queued(args)==off+len(b)

a=(OUT/'hello-v1.ram').read_bytes();b=(OUT/'hello-v2.ram').read_bytes()
m=Machine()
assert m.at('0')=='+ERAM:3,64,24576' and m.at('1')=='+ERAM:S,B' and not m.env
passed('idle_probe_without_allocation_or_files')
for i in range(COUNT):
 entry=REGISTRY+i*12;p=m.word(entry);m.u.mem_write(ARGS,string(m.u,p).encode()+b'\0');assert m.run(0x449261f5,CTX,ARGS)==entry
passed('all_279_MAIN_registry_entries_still_resolve')
m.start();assert m.visible[-1]=='Waiting for Mac app'
send(m,a);assert m.queued('4,1')==1
assert [n for n,_ in m.cache_calls]==['CACHE_CLEAN','CACHE_DRAIN','CACHE_INVALIDATE','CACHE_DRAIN']
m.queued('5,1');assert m.visible[-1]=='Hello from RAM v1'
for i in range(120):m.tick()
assert m.visible[-1]=='RAM timer works'
passed('relocated_RAM_code_and_API_timer_execute')
m.at('2,1,208,0,0',False)
passed('running_module_cannot_be_overwritten')
m.queued('6,1');send(m,b);assert m.queued('4,1')==2;m.queued('5,1')
assert m.visible[-1]=='Hello from RAM v2';m.close()
passed('v1_to_v2_hot_update_no_flash_or_reboot')
m.start();m.queued('5,2');assert m.visible[-1]=='Hello from RAM v2';m.close()
passed('committed_module_survives_close_and_reopen')
# Every corrupt candidate must preserve the earlier module's callable code.
mutations={
 'bad_magic':(0,0), 'wrong_abi':(4,9),'oversized_image':(8,16388),'invalid_entry':(12,0),
 'too_many_relocations':(16,513),'oversized_state':(20,4097),'zero_tag':(24,0),'reserved_header':(28,1),
 'unaligned_relocation':(len(a)-4,1),'out_of_image_relocation':(len(a)-4,16384),
 'duplicate_relocation':(len(a)-4,struct.unpack_from('<I',a,len(a)-8)[0]),
}
for name,(at,value) in mutations.items():
 m=Machine();m.start();send(m,a);m.queued('4,1')
 raw=bytearray(b);struct.pack_into('<I',raw,at,value);send(m,bytes(raw));m.queued('4,1',4)
 m.queued('6,1');m.queued('5,1');assert m.visible[-1]=='Hello from RAM v1';m.close()
 passed(name+'_rejected_previous_module_kept')
m=Machine();m.start();send(m,a,crc=0);m.queued('4,1',3);assert not m.cache_calls;m.close()
passed('CRC_failure_never_executes_or_flushes')
m=Machine();m.start();m.queued('2,1,208,0,0');m.queued('4,1',1)
args='3,1,64,1,'+','.join(['0']*32);m.queued(args,2);m.close()
passed('incomplete_or_out_of_order_upload_rejected')
m=Machine();m.start();send(m,a)
# Run actual MRS mode probe in unprivileged User mode. No cache instruction reached.
m.u.reg_write(UC_ARM_REG_CPSR,(m.u.reg_read(UC_ARM_REG_CPSR)&~31)|16)
m.queued('4,1',5);assert not m.cache_calls;m.close()
passed('unprivileged_context_fails_closed_before_cache_operations')
for address in (0x200000,0x200014,0x200080):
 m=Machine();m.shared_address=address;m.start();send(m,b);m.queued('4,1');m.queued('5,1');assert m.visible[-1]=='Hello from RAM v2';m.close()
passed('module_relocations_execute_at_three_different_heap_addresses')
m=Machine();m.start();m.at('2,2,208,0,0',False)
q=m.at('2,1,208,0,0');m.at('2,1,208,0,0',False);m.close()
m.call('service',APP);assert m.at('7,1,'+str(int(q.split(',')[1],16))).startswith('+ERAM:R,00000001,')
passed('stale_session_and_close_before_queue_service_rejected')
m=Machine();m.owner=0xffffffff
assert m.at('1')=='+ERAM:S,B';m.start()
assert m.visible[-1]=='RAM allocation failed' and not m.env
m.close();passed('invalid_OSE_block_rejected_before_environment_access')
m=Machine();m.set_env_ok=False;m.start()
assert m.visible[-1]=='RAM allocation failed' and 'FREE' in m.calls and not m.env
m.close();passed('failed_environment_registration_frees_unpublished_allocation')
m=Machine();m.env=0xffffffff
assert m.at('1')=='+ERAM:S,B'
passed('invalid_environment_sentinel_never_dereferenced')
report={'passed':True,'code_sha256':sha(code),'cases':results,'registry_lookups_executed':279,
 'actual_RAM_machine_code_executed':True,'real_MAIN_AT_parser_and_OSE_wrappers':True,
 'mocked':['kernel environment/heap','UI/timer','cache maintenance hardware','USB driver','decimal conversion','command-name extraction'],
 'hardware_verified':False}
(OUT/'emulation.json').write_text(json.dumps(report,indent=2)+'\n')
print('RAM loader:',len(results),'compiled-code scenarios passed.')
