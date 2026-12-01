"""Decode stock DSP configuration recipes offline; never accesses the phone.

The pure firmware builder is executed in Unicorn with no hardware mocks.
Recipe numbers and words are evidence, not claims about physical pin routing.
"""
import argparse
import hashlib
import json
import struct
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

ROOT=Path(__file__).resolve().parents[1]
BASE=0x44140000
CONFIG=0x4c04a670
STOP=0x110000
STACK=0x10e000

def recipes():
    raw=(ROOT/'build/main.raw').read_bytes()
    assert hashlib.sha256(raw).hexdigest()=='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
    u.mem_map(BASE,(len(raw)+4095)&~4095);u.mem_write(BASE,raw)
    u.mem_map(0x100000,0x11000);u.mem_map(0x4c04a000,0x1000)
    def guard(u,address,size,data):
        if not 0x449013d8<=address<=0x44901580:
            raise AssertionError('Unexpected code outside pure builder: '+hex(address))
    u.hook_add(UC_HOOK_CODE,guard)
    result=[]
    for mode in range(9):
        u.mem_write(CONFIG,bytes(44))
        u.reg_write(UC_ARM_REG_R0,mode);u.reg_write(UC_ARM_REG_SP,STACK)
        u.reg_write(UC_ARM_REG_LR,STOP|1)
        u.emu_start(0x449013d9,STOP,count=2000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==STACK
        data=bytes(u.mem_read(CONFIG,44))
        result.append({'mode':mode,'hex':data.hex(),'u16':list(struct.unpack('<22H',data)),
                       'sample_rate_field':struct.unpack_from('<H',data,40)[0]})
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trace',type=Path)
    parser.add_argument('--output',type=Path,default=ROOT/'research/w300-auc-config-recipes.json')
    args=parser.parse_args()
    modes=recipes()
    report={'firmware_builder':'0x449013d9','hardware_access':False,
            'recipes':modes,'note':'Only first 42 snapshot bytes are copied into DSP message after opcode; last two are padding.'}
    if args.trace:
        trace=json.loads(args.trace.read_text())
        report['trace']=str(args.trace)
        report['phase_matches']={}
        for phase,row in trace['rows'].items():
            raw=bytes.fromhex(row['DSP_configuration_hex'])
            report['phase_matches'][phase]={
                'stock_modes':[r['mode'] for r in modes if raw[:42]==bytes.fromhex(r['hex'])[:42]],
                'sample_rate_field':struct.unpack_from('<H',raw,40)[0],
                'BT_route_enabled':row['BT_route_enabled'],
                'AUC_open_paths':row['AUC_open_paths'],
                'mixer_state_bytes':list(bytes.fromhex(row['mixer_state_hex']))}
            for key in ('scheduled_ms','session_gain_result','session_gain_db','session_gain_class','AUC_slots_hex'):
                if key in row:report['phase_matches'][phase][key]=row[key]
    out=args.output
    out.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report.get('phase_matches',{'modes':len(modes)}),indent=2))

if __name__=='__main__':main()
