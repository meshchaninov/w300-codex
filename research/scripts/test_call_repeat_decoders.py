"""New RAM tags preserve the p19 microphone and route2 wire layouts."""
import struct,unittest
from unittest.mock import Mock,patch
from test_route_crossbridge_decoder import Phone
from auc_dispatch_capsule_host import snapshot
import bt_hf_route_fields_snapshot as route
from probe_live_codex_call import wait_audio_paths
from test_route_fields_snapshot import state
class Tests(unittest.TestCase):
    def test_p20_extended_microphone_snapshot(self):
        for tag in (221,222):
            p=Phone(tag);v=[0]*32;v[29]=65535
            v[30]=0x90573000;v[31]=0xfc101010
            p.raw=struct.pack('<32I',*v)
            s=snapshot(p,1,19,expected_tag=tag)
            self.assertEqual(s['mic_last_sample_signed'],-1)
            self.assertTrue(s['codec_input_active'])
            self.assertEqual(s['codec_registers'],{'0xc0':0x57,'0xc5':0x90,'0xc9':0x10})
    def test_p20_route_identity_and_restore_guard(self):
        p=Mock();p.state.return_value=dict(sid=2,open=1,mode=2,tag=222)
        p.request.return_value=124;p.command.return_value='+ERAM:D,'+struct.pack('<31I',*range(31)).hex()
        s=route.snapshot(p,2,expected_tag=222)
        self.assertEqual(s['backup_PCMO_TRISTATE'],26)
        self.assertEqual(s['pid'],28)
        report={'route_before':state(codec_c5_c9_cc=0x501400),'route_snapshots':[]}
        with patch.object(route,'snapshot',return_value=state(codec_c5_c9_cc=0x501000)):
            with self.assertRaisesRegex(RuntimeError,'PCM output backup'):
                route.restore(None,2,report,expected_tag=222)
    def test_route_refusal_requires_exact_unchanged_mutation_counters(self):
        before=dict(phase=0,native_status=0,busy=0,held=0,touched=0,error=0,
                    pid=4,code=8,crc=12,generation=100,apply_sends=50,restore_sends=50)
        after=dict(before,error=1)
        self.assertTrue(route.refused_without_mutation(after,before))
        for key in ('phase','native_status','busy','held','touched','generation',
                    'apply_sends','restore_sends','pid','code','crc'):
            broken=dict(after);broken[key]+=1
            self.assertFalse(route.refused_without_mutation(broken,before),key)
        self.assertFalse(route.refused_without_mutation(after,None))
    def test_audio_path_count_requires_consecutive_samples(self):
        read=Mock(side_effect=[{'codec_bytes':v} for v in (1,1,2,1,1,1)])
        self.assertEqual(len(wait_audio_paths(read,1,sleep=lambda _:None)),6)
        read=Mock(return_value={'codec_bytes':2})
        with self.assertRaisesRegex(RuntimeError,'did not settle'):
            wait_audio_paths(read,1,sleep=lambda _:None)
        self.assertEqual(read.call_count,20)
if __name__=='__main__':unittest.main()
