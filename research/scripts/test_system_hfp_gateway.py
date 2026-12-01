import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from system_hfp_gateway import SystemHfpGateway

class Tests(unittest.TestCase):
    def setup_gateway(self,disconnect_failure=False):
        self.log=[];self.now=0
        old=SimpleNamespace(close=lambda:self.log.append('old_DUN_close'))
        initial=SimpleNamespace(serial=old)
        host=SimpleNamespace(phone=initial,cleanup_verified=False)
        host.idle_service_identity=lambda:self.log.append('verify_idle') or ('sid','pid')
        def rebind(phone,identity):
            self.assertEqual(identity,('sid','pid'))
            self.log.append('verified_rebind');host.phone=phone
        host.rebind_for_cleanup=rebind
        def serial(**kw):self.log.append('new_DUN');return object()
        def phone(control):return SimpleNamespace(serial=control,identify=lambda:self.log.append('identify'))
        def disconnect():
            self.log.append('target_disconnect')
            if disconnect_failure:raise RuntimeError('disconnect refused')
        self.endpoint_present=True
        return SystemHfpGateway(host,old,Path('/tmp'),endpoint=lambda:self.endpoint_present,
            serial_factory=serial,phone_factory=phone,disconnect=disconnect,clock=lambda:self.now)
    def test_owned_reconnect_keeps_new_control_for_next_call(self):
        g=self.setup_gateway();state=g.gateway('start')
        self.assertEqual(self.log,['verify_idle','old_DUN_close','target_disconnect','new_DUN','identify','verified_rebind'])
        self.assertTrue(state['native_service_verified']);self.assertFalse(state['audio_proven'])
        self.assertIs(g.control,g.host.phone.serial)
        with self.assertRaises(RuntimeError):g.gateway('start')
        self.assertEqual(self.log.count('target_disconnect'),1)
    def test_close_requires_native_proof_and_endpoint_disappearance(self):
        g=self.setup_gateway();g.gateway('start')
        with self.assertRaises(RuntimeError):g.gateway('close')
        g.host.cleanup_verified=True
        self.assertEqual(g.gateway('close')['phase'],'closing')
        self.endpoint_present=False
        self.assertEqual(g.gateway('status')['phase'],'closed')
        self.assertEqual(self.log.count('old_DUN_close'),1)
    def test_disconnect_failure_rebinds_only_for_cleanup_and_is_not_retried(self):
        g=self.setup_gateway(disconnect_failure=True)
        with self.assertRaisesRegex(RuntimeError,'disconnect refused'):g.gateway('start')
        self.assertIs(g.phone,g.host.phone)
        with self.assertRaises(RuntimeError):g.reconnect_for_cleanup()
        self.assertEqual(self.log.count('new_DUN'),1)
    def test_expired_identity_cannot_open_replacement_control(self):
        g=self.setup_gateway();g.identity=('sid','pid');g.detached_at=0;self.now=61
        with self.assertRaises(RuntimeError):g.reconnect_for_cleanup()
        self.assertNotIn('new_DUN',self.log)

if __name__=='__main__':unittest.main()
