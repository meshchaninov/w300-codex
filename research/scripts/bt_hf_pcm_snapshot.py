"""Read six fixed PCM configuration registers through the resident HF launcher."""
import struct,time
def snapshot(p,sid,start=False):
    s=p.state()
    if not s or s['sid']!=sid or not s['open'] or s['tag']!=146 or s['mode']!=2:
        raise RuntimeError('PCM bridge screen changed')
    n=p.request(8,sid,1,(18 if start else 19)<<8,*([0]*31))
    r=p.command(9,sid,p.last_sequence)
    if n!=116 or not r.startswith('+ERAM:D,'):raise RuntimeError('Bad PCM bridge response')
    b=bytes.fromhex(r.split(',')[1])
    if len(b)!=116:raise RuntimeError('Bad PCM bridge length')
    w=struct.unpack('<29I',b)
    return dict(phase=w[0],tag=w[1],error=w[2],bytes=w[3],outcome=w[4],ignored=w[5],busy=w[6],cancel=w[7],
        registers=dict(zip(('0x00','0x02','0x04','0x0a','0x0e','0x14'),struct.unpack('<6H',b[32:44]))),
        pid=w[26],code=w[27],crc=w[28])
def read(p,sid,report):
    before=snapshot(p,sid)
    if before['busy'] or before['phase']:raise RuntimeError('PCM reader already busy')
    report.append(snapshot(p,sid,True))
    for _ in range(24):
        time.sleep(.1);s=snapshot(p,sid);report.append(s)
        if s['error']:raise RuntimeError('PCM read failed; no automatic retry')
        if not s['busy']:
            if s['outcome']!=1 or s['bytes']!=12:raise RuntimeError('Incomplete PCM read')
            if any(s[k]!=before[k] for k in ('pid','code','crc')):raise RuntimeError('PCM owner changed')
            return s
    raise TimeoutError('PCM read still pending; retain RAM owner')
