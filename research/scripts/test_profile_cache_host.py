import unittest
from unittest.mock import Mock,patch
from profile_cache_host import read
class Tests(unittest.TestCase):
    def fixture(self,changed=False):
        p=Mock();p.state.return_value=dict(sid=1,open=1,mode=2,tag=188)
        meta=bytes(9)+b'\1'+bytes(22);slots=[]
        for name in ['farfield_rec.apf','handset_0_call.apf']:
            b=(name+'\0').encode('utf-16le').ljust(4590,b'\0');slots+= [b[i:i+128] for i in range(0,4590,128)]
        seq=[meta]+slots+[meta];seq=seq+seq.copy()
        if changed:seq[1+len(slots)+2]=b'X'*128
        return p,seq
    def test_stable_cache_decodes_current_name(self):
        p,seq=self.fixture()
        with patch('profile_cache_host.rpc',side_effect=seq):r=read(p,1)
        self.assertTrue(r['stable_two_reads']);self.assertEqual(r['slots'][1]['name'],'handset_0_call.apf');self.assertTrue(r['slots'][1]['current'])
    def test_changed_cache_rejected_as_unstable(self):
        p,seq=self.fixture(True)
        with patch('profile_cache_host.rpc',side_effect=seq):self.assertFalse(read(p,1)['stable_two_reads'])
    def test_changed_screen_stops_before_rpc(self):
        p,_=self.fixture();p.state.return_value['tag']=100
        with patch('profile_cache_host.rpc') as rpc:
            with self.assertRaises(RuntimeError):read(p,1)
            rpc.assert_not_called()
    def test_names_only_does_not_read_payload(self):
        p,seq=self.fixture()
        calls=seq[:5]+seq[37:41]+[seq[73]]
        with patch('profile_cache_host.rpc',side_effect=calls*2) as rpc:
            r=read(p,1,names_only=True)
        self.assertTrue(r['stable_two_reads'])
        self.assertTrue(r['names_only'])
        self.assertEqual(r['slots'][1]['name'],'handset_0_call.apf')
        self.assertEqual(rpc.call_count,20)
        self.assertTrue(all(row['bytes']==512 for row in r['slots']))
if __name__=='__main__':unittest.main()
