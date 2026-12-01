"""Read-only capability queries on the running W300 USB modem port.

Does not dial, enter voice mode, record audio or change phone settings.
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import select
import termios
import time

COMMANDS=('AT','AT+CGMI','AT+CGMR','AT+FCLASS=?','AT+VSM=?','AT+VLS=?','AT+CLAC')

def query(fd,command):
    if command not in COMMANDS:raise ValueError('Not an approved read-only query')
    os.write(fd,(command+'\r').encode('ascii'))
    data=bytearray();deadline=time.monotonic()+5
    while time.monotonic()<deadline:
        ready,_,_=select.select([fd],[],[],max(0,deadline-time.monotonic()))
        if not ready:break
        try:chunk=os.read(fd,4096)
        except BlockingIOError:continue
        if not chunk:raise RuntimeError('Phone disconnected')
        data.extend(chunk)
        if len(data)>65536:raise ValueError('Response exceeded limit')
        if b'\r\nOK\r\n' in data or b'\r\nERROR\r\n' in data:break
    return data.decode('ascii',errors='replace')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('port');args=parser.parse_args()
    if not re.fullmatch(r'/dev/cu\.usbmodem[\w.-]+',args.port):raise ValueError('USB modem port required')
    fd=os.open(args.port,os.O_RDWR|os.O_NOCTTY|os.O_NONBLOCK)
    old=None;responses={}
    try:
        old=termios.tcgetattr(fd);raw=termios.tcgetattr(fd)
        raw[0]=raw[1]=raw[3]=0;raw[2]=termios.CS8|termios.CREAD|termios.CLOCAL
        raw[4]=raw[5]=termios.B115200;raw[6][termios.VMIN]=raw[6][termios.VTIME]=0
        termios.tcsetattr(fd,termios.TCSANOW,raw)
        for command in COMMANDS:
            response=query(fd,command);responses[command]=response
            if command=='AT' and 'OK' not in response:raise ValueError('No AT acknowledgement')
            if command=='AT+CGMI' and 'Sony Ericsson' not in response:raise ValueError('Unexpected manufacturer')
            if command=='AT+CGMR' and 'prgCXC1123260_GENERIC_JE' not in response:raise ValueError('Unexpected firmware')
            print(json.dumps({'command':command,'response':response if command!='AT+CLAC' else 'saved command list'},ensure_ascii=False),flush=True)
    finally:
        if old is not None:termios.tcsetattr(fd,termios.TCSANOW,old)
        os.close(fd)
    report={'observed_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'port':args.port,'read_only':True,'responses':responses,
            'microphone_recorded':False,'call_started':False,'firmware_modified':False}
    destination=Path(__file__).resolve().parents[1]/'reports/audio-path-probe.json'
    destination.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print('Report:',destination)

if __name__=='__main__':main()
