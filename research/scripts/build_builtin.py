"""Build the exact W300 native menu patch offline. Never accesses USB."""
import hashlib
import json
import re
import struct
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from se_mod import preflight
from verify_main import MAIN, blocks, ROOT

BASE = 0x4567c000
TABLE = 0x44572174  # unused Menu_Hook_6_Id record, absent from installed menu
OUT = ROOT/'build/native'
CURRENT_MENU = ROOT/'backups/w300-20261117T164227Z/menu.codex.ml'

def build():
    preflight()
    OUT.mkdir(parents=True, exist_ok=True)
    obj, elf, binary = [OUT/n for n in ('builtin.o','CodexBuiltin.elf','CodexBuiltin.bin')]
    subprocess.run(['arm-none-eabi-as','-o',str(obj),str(ROOT/'native/builtin_hello.S')],check=True)
    subprocess.run(['arm-none-eabi-ld','--build-id=none','-Ttext',hex(BASE),'-e','codex_entry','-o',str(elf),str(obj)],check=True)
    subprocess.run(['arm-none-eabi-objcopy','-O','binary','--only-section=.text',str(elf),str(binary)],check=True)
    symbols = subprocess.check_output(['arm-none-eabi-nm',str(elf)],text=True)
    names = {n:int(a,16) for a,t,n in (line.split() for line in symbols.splitlines())}
    code = binary.read_bytes()
    assert names['codex_entry']==BASE and len(code)<1024
    rs=blocks(MAIN.read_bytes()); raw=b''.join(d for _,d,_ in rs); first=rs[0][0]
    old=raw[TABLE-first:TABLE-first+8]
    assert old==bytes.fromhex('e8fc664455d00d45')
    sp,fn=struct.unpack('<II',old)
    old_id='Menu_Hook_6_Id\0'.encode('utf-16le')
    assert raw[sp-first:sp-first+len(old_id)]==old_id
    new=struct.pack('<II',names['codex_menu_id'],BASE|1)
    current=CURRENT_MENU.read_bytes()
    assert hashlib.sha256(current).hexdigest()=='35a23186eca2e39f5a3b5857bc83eabac7f344b4dd855f933b738f2a331faf40'
    assert b'Menu_Hook_6_Id' not in current and b'CodexNative' not in current
    tree=ET.fromstring(current)
    element=tree.find('.//element[@id="Entertainment"]')
    element.set('id','CodexNative')
    element.remove(element.find('menu'))
    ET.SubElement(element,'link',{'type':'internal'})
    # Preserve the original XML's bytes outside the single replaced element.
    start=current.index(b'        <element id="Entertainment">')
    end=current.index(b'        </element>',start)+len(b'        </element>')
    # Nested closing elements have more indentation, so match at line start.
    m=re.search(rb'^        </element>',current[start:],re.M)
    assert m is not None
    end=start+m.end()
    replacement=(b'        <element id="CodexNative">\r\n'
                 b'          <label type="name"><text>Codex</text></label>\r\n'
                 b'          <icon pos="unselected" source="internal">DESKTOP_ENTERTAINMENT_ICN</icon>\r\n'
                 b'          <icon pos="selected" source="internal">DESKTOP_ENTERTAINMENT_SELECTED_ICN</icon>\r\n'
                 b'          <link type="internal"/>\r\n        </element>')
    menu=current[:start]+replacement+current[end:]
    def semantic(e): return (e.tag,dict(e.attrib),(e.text or '').strip(),[semantic(c) for c in e])
    assert semantic(tree)==semantic(ET.fromstring(menu))
    (OUT/'menu.native.ml').write_bytes(menu)
    patch={'firmware':'W300 R4EA031 GENERIC_JE RED49','method':'built-in native Thumb application',
           'erase_block_size':0x40000,'flash_id':'2019','entry':hex(BASE|1),
           'patches':[{'address':TABLE,'old':old.hex(),'new':new.hex()},
                      {'address':BASE,'old':('ff'*len(code)),'new':code.hex()}],
           'write_order':[0x45640000,0x44540000],
           'code_bytes':len(code),'code_sha256':hashlib.sha256(code).hexdigest(),
           'menu_sha256':hashlib.sha256(menu).hexdigest(),
           'old_menu_sha256':hashlib.sha256(current).hexdigest(),
           'installed':False}
    (OUT/'builtin-plan.json').write_text(json.dumps(patch,indent=2)+'\n')
    print(json.dumps({k:v for k,v in patch.items() if k!='patches'},indent=2))

if __name__=='__main__': build()
