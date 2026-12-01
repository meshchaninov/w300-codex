"""Decode acquired APF cache with the original firmware extractor, offline."""
import argparse,hashlib,json,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
from analyze_codec_pcm_parameters import ROOT,BASE,TABLE,SHA
SOURCE='reports/profile-cache-20261130T174155313670Z.json'

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source',default=SOURCE)
    ap.add_argument('--output',default='research/w300-cached-acoustic-profiles.json')
    args=ap.parse_args()
    raw=(ROOT/'build/main.raw').read_bytes();assert hashlib.sha256(raw).hexdigest()==SHA
    report=json.loads((ROOT/args.source).read_text());assert report['status']=='completed' and report['cache']['stable_two_reads']
    assert not report['cache'].get('names_only'), 'Full APF payload required'
    n=struct.unpack_from('<H',bytes.fromhex(report['cache']['profile_state_hex']),12)[0]
    assert n==3876
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);size=(len(raw)+4095)&~4095
    u.mem_map(BASE,size);u.mem_write(BASE,raw);u.mem_protect(BASE,size,UC_PROT_READ|UC_PROT_EXEC)
    u.mem_map(0x100000,0x20000)
    def hook(u,a,size,data):
        assert (0x448fab48<=a<0x448fabdc or 0x448facc4<=a<0x448fad04),hex(a)
    u.hook_add(UC_HOOK_CODE,hook)
    def call(entry,*args):
        for reg,v in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3),args):u.reg_write(reg,v)
        u.reg_write(UC_ARM_REG_SP,0x11e000);u.reg_write(UC_ARM_REG_LR,0x11f001)
        u.emu_start(entry|1,0x11f000,count=2000)
        assert u.reg_read(UC_ARM_REG_PC)==0x11f000 and u.reg_read(UC_ARM_REG_SP)==0x11e000
        return u.reg_read(UC_ARM_REG_R0)
    profiles=[];checks=0
    for row in report['cache']['slots']:
        data=bytes.fromhex(row['cache_hex']);assert len(data)==4590 and hashlib.sha256(data).hexdigest()==row['sha256']
        payload=data[512:512+n];u.mem_write(0x101000,payload);call(0x448fab48,0x100000,0x101000,n)
        fields=[]
        for index in range(27,80):
            e=struct.unpack_from('<7I',raw,TABLE+28*index-BASE);name=raw[e[1]-BASE:].split(b'\0',1)[0].decode('ascii')
            u.mem_write(0x103000,b'\1\0');u.mem_write(0x103010,b'\xcc\xcc')
            assert call(0x448fab54,0x100000,index,0x103010,0x103000)==1
            value=struct.unpack('<H',u.mem_read(0x103010,2))[0]
            assert value==payload[e[0]>>16]
            fields.append(dict(index=index,name=name,value=value));checks+=1
        profiles.append(dict(name=row['name'],current=row['current'],APF_bytes=n,APF_sha256=hashlib.sha256(payload).hexdigest(),fields=fields))
    result=dict(source=args.source,MAIN_sha256=SHA,hardware_profile_switch=False,extractor='0x448fab55',original_ARM_field_checks=checks,
      profiles=profiles,findings=['Selected cached profile: '+next(p['name'] for p in profiles if p['current']),
        'These are stored APF values, not current hardware register readbacks or proof of active audio ownership.',
        'Native source/sink settings may change after profile loading. Verify the live route separately.'])
    (ROOT/args.output).write_text(json.dumps(result,indent=2)+'\n')
    print(checks,'original ARM field extractions passed')
    for p in profiles:print(p['name'],{f['name']:f['value'] for f in p['fields'] if f['name'] in ['POWER_ON','PCMO_TRISTATE','MIC1_TXGAIN','TXGC','BEARP_INSEL','BEARN_INSEL']})
if __name__=='__main__':main()
