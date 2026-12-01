"""USB serial OBEX FTP for the identified W300; normal, running phone mode.

AT*EOBEX entry: zuckschwerdt/obexftp multicobex/multi_cobex_io.c.
No dial commands, modem reset or flash access.
PUT is limited to our Codex audio/test files in the current OBEX folder.
Deletion is limited to the fixed Codex reply slot after a content hash check.
"""
import os
import hashlib
import re
import select
import struct
import termios
import time

FTP_TARGET=bytes.fromhex('f9ec7bc4953c11d2984e525400dc9e09')

def header(kind,data):
    if kind>>6 in (0,1):return bytes([kind])+struct.pack('>H',len(data)+3)+data
    if kind>>6==2:return bytes([kind,data])
    return bytes([kind])+struct.pack('>I',data)

def name(value):return header(1,(value+'\0').encode('utf-16be') if value else b'')

def headers(raw):
    out=[];p=0
    while p<len(raw):
        kind=raw[p];group=kind>>6
        if group<2:
            if p+3>len(raw):raise ValueError('Truncated OBEX header')
            length=struct.unpack_from('>H',raw,p+1)[0]
            if length<3 or p+length>len(raw):raise ValueError('Invalid OBEX header length')
            data=raw[p+3:p+length]
        else:
            length=2 if group==2 else 5
            if p+length>len(raw):raise ValueError('Truncated scalar OBEX header')
            data=int.from_bytes(raw[p+1:p+length],'big')
        out.append((kind,data));p+=length
    return out

class Obex:
    def __init__(self,port):
        if not re.fullmatch(r'/dev/cu\.usbmodem[\w.-]+',port):raise ValueError('USB modem port required')
        self.fd=os.open(port,os.O_RDWR|os.O_NOCTTY|os.O_NONBLOCK)
        self.old=termios.tcgetattr(self.fd);self.buffer=bytearray()
        self.binary=False;self.connected=False;self.connection_id=None;self.max_packet=4096
        raw=termios.tcgetattr(self.fd)
        raw[0]=raw[1]=raw[3]=0;raw[2]=termios.CS8|termios.CREAD|termios.CLOCAL
        raw[4]=raw[5]=termios.B115200;raw[6][termios.VMIN]=raw[6][termios.VTIME]=0
        termios.tcsetattr(self.fd,termios.TCSANOW,raw)
        self.drain()
    def drain(self):
        # Ericsson may append an AT-mode OK after OBEX DISCONNECT.
        self.buffer.clear();deadline=time.monotonic()+1
        while time.monotonic()<deadline:
            ready,_,_=select.select([self.fd],[],[],0.15)
            if not ready:break
            try:os.read(self.fd,65536)
            except BlockingIOError:break
    def write(self,data):
        end=time.monotonic()+10;offset=0
        while offset<len(data):
            if time.monotonic()>end:raise TimeoutError('USB write timed out')
            _,ready,_=select.select([],[self.fd],[],max(0,end-time.monotonic()))
            if not ready:raise TimeoutError('USB write timed out')
            try:offset+=os.write(self.fd,data[offset:])
            except BlockingIOError:continue
    def read(self,n,timeout=15):
        end=time.monotonic()+timeout
        while len(self.buffer)<n:
            ready,_,_=select.select([self.fd],[],[],max(0,end-time.monotonic()))
            if not ready:raise TimeoutError('USB read timed out')
            try:data=os.read(self.fd,65536)
            except BlockingIOError:continue
            if not data:raise RuntimeError('USB disconnected')
            self.buffer.extend(data)
        data=bytes(self.buffer[:n]);del self.buffer[:n];return data
    def at(self,command,timeout=5):
        if command not in ('AT','AT+CGMI','AT+CGMR','AT*EOBEX'):raise ValueError('AT command not allowed')
        self.write((command+'\r').encode());data=bytearray();deadline=time.monotonic()+timeout
        while len(data)<8192:
            remaining=deadline-time.monotonic()
            if remaining<=0:raise TimeoutError('AT response timed out: '+command)
            data.extend(self.read(1,remaining))
            if any(data.endswith(x) for x in (b'\r\nOK\r\n',b'\r\nERROR\r\n',b'\r\nCONNECT\r\n')):
                return data.decode('ascii',errors='replace')
        raise ValueError('Oversized AT response')
    def exchange(self,opcode,payload=b'',timeout=15):
        if len(payload)+3>self.max_packet:raise ValueError('OBEX packet too large')
        self.write(bytes([opcode])+struct.pack('>H',len(payload)+3)+payload)
        head=self.read(3,timeout);size=struct.unpack_from('>H',head,1)[0]
        if not 3<=size<=65535:raise ValueError('Invalid OBEX packet length')
        return head[0],self.read(size-3)
    def cid(self):return header(0xcb,self.connection_id) if self.connection_id is not None else b''
    def connect(self):
        if 'OK' not in self.at('AT'):raise ValueError('AT not available')
        if 'Sony Ericsson' not in self.at('AT+CGMI'):raise ValueError('Wrong manufacturer')
        if 'prgCXC1123260_GENERIC_JE' not in self.at('AT+CGMR'):raise ValueError('Wrong firmware')
        result=self.at('AT*EOBEX',timeout=120)
        if 'CONNECT' not in result:raise ValueError('OBEX entry refused: '+result)
        self.binary=True
        code,data=self.exchange(0x80,b'\x10\x00\x10\x00'+header(0x46,FTP_TARGET),timeout=120)
        if code!=0xa0 or len(data)<4:raise ValueError('OBEX connect failed: %02x'%code)
        self.max_packet=min(4096,struct.unpack_from('>H',data,2)[0])
        if self.max_packet<255:raise ValueError('Invalid peer packet size')
        for kind,value in headers(data[4:]):
            if kind==0xcb:self.connection_id=value
        self.connected=True
        return {'max_packet':self.max_packet,'connection_id':self.connection_id}
    def setpath(self,folder='',parent=False):
        if '/' in folder or '\\' in folder:raise ValueError('Single path component required')
        code,data=self.exchange(0x85,bytes([3 if parent else 2,0])+self.cid()+name(folder))
        if code!=0xa0:raise ValueError('SetPath refused: %02x'%code)
    def get(self,filename=None,listing=False):
        payload=self.cid()
        if filename is not None:payload+=name(filename)
        if listing:payload+=header(0x42,b'x-obex/folder-listing\0')
        result=bytearray()
        for _ in range(8192):
            code,data=self.exchange(0x83,payload)
            if code not in (0x90,0xa0):raise ValueError('GET refused: %02x'%code)
            for kind,value in headers(data):
                if kind in (0x48,0x49):result.extend(value)
            if len(result)>16*1024*1024:raise ValueError('Download limit exceeded')
            if code==0xa0:return bytes(result)
            payload=self.cid()
        raise ValueError('Too many OBEX continuation packets')
    def put(self,filename,data):
        if not re.fullmatch(r'codex-(?:probe|reply|echo)[\w.-]*\.(?:txt|amr|wav|mp3)',filename):
            raise ValueError('Upload restricted to Codex test/audio names')
        if not data or len(data)>2*1024*1024:raise ValueError('Invalid upload size')
        offset=0;first=True
        while offset<len(data):
            prefix=self.cid()
            if first:prefix+=name(filename)+header(0xc3,len(data))
            count=min(len(data)-offset,self.max_packet-3-len(prefix)-3)
            if count<=0:raise ValueError('No room for body')
            final=offset+count==len(data)
            code,_=self.exchange(0x82 if final else 0x02,prefix+header(0x49 if final else 0x48,data[offset:offset+count]),timeout=120)
            if code!=(0xa0 if final else 0x90):raise ValueError('PUT refused: %02x'%code)
            offset+=count;first=False
    def delete_reply_slot(self,expected_sha256):
        # W300 PUT auto-renames collisions. Remove only our backed-up slot.
        # OBEX DELETE = final PUT with Name and no Body/EndOfBody/Length headers.
        # See obexftp/object.c: obexftp_build_del (zuckschwerdt/obexftp).
        filename='codex-reply-01.mp3'
        if hashlib.sha256(self.get(filename)).hexdigest()!=expected_sha256:
            raise ValueError('Reply slot changed before deletion')
        code,_=self.exchange(0x82,self.cid()+name(filename),timeout=120)
        if code!=0xa0:raise ValueError('Reply slot deletion refused: %02x'%code)
    def close(self):
        if self.fd < 0:return
        try:
            if self.binary:
                code,_=self.exchange(0x81,self.cid())
                # After rejected CONNECT Ericsson can reject DISCONNECT too.
                # Preserve the original connection error in that case.
                if code!=0xa0 and self.connected:raise ValueError('OBEX disconnect refused: %02x'%code)
                self.drain()
        finally:
            try:termios.tcsetattr(self.fd,termios.TCSANOW,self.old)
            finally:
                os.close(self.fd);self.fd=-1
    def __enter__(self):
        try:self.connect();return self
        except Exception:
            try:self.close()
            except Exception:pass
            raise
    def __exit__(self,*args):
        try:self.close()
        except Exception:
            if args[0] is None:raise
