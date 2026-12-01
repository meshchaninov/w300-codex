import json,struct,zlib
from unittest.mock import patch
from emulate_ram_loader import Machine,APP,OUT,SCRATCH,sha,ROOT
from ram_loader_host import RamPhone
from ram_voice_host import VoicePhone
from test_ram_loader_host import Adapter

results=[]
def setup():
 m=Machine();m.start();p=RamPhone(Adapter(m));p.identify()
 p.upload(1,(OUT/'voice.ram').read_bytes());p.request(5,1)
 return m,p,VoicePhone(p,1)
def acquired(m):
 m.u.mem_write(SCRATCH,struct.pack('<HH',0x37ac,16));m.call('acquired_event',SCRATCH,APP)
def stopped(m,raw):
 m.files['/usb/audio/codex-usb-input.amr']=raw;m.pending=False
 m.u.mem_write(SCRATCH,struct.pack('<HH',0x37ab,3));m.call('stopped_event',SCRATCH,APP)
def ticks(m,n):
 for _ in range(n):m.tick()
with patch('ram_loader_host.time.sleep',lambda _:None):
 m,p,phone=setup();assert m.visible[-1]=='Starting microphone';acquired(m)
 assert m.visible[-1]=='Speak now (8 sec)';ticks(m,320);assert m.pending
 raw=b'#!AMR\n'+(b'\x3c'+bytes(range(31)))*400
 stopped(m,raw);ticks(m,40)
 state=phone.state();assert state['state']==2
 data,meta=phone.download(state);assert data==raw and meta['duration_seconds']==8
 reply=bytes(range(256))*3
 phone.upload(state,reply,1000);ticks(m,1)
 assert m.playing and m.visible[-1]=='Codex speaking'
 ticks(m,70);assert not m.playing and m.session and m.volume==25 and m.controller==0
 acquired(m);p.request(6,1);assert m.pending
 p.serial.m.at('2,1,208,0,0',False)
 stopped(m,raw);assert p.state()['mode']==1 and not m.rec and not m.session
 m.close();results.append('full_record_download_reply_playback_next_turn_and_async_stop')
 m,p,phone=setup();p.request(6,1);assert p.state()['mode']==3
 acquired(m);assert p.state()['mode']==1 and not m.rec and not m.session
 m.close();results.append('stop_during_acquisition_waits_for_callback')
 m,p,phone=setup();acquired(m);ticks(m,320);stopped(m,raw);ticks(m,40)
 phone.message(2,1,0,48,b'a'*48)
 assert len(m.fds)==1
 p.stop(1);assert not m.fds
 m.close();results.append('partial_reply_file_closed_on_stop')
 m,p,phone=setup();acquired(m);ticks(m,320);stopped(m,raw);ticks(m,40)
 m.fail='short_write'
 try:phone.message(2,1,0,48,b'a'*48)
 except RuntimeError as exc:assert 'stage 4, result 47' in str(exc)
 else:raise AssertionError('Short write accepted')
 assert not m.fds and not m.playing
 p.stop(1);m.close();results.append('short_reply_write_is_reported_and_file_closed')
 m,p,phone=setup();acquired(m);m.call('end_key',APP,0x108000);assert m.pending
 stopped(m,raw);m.call('on_close',APP)
 assert not m.rec and not m.session and not m.playing and not m.timers
 results.append('Back_during_recording_drains_before_closing')
report={'passed':True,'cases':results,'resident_sha256':sha((OUT/'RamLoader.bin').read_bytes()),'module_sha256':sha((OUT/'voice.ram').read_bytes()),'host_sha256':sha((ROOT/'scripts/ram_voice_host.py').read_bytes()),'hardware_verified':False}
(OUT/'voice-tests.json').write_text(json.dumps(report,indent=2)+'\n');print(report)
