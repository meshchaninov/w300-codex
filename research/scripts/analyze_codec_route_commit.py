"""Execute stock route setters AND commit on captured audio states.

Only physical codec writes and the audio notification callback are mocked.
This verifies native control flow, not physical sound or bus success.
"""
import hashlib
import json
import struct
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
from analyze_codec_pcm_parameters import ROOT, BASE, SHA
from analyze_codec_route_api import FIELDS

STATE = 0x4c048797
OWNER = 0x4c0495ca


def main(pcm_line=False,input_report=None,pcm_loop=False):
    fields=FIELDS+((51,'PCMO_TRISTATE',0xc9,4,2,0),) if pcm_line else FIELDS
    if pcm_loop:
        assert pcm_line
        fields=FIELDS+((53,'PCM_LOOP',0xc9,1,0,1),(51,'PCMO_TRISTATE',0xc9,4,2,0))
    raw = (ROOT/'build/main.raw').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == SHA
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    size = (len(raw)+4095)&~4095
    u.mem_map(BASE,size); u.mem_write(BASE,raw); u.mem_protect(BASE,size,UC_PROT_READ|UC_PROT_EXEC)
    u.mem_map(0x100000,0x20000); u.mem_map(0x4c048000,0x3000)
    u.mem_write(0x4c04a748,struct.pack('<I',0x448fc949))
    owner = bytes.fromhex('0100785634120000887766554433')
    u.mem_write(OWNER,owner)
    registers = {}; writes = []; events = []
    def hook(u,a,size,data):
        r = [u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
        if a == 0x44bbbd18:
            reg,mask,value = r
            assert 0xc0 <= reg <= 0xd0 and mask <= 255 and value <= 255
            writes.append(r)
            registers[reg] = (registers.get(reg,0)&~mask)|(value&mask)
        elif a == 0x448fc948:
            events.append(bytes(u.mem_read(r[0],2)).hex())
        elif (0x448faa18<=a<0x448faa34 or 0x448faa90<=a<0x448faaec or
              0x448fad94<=a<0x448fadc0 or 0x448ff6a4<=a<0x449003be or
              0x449004e4<=a<0x44900508 or 0x4490ca04<=a<0x4490ca58 or
              0x44a91690<=a<0x44a916b0 or 0x44a916d8<=a<0x44a91718):
            return
        else:
            raise AssertionError('Unexpected dependency '+hex(a))
        u.reg_write(UC_ARM_REG_R0,0);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    u.hook_add(UC_HOOK_CODE,hook)
    trace = json.loads((ROOT/'reports/codec-state-trace-20261130T173623916319Z.json').read_text())
    active = json.loads((ROOT/'reports/coreaudio-sco-20261130T173911202668Z.json').read_text())['codec_active']
    rows = []
    fixtures=[
        ('idle',trace['control_idle']['software_state_hex'],trace['codec_idle_hex']),
        ('recording',trace['control_recording']['software_state_hex'],trace['codec_recording_hex']),
        ('SCO_AUC_after_MP3',active['software_state_hex'],active['cache_hex']),
    ]
    if input_report:
        fresh=json.loads(input_report.read_text())['codec_active']
        fixtures.append(('SCO_AUC_current',fresh['software_state_hex'],fresh['cache_hex']))
    for name,state_hex,cache_hex in fixtures:
        state = bytes.fromhex(state_hex)
        u.mem_write(STATE,state); events.clear()
        cache = bytes.fromhex(cache_hex)
        registers.clear();registers.update({reg:cache[3*((reg+0x78)&255)+1] for reg in range(0xc0,0xd1)})
        original = [registers[0xc5]>>6&3,registers[0xc5]>>3&7,state[0]>>2,state[1]]
        if pcm_loop:original.append(registers[0xc9]&1)
        if pcm_line:original.append(registers[0xc9]>>2&1)
        baseline = dict(registers)
        cases = []
        for restoring in (False,True):
            for i,(index,label,reg,mask,shift,target) in enumerate(fields):
                value = original[i] if restoring else target
                writes.clear()
                u.mem_write(0x101000,struct.pack('<H',value))
                for r,v in ((UC_ARM_REG_R0,index),(UC_ARM_REG_R1,0x101000),(UC_ARM_REG_R2,1),
                            (UC_ARM_REG_SP,0x11e000),(UC_ARM_REG_LR,0x11f001)):
                    u.reg_write(r,v)
                u.emu_start(0x448faa91,0x11f000,count=10000)
                assert u.reg_read(UC_ARM_REG_PC)==0x11f000 and u.reg_read(UC_ARM_REG_SP)==0x11e000
                assert u.reg_read(UC_ARM_REG_R0)==0
                assert bytes(u.mem_read(OWNER,len(owner)))==owner
                if index in (61,62):
                    desired = bytes(u.mem_read(STATE,2))
                    assert desired[index-61] == value<<shift
                    if state[19] and state[22]:
                        assert registers[0xcc]&15 == desired[0]|desired[1]
                    elif state[19]:
                        assert registers[0xcc]&15 == 0
                    else:
                        assert not writes
                elif index in (51,53):
                    assert writes==[[reg,mask,value<<shift]],writes
                    assert registers[reg]&mask==value<<shift
                cases.append(dict(index=index,restore=restoring,value=value,writes=list(writes),
                                  codec_C0=registers[0xc0],software_MIC1_gain=bytes(u.mem_read(STATE+6,1))[0]))
            if restoring:
                assert registers[0xc5] == baseline[0xc5]
                assert bytes(u.mem_read(STATE,2)) == state[:2]
                assert registers == baseline, (name,baseline,registers)
        assert not events, events
        rows.append(dict(fixture=name,output_active=bool(state[22]),input_active=bool(state[23]),
                         cases=cases,register_model_restored=True,desired_selectors_restored=True))
    count=len(fields)*2*len(rows)
    report = dict(MAIN_sha256=SHA,hardware_executed=False,original_ARM_cases=count,
                  actual_commit_executed=True,actual_power_status_executed=True,
                  physical_bus_mocked=True,notification_owner_preserved=True,rows=rows,
                  limitation='Captured state fixtures and modeled codec bus only; no acoustic or DSP-route proof.')
    name='w300-codec-route-pcm-line-commit.json' if pcm_line else 'w300-codec-route-commit.json'
    if input_report:
        report['additional_fixture']=str(input_report.relative_to(ROOT))
        name='w300-codec-route-current-input-commit.json'
    if pcm_loop:name='w300-codec-route-loop-commit.json'
    (ROOT/'research'/name).write_text(json.dumps(report,indent=2)+'\n')
    print(count,'original setter + real commit cases passed; native owner untouched; modeled registers restored')

if __name__=='__main__':
    import argparse
    from pathlib import Path
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--pcm-line',action='store_true');p.add_argument('--input-report',type=Path);p.add_argument('--pcm-loop',action='store_true')
    a=p.parse_args();main(a.pcm_line,a.input_report.resolve() if a.input_report else None,a.pcm_loop)
