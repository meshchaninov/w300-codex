"""Build a local installation; never pairs, records or flashes a handset."""
import argparse, os, platform, shutil, subprocess, sys, venv
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def run(*args): subprocess.run(list(map(str,args)),cwd=ROOT,check=True)
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--install',action='store_true',help='Copy app into ~/Applications without replacing an existing app');a=p.parse_args()
 if platform.system()!='Darwin':p.error('macOS is required')
 if sys.version_info < (3,11):p.error('Python 3.11 or newer is required')
 for cmd in ('swiftc','clang','codesign'):
  if not shutil.which(cmd):p.error('Missing '+cmd+'; install Xcode Command Line Tools')
 for name in ('build/bluetooth','build/voice/runtime','reports'): (ROOT/name).mkdir(parents=True,exist_ok=True)
 env=ROOT/'build/voice/venv'
 venv.EnvBuilder(with_pip=True).create(env)
 py=env/'bin/python'
 run(py,'-m','pip','install','-r',ROOT/'requirements.txt')
 for script in ('build_audio_stream.py','build_bluetooth_control.py','build_macos_client.py'):run(py,ROOT/'scripts'/script)
 run('sh',ROOT/'scripts/build_w300_bluetooth.sh')
 app=ROOT/'build/mac-client/W300 Codex.app'
 if a.install:
  dest=Path.home()/'Applications/W300 Codex.app'
  if dest.exists():p.error('App already exists at '+str(dest)+'; preserve it or remove it yourself before installing this checkout')
  dest.parent.mkdir(parents=True,exist_ok=True);shutil.copytree(app,dest);app=dest
 print('Built:',app)
 print('Next: python3 scripts/doctor.py; see docs/INSTALL.md for the phone bundle and pairing.')
if __name__=='__main__':main()
