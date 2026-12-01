import unittest
from unittest.mock import Mock, patch
from observe_sco_profile import observe


class Tests(unittest.TestCase):
    def audio(self):return Mock(poll=Mock(return_value=None))
    def fixture(self, fail=False):
        calls=[]; phases=iter([2, 2, 0]); kinds=iter([2, 2, 2, 0, 0])
        def read(cmd):
            calls.append(cmd)
            self.assertIn(cmd, (0,8,14,15,16,17))
            if cmd==0:return dict(hf_phase=0,sco_phase=0) if calls.count(0)==1 else dict(hf_phase=5,sco_phase=2)
            if cmd==14 and fail:raise TimeoutError('uncertain open')
            values={str(i):0 for i in range(32)}
            if cmd==16:values['21']=next(phases)
            return values
        def refresh():return dict(current_kind=next(kinds),busy=0,held=0,guard=0,AUC_paths=0)
        return read,refresh,calls
    def test_profiles_at_separate_stages_and_paired_close(self):
        read,refresh,calls=self.fixture();r={}
        with patch('observe_sco_profile.collect_audio'):
            observe(read,refresh,Mock(),self.audio,r,sleep=lambda _:None)
        self.assertEqual(r['before_local_AUC']['current_kind'],2)
        self.assertEqual(r['with_local_AUC']['current_kind'],0)
        self.assertEqual(r['local_audio_final']['phase'],0)
        self.assertEqual(calls.count(14),1);self.assertEqual(calls.count(15),1)
    def test_ambiguous_open_is_not_repeated_and_is_cleaned(self):
        read,refresh,calls=self.fixture(True);r={}
        with patch('observe_sco_profile.collect_audio'):
            with self.assertRaisesRegex(TimeoutError,'uncertain'):
                observe(read,refresh,Mock(),self.audio,r,sleep=lambda _:None)
        self.assertEqual(calls.count(14),1);self.assertEqual(calls.count(15),1)
        self.assertEqual(r['local_audio_final']['phase'],0)
    def test_existing_route_blocks_all_audio_commands(self):
        read=Mock();refresh=Mock(return_value=dict(busy=1,held=0,guard=0,AUC_paths=0))
        with self.assertRaisesRegex(RuntimeError,'Idle route'):
            observe(read,refresh,Mock(),Mock(),{})
        read.assert_not_called()
    def test_delayed_profile_change_is_observed_before_cleanup(self):
        clock=[0.0];closed=[False];calls=[];refresh_count=[0]
        def read(cmd):
            calls.append(cmd)
            if cmd==0:return dict(hf_phase=0,sco_phase=0) if calls.count(0)==1 else dict(hf_phase=5,sco_phase=2)
            if cmd==15:closed[0]=True
            values={str(i):0 for i in range(32)}
            if cmd==16:values['21']=0 if closed[0] else 2
            return values
        def refresh():
            refresh_count[0]+=1
            return dict(current_kind=2 if refresh_count[0]<=4 else 0,busy=0,held=0,guard=0,AUC_paths=0)
        def sleep(seconds):clock[0]+=seconds
        r={}
        with patch('observe_sco_profile.collect_audio'):
            observe(read,refresh,Mock(),self.audio,r,sleep=sleep,now=lambda:clock[0],hold_seconds=3)
        self.assertEqual(r['with_local_AUC']['current_kind'],2)
        self.assertEqual(r['active_samples'][-1]['route']['current_kind'],0)
        self.assertGreaterEqual(r['active_samples'][-1]['elapsed'],3)
        self.assertEqual(calls.count(14),1);self.assertEqual(calls.count(15),1)
    def test_active_hfp_is_not_reconnected(self):
        read=Mock(return_value=dict(hf_phase=5,sco_phase=2))
        refresh=Mock(return_value=dict(busy=0,held=0,guard=0,AUC_paths=0))
        gateway=Mock()
        with self.assertRaisesRegex(RuntimeError,'still active'):
            observe(read,refresh,gateway,Mock(),{})
        self.assertEqual(read.call_args_list[0].args,(0,))
        self.assertEqual(read.call_count,1);gateway.assert_not_called()

if __name__=='__main__':unittest.main()
