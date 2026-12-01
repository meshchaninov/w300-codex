"""Check tracked publication files without printing possible secret values."""
import re,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
 files=subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode().split('\0');bad=[]
 patterns=[rb'gh[pousr]_[A-Za-z0-9]{30,}',rb'github_pat_[A-Za-z0-9_]{30,}',rb'sk-[A-Za-z0-9_-]{25,}',rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',rb'/Users/' + b'nikita/',rb'(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b']
 forbidden={'build','backups','firmware','tools','releases','reports','private','.venv'}
 for name in filter(None,files):
  p=ROOT/name
  if Path(name).parts[0] in forbidden or p.suffix in {'.mbn','.amr','.wav','.mp3','.ram','.bin','.elf','.o','.log'}:bad.append(name+': private/generated artifact')
  data=p.read_bytes()
  if b'\0' not in data and any(re.search(pattern,data) for pattern in patterns):bad.append(name+': potential private value')
 for item in bad:print(item)
 print(f'Checked {len(files)-1} tracked paths; findings: {len(bad)}')
 return bool(bad)
if __name__=='__main__':sys.exit(main())
