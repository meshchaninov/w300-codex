"""Offline BABE integrity/identity verification; no USB access.

Uses the cumulative hash algorithm and certificate table from seftool.
Version 3 stores only one SHA-1 byte per block: this is an integrity check,
not an independent verification of the Sony RSA signature.
"""
import hashlib
import json
import re
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT/'firmware/original/W300_R4EA031_MAIN_GENERIC_JE_RED49.mbn'
REST = ROOT/'tools/seftool/rest/prgCXC1123260_GENERIC_JE_R4EA031.rest'

def blocks(raw, partial=False):
    if len(raw)<896 or raw[:2]!=b'\xba\xbe':
        raise ValueError('Not a BABE image')
    version=raw[3]
    count=struct.unpack_from('<I',raw,0x2e8)[0]
    if not 1<=count<=4096: raise ValueError('Invalid block count')
    hashsize=20 if version>=4 else 1
    pos=0x480 if version<=2 else 0x380+count*hashsize
    result=[]
    for i in range(count):
        if pos==len(raw) and partial: break
        if pos+8>len(raw): raise ValueError('Missing block header')
        address,size=struct.unpack_from('<II',raw,pos)
        if not size or pos+8+size>len(raw): raise ValueError('Truncated block')
        result.append((address,raw[pos+8:pos+8+size],raw[pos:pos+8+size]))
        pos+=8+size
    if pos!=len(raw): raise ValueError('Trailing data')
    return result

def main():
    raw=MAIN.read_bytes()
    color,platform,_,cid=struct.unpack_from('<IIII',raw,4)
    assert (raw[3],color,platform,cid)==(3,0,0x100000,49)
    records=blocks(raw)
    certtext=(ROOT/'tools/seftool/src/emp/v3/certz.c').read_text()
    match=re.findall(r'\{CHIPID_DB2010,\s*49,\s*RED,\s*\{(.*?)\}\s*\}',certtext,re.S)
    assert len(match)==1
    cert=bytes(int(x,16) for x in re.findall(r'0x([0-9A-Fa-f]+)',match[0]))
    assert len(cert)==488
    h=hashlib.sha1(raw[:0x3c]+cert+raw[0x224:0x300])
    for i,(address,data,record) in enumerate(records):
        h.update(record)
        assert h.digest()[-1]==raw[0x380+i], 'Bad cumulative block hash: '+str(i)
        if i: assert records[i-1][0]+len(records[i-1][1])==address, 'Non-contiguous MAIN'
    content=b''.join(data for _,data,_ in records)
    expected=b'R4EA031     prgCXC1123260_GENERIC_JE'
    assert expected in content, 'Firmware identity string not found'
    restorations=blocks(REST.read_bytes(),partial=True)
    mainmap={address:data for address,data,_ in records}
    for address,data,_ in restorations:
        assert mainmap.get(address)==data, 'REST differs from MAIN'
    report={'file':str(MAIN),'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),
            'babe_version':raw[3],'platform':'DB2010','cid':cid,'color':'RED',
            'firmware_identity':expected.decode(),'block_count':len(records),
            'payload_bytes':len(content),'start_address':hex(records[0][0]),
            'end_address_exclusive':hex(records[-1][0]+len(records[-1][1])),
            'all_declared_blocks_present':True,'cumulative_block_hashes_pass':True,
            'rest_matching_blocks':len(restorations),'rest_matching_bytes':sum(len(d) for _,d,_ in restorations),
            'rsa_signature_independently_verified':False,'flashed_to_phone':False}
    (ROOT/'reports/main-verification.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))

if __name__=='__main__':main()
