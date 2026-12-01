import asyncio
from fractions import Fraction
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

import av
import numpy as np

from live_audio_pipe import CLEAR, FRAME_BYTES, LiveAudioPipe, MicResampler, PlaybackQueue, packet
from realtime_audio import PcmTrack


class Formats(unittest.TestCase):
    def test_resampling_keeps_speech_frequency_and_duration(self):
        convert = MicResampler()
        signal = (.2 * np.sin(2 * np.pi * 440 * np.arange(8000) / 8000)).astype('<f4')
        raw = b''.join(p for offset in range(0, 8000, 160)
                       for p in convert.feed(signal[offset:offset + 160].tobytes()))
        values = np.frombuffer(raw, dtype='<i2').astype(float)
        self.assertTrue(23900 < len(values) <= 24000)
        spectrum = np.abs(np.fft.rfft(values))
        dominant = np.argmax(spectrum) * 24000 / len(values)
        self.assertAlmostEqual(dominant, 440, delta=2)
        self.assertGreater(np.max(values), 6000)
        self.assertLess(np.max(values), 7000)

    def test_queue_drops_old_audio_and_clear_preserves_next_reply(self):
        q = PlaybackQueue(capacity=2)
        for n in (1, 2, 3):
            q.feed(np.full(160, n, dtype='<f4').tobytes())
        self.assertEqual(q.dropped, 1)
        self.assertEqual(np.frombuffer(q.next_packet()[8:], '<f4')[0], 2)
        q.feed(bytes(40)); q.clear()
        q.feed(np.full(160, .25, dtype='<f4').tobytes())
        self.assertEqual(q.next_packet(), CLEAR)
        self.assertEqual(np.frombuffer(q.next_packet()[8:], '<f4')[0], .25)
        self.assertIsNone(q.next_packet())
        self.assertEqual(q.pending, b'')

    def test_reject_invalid_or_nonfinite_audio(self):
        for raw in (b'', b'a', bytes(4100), struct.pack('<f', float('nan'))):
            with self.assertRaises(ValueError): packet(raw)
        with self.assertRaises(ValueError): MicResampler().feed(bytes(FRAME_BYTES - 1))
        with self.assertRaises(ValueError): MicResampler().feed(struct.pack('<f', float('inf')) * 160)


FAKE = r'''
import sys, struct, time, json
print(json.dumps(dict(event='stream_started',input=0,output=0)),file=sys.stderr,flush=True)
raw=struct.pack('<160f',*([.1]*160))
for i in range(5):
    for j in range(0,len(raw),47):
        sys.stdout.buffer.write(raw[j:j+47]);sys.stdout.buffer.flush()
    time.sleep(.02)
received=sys.stdin.buffer.read()
with open(sys.argv[1],'wb') as f:f.write(received)
print(json.dumps(dict(event='stream_finished',defaults_same_UIDs=True)),file=sys.stderr,flush=True)
'''


class Pipes(unittest.IsolatedAsyncioTestCase):
    async def test_large_remote_burst_drains_through_paced_pipe(self):
        with tempfile.TemporaryDirectory() as temp:
            capture=Path(temp)/'packets.bin'
            pipe=LiveAudioPipe(PcmTrack(),[sys.executable,'-c',FAKE,str(capture)],cwd=temp)
            await pipe.start()
            try:
                frame=av.AudioFrame.from_ndarray(np.full((1,48000),.2,dtype=np.float32),format='flt',layout='mono')
                frame.sample_rate=48000
                await asyncio.wait_for(pipe.receive(frame),2)
                await asyncio.sleep(.16)
            finally:
                await pipe.close()
            self.assertIsNone(pipe.error)
            self.assertEqual(pipe.playback.dropped,0)
            self.assertGreaterEqual(len(capture.read_bytes()),48*(FRAME_BYTES+8))

    async def test_burst_backpressure_preserves_order_without_dropping_words(self):
        q = PlaybackQueue(capacity=2)
        data = b''.join(np.full(160, n / 20, dtype='<f4').tobytes() for n in range(20))
        producer = asyncio.create_task(q.feed_wait(data))
        heard = []
        while not producer.done() or q.frames:
            await asyncio.sleep(.001)
            value = q.next_packet()
            if value is not None:
                heard.append(round(float(np.frombuffer(value[8:], '<f4')[0]) * 20))
            self.assertLessEqual(len(q.frames), 2)
        await producer
        self.assertEqual(heard, list(range(20)))
        self.assertEqual(q.dropped, 0)

    async def test_interrupt_cancels_blocked_old_reply_before_new_reply(self):
        q = PlaybackQueue(capacity=1)
        producer = asyncio.create_task(q.feed_wait(np.full(480, .2, dtype='<f4').tobytes()))
        await asyncio.sleep(.01)
        self.assertFalse(producer.done())
        q.clear()
        await asyncio.wait_for(producer, .1)
        await q.feed_wait(np.full(160, .4, dtype='<f4').tobytes())
        self.assertEqual(q.next_packet(), CLEAR)
        self.assertAlmostEqual(float(np.frombuffer(q.next_packet()[8:], '<f4')[0]), .4)
        self.assertIsNone(q.next_packet())

    async def test_stalled_output_does_not_wait_or_buffer_forever(self):
        q = PlaybackQueue(capacity=1)
        with self.assertRaises(asyncio.TimeoutError):
            await q.feed_wait(bytes(FRAME_BYTES * 3))
        self.assertEqual(len(q.frames), 1)
        self.assertEqual(q.dropped, 0)

    async def test_suspend_discards_speech_but_keeps_audio_process_for_cleanup(self):
        with tempfile.TemporaryDirectory() as temp:
            capture=Path(temp)/'packets.bin';track=PcmTrack()
            pipe=LiveAudioPipe(track,[sys.executable,'-c',FAKE,str(capture)],cwd=temp)
            await pipe.start()
            try:
                pipe.suspend()
                remote=av.AudioFrame.from_ndarray(np.full((1,960),.2,dtype=np.float32),format='flt',layout='mono')
                remote.sample_rate=48000
                await pipe.receive(remote)
                await asyncio.sleep(.16)
                self.assertGreater(pipe.discarded_mic_frames,0)
                self.assertFalse(track.queue);self.assertFalse(pipe.playback.frames)
                self.assertEqual(pipe.reply_frames,0)
                self.assertIsNone(pipe.process.returncode)
            finally:
                await pipe.close()
            self.assertEqual(capture.read_bytes(),CLEAR)

    async def test_full_duplex_framing_and_clean_eof(self):
        with tempfile.TemporaryDirectory() as temp:
            capture = Path(temp)/'packets.bin'
            track = PcmTrack()
            pipe = LiveAudioPipe(track, [sys.executable, '-c', FAKE, str(capture)], cwd=temp)
            await pipe.start()
            try:
                remote = av.AudioFrame.from_ndarray(np.full((1, 960), .2, dtype=np.float32), format='flt', layout='mono')
                remote.sample_rate = 48000; remote.time_base = Fraction(1, 48000)
                for i in range(5):
                    remote.pts = i * 960
                    await pipe.receive(remote)
                    await asyncio.sleep(.02)
                await asyncio.sleep(.06)
                pipe.interrupt()
                await asyncio.sleep(.04)
            finally:
                await pipe.close()
            self.assertIsNone(pipe.error)
            self.assertEqual(pipe.mic_frames, 5)
            self.assertGreater(len(track.queue), 0)
            self.assertEqual(pipe.process.returncode, 0)
            self.assertTrue(any(x.get('event') == 'stream_finished' for x in pipe.diagnostics))
            payload = capture.read_bytes(); kinds=[]
            while payload:
                kind, size = struct.unpack('<II', payload[:8]); kinds.append(kind)
                self.assertGreaterEqual(len(payload), size + 8)
                if kind == 1:
                    self.assertEqual(size, 640)
                    self.assertAlmostEqual(float(np.frombuffer(payload[8:8+size], '<f4').mean()), .2, delta=.01)
                payload = payload[8 + size:]
            self.assertIn(1, kinds); self.assertEqual(kinds[-1], 2)

    async def test_start_failure_reaps_process(self):
        pipe = LiveAudioPipe(PcmTrack(), [sys.executable, '-c', 'raise SystemExit(3)'], cwd='.')
        with self.assertRaises(RuntimeError): await pipe.start()
        self.assertEqual(pipe.process.returncode, 3)
        self.assertTrue(all(task.done() for task in pipe.tasks))

    async def test_truncated_mic_stops_session(self):
        code = "import sys,time;print('{\"event\":\"stream_started\",\"input\":0,\"output\":0}',file=sys.stderr,flush=True);time.sleep(.1);sys.stdout.buffer.write(b'x')"
        pipe = LiveAudioPipe(PcmTrack(), [sys.executable, '-c', code], cwd='.')
        await pipe.start()
        await asyncio.wait_for(pipe.ended.wait(), 2)
        await pipe.close()
        self.assertEqual(pipe.error, 'Truncated microphone frame')


if __name__ == '__main__': unittest.main()
