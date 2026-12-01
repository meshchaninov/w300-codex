import io
import json
import threading
import unittest
from unittest.mock import patch
from bluetooth_conversation import DesktopControl


class Tests(unittest.TestCase):
    def run_commands(self, commands):
        stopping = threading.Event()
        log = []
        with patch('bluetooth_conversation.sys.stdin', io.StringIO(commands)), \
             patch('bluetooth_conversation.emit', side_effect=lambda *a, **k: log.append((a,k))):
            control = DesktopControl(stopping)
            control.thread.join(1)
        self.assertFalse(control.thread.is_alive())
        return control, stopping, log

    def test_end_call_uses_coordinator_flag_not_process_kill(self):
        control, stop, events = self.run_commands(json.dumps({'command':'end_call'})+'\n')
        self.assertTrue(control.end_call.is_set())
        self.assertTrue(stop.is_set())  # UI pipe EOF requests orderly client shutdown.
        self.assertEqual(events, [])

    def test_malformed_command_does_not_execute_or_prevent_following_stop(self):
        control, stop, events = self.run_commands('[]\nnot-json\n{"command":"disconnect"}\n')
        self.assertTrue(stop.is_set()); self.assertFalse(control.end_call.is_set())
        self.assertEqual(len(events), 2)

    def test_no_agent_means_no_approval_forwarding(self):
        _, _, events = self.run_commands('{"command":"agent_response","request_id":"stale","action":"accept"}\n')
        self.assertEqual(events[0][0], ('desktop_command_error',))


    def test_setting_persists_between_calls_and_rejects_non_boolean(self):
        control, _, events = self.run_commands(
            '{"command":"set_auto_approve_tools","enabled":true}\n'
            '{"command":"set_auto_approve_tools","enabled":"false"}\n')
        self.assertTrue(control.auto_approve_tools)
        self.assertEqual(events[-1][0], ('desktop_command_error',))
        from unittest.mock import Mock
        with patch('bluetooth_conversation.VoiceProcess') as factory, patch('bluetooth_conversation.emit'):
            voice=control.create_voice('output','workspace')
            factory.assert_called_once_with('output',agent_cwd='workspace',auto_approve_tools=True)
            voice.process.poll.return_value=None
            control.set_auto_approve(False)
            voice.agent_response.assert_called_once_with({'command':'set_auto_approve_tools','enabled':False})
            control.voice=None
            control.create_voice('next','workspace')
            self.assertFalse(factory.call_args.kwargs['auto_approve_tools'])


if __name__ == '__main__': unittest.main()
