"""Four bounded transactions with the native W300 AT probe. No OBEX or files.

No retries, background polling, dialing or resetting. The selected port must
belong to the running Sony USB device in the live I/O Registry. Reports do not
claim that no UI appeared: that needs the user's observation on the handset.
"""
import argparse
import datetime
import errno
import fcntl
import json
import os
from pathlib import Path
import plistlib
import re
import select
import struct
import subprocess
import termios
import time

ROOT=Path(__file__).resolve().parents[1]

def sony_ports():
    # -l is required: without it, descendant IOSerialBSDClient properties
    # are omitted when the class filter matches only IOUSBHostDevice.
    roots=plistlib.loads(subprocess.check_output(['ioreg','-r','-c','IOUSBHostDevice','-l','-a']))
    ports=set()
    def visit(node,sony=False):
        if not isinstance(node,dict):return
        sony=sony or (node.get('idVendor'),node.get('idProduct'))==(0x0fce,0xd053)
        port=node.get('IOCalloutDevice')
        if sony and isinstance(port,str) and re.fullmatch(r'/dev/cu\.usbmodem[\w.-]+',port):ports.add(port)
        for child in node.get('IORegistryEntryChildren',[]):visit(child,sony)
    for root in roots:visit(root)
    return sorted(ports)

def command_allowed(command):
    if command in ('AT','AT+CGMI','AT+CGMR'):return True
    return len(command)<=80 and re.fullmatch(r'AT\*ECODEX=[0-2](?:,[0-9]{1,5}){0,9}',command) is not None

class Serial:
    command_allowed = staticmethod(command_allowed)
    transaction_limit = 7
    def __init__(self,port):
        if port not in sony_ports():raise ValueError('Port is not a live Sony Ericsson 0fce:d053 USB interface')
        self.fd=os.open(port,os.O_RDWR|os.O_NOCTTY|os.O_NONBLOCK);self.old=None;self.calls=0
        try:
            fcntl.flock(self.fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.old=termios.tcgetattr(self.fd);raw=termios.tcgetattr(self.fd)
            raw[0]=raw[1]=raw[3]=0;raw[2]=termios.CS8|termios.CREAD|termios.CLOCAL
            raw[4]=raw[5]=termios.B115200;raw[6][termios.VMIN]=raw[6][termios.VTIME]=0
            termios.tcsetattr(self.fd,termios.TCSANOW,raw)
        except BaseException:self.close();raise
    def close(self):
        if self.fd is None:return
        try:
            if self.old is not None:
                try:termios.tcsetattr(self.fd,termios.TCSANOW,self.old)
                except (OSError,termios.error) as exc:
                    if not exc.args or exc.args[0] not in (errno.ENXIO,errno.ENODEV,errno.EIO):raise
        finally:os.close(self.fd);self.fd=None
    def query(self,command):
        if not self.command_allowed(command):raise ValueError('Command outside bounded transport probe')
        if self.calls>=self.transaction_limit:raise ValueError('Probe transaction limit reached')
        self.calls+=1
        deadline=time.monotonic()+5;payload=(command+'\r').encode();sent=0
        while sent<len(payload):
            left=deadline-time.monotonic()
            if left<=0:raise TimeoutError('AT write timed out; no retry')
            _,ready,_=select.select([],[self.fd],[],left)
            if not ready:raise TimeoutError('AT write timed out; no retry')
            try:n=os.write(self.fd,payload[sent:])
            except BlockingIOError:continue
            if not n:raise RuntimeError('USB closed during write')
            sent+=n
        response=bytearray()
        while len(response)<8192:
            left=deadline-time.monotonic()
            if left<=0:raise TimeoutError('AT reply timed out; no retry')
            ready,_,_=select.select([self.fd],[],[],left)
            if not ready:raise TimeoutError('AT reply timed out; no retry')
            try:part=os.read(self.fd,1024)
            except BlockingIOError:continue
            if not part:raise RuntimeError('USB disconnected')
            response.extend(part)
            if b'\r\nERROR\r\n' in response or b'+CME ERROR:' in response:
                raise RuntimeError('Phone refused AT probe; stop without retry')
            if response.endswith(b'\r\nOK\r\n'):return response.decode('ascii')
        raise ValueError('AT response limit exceeded')

def payload(response):
    lines=[line.strip() for line in response.splitlines() if line.strip().startswith('+ECODEX:')]
    if len(lines)!=1:raise ValueError('Expected exactly one native probe response')
    return lines[0]

def transactions(serial,pause=time.sleep):
    if 'OK' not in serial.query('AT'):raise ValueError('AT unavailable')
    if 'Sony Ericsson' not in serial.query('AT+CGMI'):raise ValueError('Wrong manufacturer')
    version=serial.query('AT+CGMR')
    if 'R4EA031' not in version or 'prgCXC1123260_GENERIC_JE' not in version:raise ValueError('Wrong firmware')
    blocks=[(0,None),(1,(42,bytes.fromhex('0000000100ff01007fff8000fffeffff'))),
        (2,(31987,None)),(1,(65535,bytes.fromhex('55aa0011eeff807f0d0a1a1bfe010203')))]
    results=[]
    for op,values in blocks:
        if op==0:command='AT*ECODEX=0';expected='+ECODEX:1,64,16'
        elif op==1:
            seq,data=values
            command='AT*ECODEX=1,'+','.join(map(str,(seq,*struct.unpack('>8H',data))))
            expected=f'+ECODEX:1,{seq:04x},'+data.hex()
        else:
            seq,_=values;command=f'AT*ECODEX=2,{seq}'
            expected=f'+ECODEX:2,{seq:04x},'+bytes((seq+i*73+(i>>2))&255 for i in range(64)).hex()
        start=time.monotonic();actual=payload(serial.query(command))
        if actual!=expected:raise ValueError('Native byte pattern mismatch; stop without retry')
        results.append({'op':op,'verified':True,'elapsed_seconds':round(time.monotonic()-start,4)})
        pause(0.5)
    return results

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port');parser.add_argument('--list-ports',action='store_true')
    args=parser.parse_args()
    if args.list_ports:print('\n'.join(sony_ports()));return
    if not args.port:parser.error('--port required (use --list-ports first)')
    report={'started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'port':args.port,'status':'started','obex_used':False,'files_transferred':False,
        'audio_transferred':False,'handset_ui_observation':'pending_user'}
    path=ROOT/'reports'/('at-channel-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    serial=None
    try:
        serial=Serial(args.port)
        report['transactions']=transactions(serial)
        report['status']='four_native_transactions_verified'
    except BaseException as exc:
        report['status']='stopped';report['error']=str(exc);raise
    finally:
        try:
            if serial is not None:serial.close()
        finally:
            path.write_text(json.dumps(report,indent=2)+'\n');print('Report:',path,flush=True)
    print(json.dumps(report,indent=2))

if __name__=='__main__':main()
