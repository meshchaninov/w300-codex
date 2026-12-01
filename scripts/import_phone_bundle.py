"""Import only validated local build files; never reads backups or flashes hardware."""
import argparse,hashlib,json,os,shutil
from pathlib import Path
from conversation_ram_host import Bundle
ROOT=Path(__file__).resolve().parents[1]
KNOWN='146991d56dc736c98df6fe3826b7b64115728a1109a69042316bc62418f766dc'
FILES=['build/conversation-providers/manifest.json','build/conversation-providers/verification.json','build/conversation-screen/plan.json','build/conversation-screen/verification.json','build/conversation-screen/screen.ram']+[f'build/conversation-providers/{n}/provisioner.ram' for n in ('hf','dsp','route','owner')]
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path,help='Root of your own verified W300 development checkout');a=p.parse_args()
 source=a.source.expanduser().resolve();bundle=Bundle.load(source)
 identity=hashlib.sha256(b''.join(x.blob for x in (*bundle.providers,bundle.screen))).hexdigest()
 if identity!=KNOWN:p.error('Different conversation bundle; no files copied. Review/rebuild before supporting another bundle.')
 # Validate all destinations before copying anything; never silently replace different files.
 for rel in FILES:
  target=ROOT/rel
  if target.exists() and target.read_bytes()!=(source/rel).read_bytes():p.error('Different local file: '+rel)
 os.umask(0o077)
 for rel in FILES:
  dest=ROOT/rel;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source/rel,dest)
 Bundle.load(ROOT);print('Imported and validated the known local bundle. No firmware or phone writes performed.')
if __name__=='__main__':main()
