import unittest
from realtime_audio import PcmTrack


class AudioQueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_bounded_queue_keeps_recent_audio(self):
        track=PcmTrack(capacity=2)
        track.feed(b'\x01\0'*480+b'\x02\0'*480+b'\x03\0'*480)
        self.assertEqual(track.dropped,1)
        first=await track.recv();second=await track.recv()
        self.assertEqual(bytes(first.planes[0]),b'\x02\0'*480)
        self.assertEqual(bytes(second.planes[0]),b'\x03\0'*480)
        self.assertEqual(second.pts-first.pts,480)

    async def test_interruption_discards_pending_and_queued_audio(self):
        track=PcmTrack();track.feed(b'\x01\0'*500);track.clear()
        self.assertEqual(bytes((await track.recv()).planes[0]),bytes(960))
        self.assertEqual(len(track.pending),0)

    async def test_partial_frames_are_reassembled(self):
        track=PcmTrack();track.feed(b'\x01\0'*200);track.feed(b'\x02\0'*280)
        self.assertEqual(bytes((await track.recv()).planes[0]),b'\x01\0'*200+b'\x02\0'*280)
        with self.assertRaises(ValueError):track.feed(b'\x01')

if __name__=='__main__':unittest.main()
