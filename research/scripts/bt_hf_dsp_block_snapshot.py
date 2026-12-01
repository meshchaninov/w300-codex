"""One fixed DSP region capture, followed by immutable generation-checked chunks."""
import hashlib,struct,time
from auc_dispatch_capsule_host import snapshot
from audio_trace_host import rpc
TAG=161
REGIONS=((0x80,192),(0x2e2c,16),(0x2b70,16),(0xb0f0,24))
def capture(p,sid,index,log):
 if not 1<=index<=4:raise ValueError('Fixed DSP region required')
 previous=snapshot(p,sid,19,expected_tag=TAG);log.append(previous)
 if previous['busy'] or previous['active']:raise RuntimeError('DSP reader already active')
 log.append(snapshot(p,sid,18 if index==1 else 18+index,expected_tag=TAG))
 for _ in range(16):
  time.sleep(.1);s=snapshot(p,sid,19,expected_tag=TAG);log.append(s)
  if s['error'] or s['hook_error']:raise RuntimeError('DSP reader refused/failed; no retry')
  if s['tag']!=previous['tag'] and not s['busy'] and not s['phase'] and s['outcome']==1:
   v=s['samples']
   if (not s['sampled'] or s['active'] or s['callback_pointer']!=0x448fc949 or
       s['auc_calls']!=1 or s['callback_pid']!=s['auc_pid'] or v[0] or
       v[2] or not 1<=v[6]<=8192 or v[7]!=index or v[3]!=REGIONS[index-1][1] or (v[5]&65535)!=v[5]>>16):
    raise RuntimeError('Incomplete DSP capture/read/cleanup')
   return {'index':index,'generation_tag':s['tag'],'worker_pid':s['pid'],
           'start_word':REGIONS[index-1][0],'pairs':v[3],'polls':v[6],
           'manager_byte':v[4],'gate_before':v[5]&65535,'gate_after':v[5]>>16}
 raise TimeoutError('DSP capture pending; do not reissue')
def decode_chunk(raw,meta,part):
 if len(raw)<32 or len(raw)>128 or len(raw)%4:raise RuntimeError('Bad DSP chunk size')
 v=struct.unpack('<'+'I'*(len(raw)//4),raw);offset=part*24;n=min(24,meta['pairs']-offset)
 expected=(meta['generation_tag'],meta['index'],offset,meta['pairs'],n,
           meta['start_word']+offset*2,meta['gate_before']|(meta['gate_after']<<16),meta['worker_pid'])
 if n<=0 or v[:8]!=expected or len(v)!=8+n:raise RuntimeError('DSP chunk identity/range mismatch')
 return b''.join(struct.pack('<HH',word>>16,word&65535) for word in v[8:])
def download(p,sid,meta):
 chunks=[]
 for part in range((meta['pairs']+23)//24):
  s=p.state()
  if not s or s['sid']!=sid or not s['open'] or s['tag']!=TAG or s['mode']!=2:
   raise RuntimeError('DSP block screen changed')
  chunks.append(decode_chunk(rpc(p,sid,bytes([32+part])),meta,part))
 raw=b''.join(chunks)
 return {**meta,'raw_little_endian_hex':raw.hex(),'sha256':hashlib.sha256(raw).hexdigest()}
