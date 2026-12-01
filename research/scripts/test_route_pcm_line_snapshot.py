import struct,unittest
from unittest.mock import Mock,patch
import bt_hf_route_fields_snapshot as r
from test_route_fields_snapshot import state
class Tests(unittest.TestCase):
    def test_extended_snapshot_identity(self):
        p=Mock();p.state.return_value=dict(sid=2,open=1,mode=2,tag=207)
        p.request.return_value=124;p.command.return_value='+ERAM:D,'+struct.pack('<31I',*range(31)).hex()
        s=r.snapshot(p,2,expected_tag=207)
        self.assertEqual((s['backup_PCMO_TRISTATE'],s['expected_PCMO_TRISTATE'],s['pid'],s['code'],s['crc']),(26,27,28,29,30))
    def test_playback_profile_and_pcm_enable(self):
        before=state(current_kind=3,codec_c5_c9_cc=0x501400)
        active=state(phase=2,busy=1,held=1,current_kind=3,desired_earpiece=0x204,codec_c5_c9_cc=0x561090,expected_PCMO_TRISTATE=0)
        for disabled in (False,True):
            v=dict(active)
            if disabled:v['codec_c5_c9_cc']|=0x400
            with patch.object(r,'snapshot',side_effect=[before,before,before,active,v]):
                if disabled:
                    with self.assertRaisesRegex(RuntimeError,'PCM output'):r.apply(None,2,{},expected_tag=207)
                else:r.apply(None,2,{},expected_tag=207)
    def test_release_waits_for_restore_ack_not_just_cancel_request(self):
        pending=state(phase=3,busy=1,held=1)
        released=state(phase=4,busy=1,held=1,touched=4,backup_PCMO_TRISTATE=1,expected_PCMO_TRISTATE=1,codec_c5_c9_cc=0x561490)
        report={'route_snapshots':[]}
        with patch.object(r,'snapshot',side_effect=[pending,pending,released]) as read:
            self.assertEqual(r.release_pcm_line(None,2,report,sleep=lambda _:None),released)
        self.assertEqual([c.args[2] for c in read.call_args_list if len(c.args)>2],[62])
    def test_release_refuses_wrong_cache_or_pinned_owner(self):
        for s in (state(phase=5),state(phase=4,touched=4,backup_PCMO_TRISTATE=1,expected_PCMO_TRISTATE=1,codec_c5_c9_cc=0x561090)):
            with patch.object(r,'snapshot',return_value=s):
                with self.assertRaises(RuntimeError):r.release_pcm_line(None,2,{'route_snapshots':[]},sleep=lambda _:None)
    def test_final_pcm_value_must_match_original(self):
        report={'route_before':state(codec_c5_c9_cc=0x501400),'route_snapshots':[]}
        with patch.object(r,'snapshot',return_value=state(codec_c5_c9_cc=0x501000)):
            with self.assertRaisesRegex(RuntimeError,'PCM output backup'):r.restore(None,2,report,expected_tag=207)
class CacheTagTests(Tests):
    def test_cache_variant_release_supported(self):
        released=state(phase=4,busy=1,held=1,touched=4,backup_PCMO_TRISTATE=1,expected_PCMO_TRISTATE=1,codec_c5_c9_cc=0x561490)
        with patch.object(r,'snapshot',return_value=released) as read:
            r.release_pcm_line(None,2,{'route_snapshots':[]},expected_tag=208)
            self.assertTrue(all(c.kwargs['expected_tag']==208 for c in read.call_args_list))
if __name__=='__main__':unittest.main()
