"""Read fixed codec RAM-cache pages twice; never write codec registers."""
import hashlib
TAG=185


def read(p,sid,include_state=False,expected_tag=None):
    tag=expected_tag if expected_tag is not None else (187 if include_state else TAG)
    if tag not in (185,187,193,194,208):raise ValueError("Unknown codec reader tag")
    def once():
        out=[]
        for page in range(7 if include_state else 6):
            state=p.state()
            if not state or state['sid']!=sid or not state['open'] or state['mode']!=2 or state['tag']!=tag:
                raise RuntimeError('Codec cache screen changed')
            count=p.request(8,sid,1,(50+page)<<8,*([0]*31))
            response=p.command(9,sid,p.last_sequence)
            expected=96 if page==6 else 128
            if count!=expected or not response.startswith('+ERAM:D,'):raise RuntimeError('Invalid codec cache response')
            raw=bytes.fromhex(response.split(',')[1])
            if len(raw)!=expected:raise RuntimeError('Invalid codec cache page length')
            out.append(raw)
        return b''.join(out)
    first=once();second=once()
    cache=second[:768]
    result=dict(cache_hex=cache.hex(),sha256=hashlib.sha256(cache).hexdigest(),
                stable_two_reads=first==second,cache_base='0x4c0489e9',bytes=len(cache),
                physical_register_readback=False)
    if include_state:
        result.update(software_state_hex=second[768:832].hex(),profile_state_hex=second[832:].hex(),control_state_base="0x4c048797",profile_state_base="0x4c04a738")
    return result
