import unittest
from unittest.mock import patch
import bt_hf_route_fields_snapshot as r


def state(**kw):
    s=dict(phase=0,busy=0,held=0,guard=0,AUC_paths=1,error=0,native_status=0,
           desired_earpiece=0,codec_c5_c9_cc=0x501020,current_kind=2)
    s.update(kw);return s


class Tests(unittest.TestCase):
    def test_active_commit_and_restore_after_native_output_closes(self):
        before=state()
        active=state(phase=2,busy=1,held=1,desired_earpiece=0x204,codec_c5_c9_cc=0x561090)
        report={}
        with patch.object(r,'snapshot',side_effect=[state(AUC_paths=0),state(busy=1),before,state(phase=1,busy=1),active]):
            r.apply(None,1,report)
        # Native AUC closing clears applied output nibble. Desired state must restore.
        restored=state(AUC_paths=0)
        with patch.object(r,'snapshot',side_effect=[active,state(phase=3,busy=1),restored]):
            r.restore(None,1,report)
        self.assertEqual(report['route_restored'],restored)
    def test_staging_alone_is_not_active_output_success(self):
        staged=state(phase=2,busy=1,held=1,desired_earpiece=0x204,codec_c5_c9_cc=0x501090)
        report={}
        with patch.object(r,'snapshot',side_effect=[state(AUC_paths=0),state(busy=1),state(),state(phase=1,busy=1),staged]):
            with self.assertRaisesRegex(RuntimeError,'Active native output'):r.apply(None,1,report)
        self.assertTrue(report['route_apply_attempted'])
    def test_busy_before_apply_sends_no_request(self):
        report={}
        with patch.object(r,'snapshot',return_value=state(busy=1)) as read:
            with self.assertRaises(RuntimeError):r.apply(None,1,report)
        self.assertEqual(read.call_count,1);self.assertNotIn('route_apply_attempted',report)
    def test_pinned_restore_is_not_retried(self):
        report={'route_before':state(),'route_snapshots':[]}
        with patch.object(r,'snapshot',side_effect=[state(busy=1),state(phase=3),state(phase=5)]) as read:
            with self.assertRaisesRegex(RuntimeError,'pinned'):r.restore(None,1,report)
        self.assertEqual([c.args[2] for c in read.call_args_list if len(c.args)>2],[62])
    def test_unknown_native_profile_refuses_before_apply_command(self):
        report={}
        with patch.object(r,'snapshot',side_effect=[state(),state(busy=1),state(current_kind=0)]) as read:
            with self.assertRaisesRegex(RuntimeError,'not ready'):r.apply(None,1,report)
        self.assertNotIn('route_apply_attempted',report)
        self.assertEqual([c.args[2] for c in read.call_args_list if len(c.args)>2],[63])
    def test_finished_refusal_is_not_misreported_as_pending(self):
        with patch.object(r,'snapshot',return_value=state(error=1)),patch.object(r.time,'sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError,'refused request'):r.wait(None,1,2,[])
        sleep.assert_not_called()
    def test_idle_completed_refusal_remains_inspectable_for_cleanup(self):
        refused=state(error=1)
        with patch.object(r,'snapshot',return_value=refused),patch.object(r.time,'sleep') as sleep:
            self.assertEqual(r.wait(None,1,0,[]),refused)
        sleep.assert_not_called()
    def test_wrong_saved_fields_are_not_reported_restored(self):
        report={'route_before':state(),'route_snapshots':[]}
        with patch.object(r,'snapshot',return_value=state(desired_earpiece=0x204)):
            with self.assertRaisesRegex(RuntimeError,'mismatch'):r.restore(None,1,report)

if __name__=='__main__':unittest.main()
