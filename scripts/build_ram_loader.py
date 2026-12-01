"""Offline ARM packaging utilities. No handset access or flash writer."""
import json, struct, subprocess, hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"build/ram-loader"
BASE=0x4567d800
TABLE=0x443c4fc4
MENU_TABLE=0x44572164
def sha(b):return hashlib.sha256(b).hexdigest()
FLAGS=['-Os','-mcpu=arm7tdmi','-mthumb','-mthumb-interwork','-fshort-wchar','-ffreestanding','-fno-builtin','-fno-common','-fno-unwind-tables','-fno-asynchronous-unwind-tables','-fno-jump-tables','-Wall','-Wextra','-Werror','-fstack-usage']
def run(*a):subprocess.run(list(a),check=True)
def symbols(elf):return {n:int(a,16) for a,t,n in (l.split() for l in subprocess.check_output(['arm-none-eabi-nm',str(elf)],text=True).splitlines())}
def package(elf,tag,state_bytes=4):
 """Read only the small ARM ELF32 shape emitted by our pinned link script.
 Absolute internal relocations become checked offset fixups. Resolved PC-relative
 branches/literals remain unchanged. Reject undefined/external relocations."""
 b=elf.read_bytes();assert b[:7]==b'\x7fELF\x01\x01\x01'
 hdr=struct.unpack_from('<HHIIIIIHHHHHH',b,16)
 typ,machine,version,entry,phoff,shoff,flags,ehsz,phsz,phn,shsz,shn,stridx=hdr
 assert (typ,machine,version,shsz)==(2,40,1,40) and shn<64
 sections=[struct.unpack_from('<10I',b,shoff+i*40) for i in range(shn)]
 shstrings=b[sections[stridx][4]:sections[stridx][4]+sections[stridx][5]]
 def section_name(s):return shstrings[s[0]:].split(b'\0',1)[0].decode()
 idx=next(i for i,s in enumerate(sections) if section_name(s)=='.image');image_section=sections[idx]
 assert image_section[3]==0
 image=b[image_section[4]:image_section[4]+image_section[5]]
 assert 0<len(image)<=16384 and len(image)%4==0 and entry&1 and entry<len(image)
 relocs=[];relative=[]
 for s in sections:
  if s[1]!=9:continue
  assert s[7]==idx and s[9]==8
  sym=sections[s[6]];assert sym[1]==2 and sym[9]==16
  for at in range(s[4],s[4]+s[5],8):
   off,info=struct.unpack_from('<II',b,at);kind=info&255;si=info>>8
   assert off<len(image) and si*16<sym[5]
   name,value,size,sinfo,other,shndx=struct.unpack_from('<IIIBBH',b,sym[4]+si*16)
   assert shndx==idx,(kind,hex(off),shndx)
   if kind==2:
    assert off%4==0 and off+4<=len(image) and struct.unpack_from('<I',image,off)[0]<len(image)
    relocs.append(off)
   elif kind in (10,102,103):relative.append({'offset':off,'type':kind})
   else:raise ValueError('Unsupported ARM relocation '+str(kind))
 assert len(relocs)==len(set(relocs)) and len(relocs)<=512
 header=struct.pack('<8I',0x314d4152,1,len(image),entry,len(relocs),state_bytes,tag,0)
 result=header+image+b''.join(struct.pack('<I',a) for a in sorted(relocs))
 return result,{'image_bytes':len(image),'entry':entry,'relocations':sorted(relocs),'relative_relocations':relative,'tag':tag}
