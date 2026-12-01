import unittest
from check_conversation_locally import normal_local_stop

class Tests(unittest.TestCase):
 def test_next_call_requires_reached_talk_and_unambiguous_normal_cleanup(self):
  good=dict(native_cleanup_verified=True,voice_call_reached=True,status='call_ended',stop_snapshots=[dict(reason=1)])
  self.assertTrue(normal_local_stop(good))
  for changed in (dict(native_cleanup_verified=False),dict(voice_call_reached=False),
                  dict(status='cleanup_held'),dict(stop_snapshots=[dict(reason=5)]),
                  dict(stop_snapshots=[dict(reason=6)]),dict(stop_snapshots=[])):
   self.assertFalse(normal_local_stop({**good,**changed}))
  self.assertFalse(normal_local_stop({}))

if __name__=='__main__':unittest.main()
