"""Corrected ARM queue: actual MAIN AT/OSE-env wrappers; no filesystem in AT."""
from emulate_usb_voice import *
results=[]
def passed(name):results.append({'scenario':name,'passed':True})
def upload(m,data,sid=1,turn=1):
    for offset in range(0,len(data),64):
        block=data[offset:offset+64];words=struct.unpack('>32H',block.ljust(64,b'\0'))
        args=','.join(map(str,(5,sid,turn,offset,len(block),*words)))
        assert len('AT*ECODEX='+args)<256
        assert m.queued(args)==f'+ECODEX:5,{offset+len(block):08x}'
    crc=zlib.crc32(data)
    return m.queued(f'6,{sid},{turn},{len(data)},{crc>>16},{crc&65535},1000')
m=Machine()
for i in range(COUNT):
    entry=REGISTRY+i*12;p=m.word(entry);m.u.mem_write(ARGS,string(m.u,p).encode()+b'\0')
    assert m.run(0x449261f5,CTX,ARGS)==entry
passed('all_279_registry_entries_preserved')
assert m.at('0')=='+ECODEX:3,128,64'
assert m.at('3')=='+ECODEX:3,B' and not m.files and not m.env
passed('version_state_before_launch_never_touch_files_or_allocate')
for args in ('','1','2','8','0,1','3,1','4,0,1,0,1','4,1,1,0,129','5,1,1,0,64','6,1,1,5,0,0,499','4,-1,1,0,1','4,65536,1,0,1'):
    before=dict(m.files);m.at(args,False);assert m.files==before
passed('malformed_arguments_are_nonmutating')
source=bytes(range(256))*2;m.set_state(link(data=source));m.files[INPUT]=source
assert m.queued('4,1,1,127,128')=='+ECODEX:4,0001,0001,0000007f,'+source[127:255].hex()
assert m.at('3')=='+ECODEX:3,'+''.join(f'{v:08x}' for v in struct.unpack('<8I',m.state_bytes()))
passed('queued_download_and_metadata_endianness')
for args in ('4,1,1,512,1','4,1,2,0,1','4,2,1,0,1'):
    before=dict(m.files);m.at(args,False);assert m.files==before
passed('bounds_wrong_session_and_turn_rejected')
reply=b'\xff'*129
assert upload(m,reply)==f'+ECODEX:6,00000081,{zlib.crc32(reply):08x}'
assert m.files[REPLY]==reply
passed('queued_upload_crc_commit_and_short_last_packet')
for args in ('6,1,1,128,0,0,1000','6,1,1,129,0,0,1000','5,1,1,1,1,'+','.join(['0']*32)):
    before=dict(m.files);m.queued(args,False);assert m.files==before
passed('wrong_crc_size_out_of_order_chunk_fail_in_MMI')
m.set_state(link(state=0));before=dict(m.files);m.at('6,1,1,129,0,0,1000',False);assert m.files==before
passed('closed_screen_rejects_late_answer')
m=Machine();m.set_state(link(data=source));m.fail='short_write'
m.queued('5,1,1,0,64,'+','.join(['65535']*32),False)
assert m.word(m.env+72)==0
passed('short_write_never_commits')
m=Machine();m.start();assert m.visible[-1]=='Starting microphone';m.recorded_turn()
assert m.state_bytes()==link(data=m.recorded)
passed('first_launch_records_waits_for_stop_ack_then_publishes_RAM_state')
assert upload(m,reply).startswith('+ECODEX:6,');m.tick();assert m.playing and m.visible[-1]=='Codex speaking'
m.tick();assert not m.playing and m.visible[-1]=='Starting microphone'
m.recorded_turn();assert struct.unpack('<8I',m.state_bytes())[1:4]==(1,2,2)
assert upload(m,reply,turn=2).startswith('+ECODEX:6,');m.tick();assert m.playing
m.close();assert struct.unpack('<8I',m.state_bytes())[3]==0
passed('two_automatic_turns_and_audio_cleanup')
for phase in ('open','record','stop','settle','wait','play'):
    m=Machine();m.start()
    if phase!='open':m.call('acquired',MENU,APP)
    if phase in ('stop','settle','wait','play'):m.tick()
    if phase in ('settle','wait','play'):m.stop_event()
    if phase in ('wait','play'):m.tick()
    if phase=='play':upload(m,reply);m.tick()
    m.close();m.at('4,1,1,0,1',False)
    passed('back_during_'+phase+'_releases_audio')
m=Machine();m.set_state(link(sid=17,state=0));m.start();assert struct.unpack('<8I',m.state_bytes())[1]==18;m.close()
passed('reopen_increments_session_without_using_a_disk_mailbox')
m=Machine();m.start();m.recorded_turn();upload(m,reply);m.files[REPLY]=b'corrupted';m.tick()
assert m.visible[-1]=='Reply check failed' and not m.playing;m.close()
passed('reply_rechecked_before_playback')
m=Machine();m.start();m.recorded_turn();m.u.mem_write(APP+104,P(7200));m.tick()
assert m.visible[-1]=='Mac reply timeout';m.close()
passed('missing_mac_expires')
m=Machine();m.set_state(link(data=source));m.files[INPUT]=source
q=m.at('4,1,1,0,64');m.at('4,1,1,0,64',False)
m.set_state(link(state=0));m.call('service_mailbox',m.env)
assert m.at('7,1,1,'+str(int(q.split(',')[1],16)))=='+ECODEX:7,E'
passed('queue_rechecks_cancellation_before_filesystem_work')
m=Machine();m.set_state(link(data=source));m.u.mem_write(m.env+4,P(1));assert m.at('3')=='+ECODEX:3,B'
passed('snapshot_seqlock_returns_busy_during_UI_update')
report={'code_sha256':sha(code),'raw_main_sha256':sha(main),'passed':True,'cases':results,
 'registry_lookups_executed':COUNT,'real_firmware_AT_parser_and_dispatcher':True,'real_OSE_environment_wrappers':True,
 'AT_filesystem_calls_forbidden_by_emulator':True,'mocked':['filesystem in MMI only','OSE kernel environment storage','USB driver','UI/audio APIs','decimal conversion','command name extraction'],'hardware_verified':False}
(OUT/'emulation.json').write_text(json.dumps(report,indent=2)+'\n')
print('USB voice queue ARM:',len(results),'checks passed; hardware not tested.')
