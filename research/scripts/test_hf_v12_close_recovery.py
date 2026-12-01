"""Execute a launcher-only recovery against the exact already-copied v12 worker."""
import importlib.util,json
from build_ram_loader import ROOT,symbols,sha
from test_bt_native import P
out=ROOT/'build/bt-hf-capsule-v12'
spec=importlib.util.spec_from_file_location('old_hf',out/'source/test_bt_hf_capsule.py')
old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
blob=(out/'recover_close.ram').read_bytes()
t=old.Tests('test_publish_and_remove_owned_record')
t.m=old.Machine(blob,symbols(out/'recover_close.elf'),symbols(out/'worker.elf'))
t.listen();m=t.m;t.connection(0)
t.native(P(0x3e8e)+P(0x4340002c)+P(0x12345678)+P(0x220001)+b'abcdef'+bytes([7,33])+bytes(8))
m.command(2);m.pump()
t.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
assert m.command(14)==-1 # ACK and data close still missing.
t.native(P(0x3e93)+P(0x4b400020)+bytes(4))
assert m.command(14)==-1 # ACK alone is not enough.
t.connection(1);assert m.state()[24]==0x220001 and m.state()[6]==1
assert m.event(1)==0 # Reattach does not start another worker.
assert m.command(14)==0;m.pump();assert m.state()[0]==4
m.reply(0x3ec9,tag=0x4340002c)
assert m.state()[6]==0 and m.state()[8]==0 and m.state()[24]==0
assert m.command(14)==-1 and not m.allocations
(out/'recover_close.verification.json').write_text(json.dumps({'passed':True,'sha256':sha(blob),'worker_sha256':sha((out/'worker.payload').read_bytes()),'ACK_alone_refused':True,'DTE_close_required':True,'single_use':True,'hardware_executed':False},indent=2)+'\n')
print('Exact v12 worker: bounded ACK+DTE recovery passed')
