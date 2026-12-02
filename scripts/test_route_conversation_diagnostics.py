"""Host read-only route commands and compatibility with installed older screens."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from conversation_ram_host import ConversationHost, ROUTE_DETAIL_FIELDS

class Tests(unittest.TestCase):
    def host(self,available=True):
        h=ConversationHost(None,SimpleNamespace(screen=object(),route_diagnostics_available=available))
        h.prepared=h.start_attempted=True
        h._message=Mock(side_effect=[tuple(range(28)),tuple(range(31))])
        return h
    def test_older_screen_never_receives_new_command(self):
        h=self.host(False);self.assertIsNone(h.route_diagnostics());h._message.assert_not_called()
    def test_two_bounded_reads_preserve_field_mapping(self):
        h=self.host();r=h.route_diagnostics()
        self.assertTrue(r['cached_available']);self.assertFalse(r['atomic'])
        self.assertEqual(r['details']['backup_4'],8)
        self.assertEqual(r['details']['expected_4'],13)
        self.assertEqual(r['details']['current_4'],22)
        self.assertEqual(r['details']['identity_current_3'],17)
        self.assertEqual(len(ROUTE_DETAIL_FIELDS),31)
        self.assertEqual([c.args[1:] for c in h._message.call_args_list],[(28,10),(31,11)])
    def test_busy_cached_publication_is_unavailable_not_call_failure(self):
        h=self.host();h._message.side_effect=[(0xffffffff,)+tuple([0]*27),tuple(range(31))]
        self.assertFalse(h.route_diagnostics()['cached_available'])
    def test_unowned_screen_cannot_be_read(self):
        h=self.host();h.start_attempted=False
        with self.assertRaises(RuntimeError):h.route_diagnostics()
        h._message.assert_not_called()

if __name__=='__main__':unittest.main(verbosity=2)
