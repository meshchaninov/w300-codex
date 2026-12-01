"""Save a local Bluetooth target; no connection, pairing or audio is started."""
import argparse,json,os,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--address',required=True);p.add_argument('--name',default='W300i');a=p.parse_args()
 address=a.address.replace(':','-').upper()
 if not re.fullmatch(r'(?:[0-9A-F]{2}-){5}[0-9A-F]{2}',address):p.error('Expected Bluetooth address XX:XX:XX:XX:XX:XX')
 os.umask(0o077);out=ROOT/'build/bluetooth/target.json';out.parent.mkdir(parents=True,exist_ok=True)
 out.write_text(json.dumps(dict(address=address,name=a.name),indent=2)+'\n');out.chmod(0o600)
 print('Saved local target. Pair it in macOS Bluetooth settings before connecting. Address is not printed.')
if __name__=='__main__':main()
