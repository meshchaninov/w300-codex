"""20 ms PCM bridge for WebRTC. Call feed() on the event-loop thread.

The queue bounds latency, discarding oldest audio on overload. The live client feeds this track from the W300 CoreAudio/SCO input.
"""
import asyncio
from collections import deque
from fractions import Fraction
import time

import av
from aiortc import AudioStreamTrack


class PcmTrack(AudioStreamTrack):
    RATE = 24000
    SAMPLES = 480
    BYTES = SAMPLES * 2

    def __init__(self, capacity=12):
        super().__init__()
        if not 1 <= capacity <= 50:
            raise ValueError('Queue must hold 1..50 frames')
        self.queue = deque(maxlen=capacity)
        self.pending = bytearray()
        self.dropped = 0
        self.sent = 0
        self.clock = None
        self.pts = 0

    def feed(self, pcm):
        if len(pcm) % 2:
            raise ValueError('PCM must contain whole signed 16-bit samples')
        self.pending.extend(pcm)
        while len(self.pending) >= self.BYTES:
            if len(self.queue) == self.queue.maxlen:
                self.dropped += 1
            self.queue.append(bytes(self.pending[:self.BYTES]))
            del self.pending[:self.BYTES]

    def clear(self):
        self.queue.clear()
        self.pending.clear()

    async def recv(self):
        if self.clock is None:
            self.clock = time.monotonic()
        if time.monotonic() - (self.clock + self.pts / self.RATE) > .1:
            # Do not burst old silence after a stalled event loop.
            self.clock = time.monotonic() - self.pts / self.RATE
        await asyncio.sleep(max(0, self.clock + self.pts / self.RATE - time.monotonic()))
        pcm = self.queue.popleft() if self.queue else bytes(self.BYTES)
        frame = av.AudioFrame(format='s16', layout='mono', samples=self.SAMPLES)
        frame.planes[0].update(pcm)
        frame.sample_rate = self.RATE
        frame.time_base = Fraction(1, self.RATE)
        frame.pts = self.pts
        self.pts += self.SAMPLES
        self.sent += 1
        return frame
