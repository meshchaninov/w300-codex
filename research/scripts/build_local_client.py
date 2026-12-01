"""Build v6 recorder preparation over exact installed local v5, no hardware access."""
import hashlib,json,struct,zlib,re,xml.etree.ElementTree as ET
from build_ram_loader import ROOT,BASE,TABLE,MENU_TABLE,FLAGS,run,sha,symbols
from conversation_ram_host import Bundle
OUT=ROOT/'build/local-client-v6'
OLD=ROOT/'releases/local-client-v5-prepared-20261202/build/local-client-v5'
_old=json.loads((OLD/'review-pins.json').read_text())
OLD_PINS={int(k,16):v for k,v in _old['sectors'].items()}
OLD_CODE_SHA=_old['code_sha256']

def baseline(base):
    data=(OLD/f'sector-{base:08x}.bin').read_bytes()
    assert len(data)==0x40000 and sha(data)==OLD_PINS[base]
    return data

def menu(candidate_source):
    old=ET.fromstring(candidate_source)
    selected=old.findall('.//element[@id="Entertainment"]')
    assert len(selected)==1 and selected[0].find('.//element[@id="CodexLoop"]') is not None
    replacement='''        <element id="CodexLoop">
          <label type="name"><text>Codex</text></label>
          <icon pos="unselected" source="internal">DESKTOP_ENTERTAINMENT_ICN</icon>
          <icon pos="selected" source="internal">DESKTOP_ENTERTAINMENT_SELECTED_ICN</icon>
          <link type="internal"/>
        </element>'''.replace('\n','\r\n').encode()
    result,count=re.subn(rb'^        <element id="Entertainment">.*?^        </element>',lambda _:replacement,candidate_source,flags=re.M|re.S)
    assert count==1
    new=ET.fromstring(result);entry=new.findall('.//element[@id="CodexLoop"]')
    assert len(entry)==1 and entry[0].find('menu') is None
    def shape(e):return e.tag,e.attrib,(e.text or '').strip(),[shape(c) for c in e]
    for root,element in ((old,selected[0]),(new,entry[0])):
        next(p for p in root.iter() if element in list(p)).remove(element)
    assert shape(old)==shape(new)
    return result

def build():
    OUT.mkdir(exist_ok=True);files=OUT/'files';files.mkdir(exist_ok=True)
    bundle=Bundle.load();packages=(*bundle.providers,bundle.screen)
    identity=sha(b''.join(p.blob for p in packages))
    header=['#define LOCAL_BUNDLE_ID "'+identity+'"',f'#define LOCAL_SCREEN_TAG {bundle.screen.tag}u',
      'typedef struct {const u16*name;u32 size,crc,tag,kind,image_size;} LocalPackage;',
      'static const LocalPackage local_packages[]={']
    manifest={}
    for p in packages:
        name='codex-'+p.name+'.ram';(files/name).write_bytes(p.blob)
        header.append('{L"%s",%du,%du,%du,%du,%du},'%(name,len(p.blob),zlib.crc32(p.blob),p.tag,p.kind,p.image_bytes))
        manifest[name]=dict(sha256=sha(p.blob),bytes=len(p.blob),path='/usb/other/'+name)
    header.append('};');(OUT/'local_manifest.h').write_text('\n'.join(header)+'\n')
    objects=[]
    for stem in ('loader','bt_owner','bt_service','bt_native'):
        obj=OUT/(stem+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,'-DCODEX_BT_OWNER','-DCODEX_LOCAL_APP','-I',str(OUT),'-c',str(ROOT/'native/ram'/(stem+'.c')),'-o',str(obj))
    for stem in ('cpu','bt_owner_entry'):
        obj=OUT/(stem+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram'/(stem+'.S')),'-o',str(obj))
    elf=OUT/'LocalClient.elf'
    run('arm-none-eabi-ld','--build-id=none','-T',str(ROOT/'native/ram/loader.ld'),'-o',str(elf),*objects)
    run('arm-none-eabi-objcopy','-O','binary','--only-section=.text',str(elf),str(OUT/'LocalClient.bin'))
    code=(OUT/'LocalClient.bin').read_bytes();names=symbols(elf)
    prior=(OLD/'LocalClient.bin').read_bytes();assert sha(prior)==OLD_CODE_SHA
    off=BASE-0x45640000;source=baseline(0x45640000)
    assert source[off:off+len(prior)]==prior
    assert source[off+len(prior):off+len(code)]==b'\xff'*max(0,len(code)-len(prior))
    changes={0x45640000:(BASE,code),
       0x44540000:(MENU_TABLE,struct.pack('<II',names['conversation_menu_id'],BASE|1)),
       0x443c0000:(TABLE,struct.pack('<III',names['codex_at_name'],names['codex_at_entry']|1,0))}
    sectors={}
    for base,(addr,data) in changes.items():
        result=bytearray(baseline(base));result[addr-base:addr-base+len(data)]=data
        (OUT/f'sector-{base:08x}.bin').write_bytes(result);sectors[f'{base:08x}']=sha(result)
    sources={str(p.relative_to(ROOT)):sha(p.read_bytes()) for p in (ROOT/'native/ram').glob('*') if p.suffix in ('.h','.c','.S')}
    report=dict(bundle_id=identity,files=manifest,code_bytes=len(code),code_sha256=sha(code),symbols=names,
        table_new=changes[0x443c0000][1].hex(),sectors=sectors,sources=sources,hardware_verified=False)
    (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n');return report

if __name__=='__main__':
    r=build();print({k:r[k] for k in ('code_bytes','code_sha256','bundle_id')})
