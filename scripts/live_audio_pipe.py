"""Bounded, bidirectional CoreAudio pipe transport for the paired W300.

No recordings, system device selection, or phone commands. The caller owns
the phone's audio lease and must arrange native restoration independently.
"""
import asyncio
from collections import deque
from fractions import Fraction
import json
import struct
import time

import av
import numpy as np

RATE = 8000
SAMPLES = 160
FRAME_BYTES = SAMPLES * 4
CLEAR = struct.pack('<II', 2, 0)


def packet(pcm):
    if not pcm or len(pcm) > 4096 or len(pcm) % 4:
        raise ValueError('Invalid float32 PCM packet length')
    if not np.isfinite(np.frombuffer(pcm, dtype='<f4')).all():
        raise ValueError('Nonfinite PCM')
    return struct.pack('<II', 1, len(pcm)) + pcm


class MicResampler:
    def __init__(self):
        self.resampler = av.AudioResampler(format='s16', layout='mono', rate=24000)
        self.pts = 0

    def feed(self, data):
        if len(data) != FRAME_BYTES:
            raise ValueError('Microphone frame must contain 20 ms of audio')
        samples = np.frombuffer(data, dtype='<f4')
        if not np.isfinite(samples).all():
            raise ValueError('Nonfinite microphone audio')
        frame = av.AudioFrame.from_ndarray(samples.reshape(1, -1), format='flt', layout='mono')
        frame.sample_rate = RATE
        frame.time_base = Fraction(1, RATE)
        frame.pts = self.pts
        self.pts += SAMPLES
        return [f.to_ndarray().astype('<i2').tobytes() for f in self.resampler.resample(frame)]


class PlaybackQueue:
    def __init__(self, capacity=6):
        if not 1 <= capacity <= 12:
            raise ValueError('Playback capacity must be 1..12 frames')
        self.frames = deque(maxlen=capacity)
        self.pending = bytearray()
        self.dropped = 0
        self.flush_pending = False
        self.generation = 0
        self.space = asyncio.Event()
        self.space.set()

    def feed(self, pcm):
        if len(pcm) % 4 or not np.isfinite(np.frombuffer(pcm, dtype='<f4')).all():
            raise ValueError('Invalid reply audio')
        self.pending.extend(pcm)
        while len(self.pending) >= FRAME_BYTES:
            if len(self.frames) == self.frames.maxlen:
                self.dropped += 1
            self.frames.append(bytes(self.pending[:FRAME_BYTES]))
            del self.pending[:FRAME_BYTES]

    def clear(self):
        self.generation += 1
        self.frames.clear()
        self.pending.clear()
        self.flush_pending = True
        self.space.set()

    async def feed_wait(self, pcm):
        """Preserve a burst in order; interruption cancels its unsent tail.

        The realtime reader awaits capacity instead of silently deleting words.
        A stalled output fails within half a second, rather than buffering an
        unbounded stale response. Only one reader may call this method.
        """
        generation = self.generation
        for offset in range(0, len(pcm), FRAME_BYTES):
            while len(self.frames) == self.frames.maxlen:
                self.space.clear()
                await asyncio.wait_for(self.space.wait(), .5)
                if generation != self.generation:
                    return
            if generation != self.generation:
                return
            self.feed(pcm[offset:offset + FRAME_BYTES])

    def next_packet(self):
        if self.flush_pending:
            self.flush_pending = False
            return CLEAR
        if not self.frames:
            return None
        value = packet(self.frames.popleft())
        self.space.set()
        return value


class LiveAudioPipe:
    def __init__(self, track, command, *, cwd):
        self.track, self.command, self.cwd = track, command, cwd
        self.playback = PlaybackQueue()
        self.input_resampler = MicResampler()
        self.output_resampler = av.AudioResampler(format='flt', layout='mono', rate=RATE)
        self.process = None
        self.tasks = []
        self.started = asyncio.Event()
        self.ended = asyncio.Event()
        self.diagnostics = []
        self.error = None
        self.mic_frames = 0
        self.mic_peak = 0.0
        self.mic_nonzero_frames = 0
        self.reply_frames = 0
        self.reply_nonzero_frames = 0
        self.reply_peak = 0.0
        self.reply_square_sum = 0.0
        self.reply_measured_samples = 0
        self.closing = False
        self.suspended = False
        self.discarded_mic_frames = 0

    async def start(self):
        self.process = await asyncio.create_subprocess_exec(
            *self.command, cwd=self.cwd, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            limit=8192)
        self.process.stdin.transport.set_write_buffer_limits(high=4096, low=1024)
        for coroutine in (self.read_mic(), self.write_reply(), self.read_diagnostics(), self.watch_exit()):
            self.tasks.append(asyncio.create_task(self.supervise(coroutine)))
        ready = asyncio.create_task(self.started.wait())
        ended = asyncio.create_task(self.ended.wait())
        try:
            await asyncio.wait({ready, ended}, timeout=5, return_when=asyncio.FIRST_COMPLETED)
            if self.error or self.ended.is_set() or not self.started.is_set():
                raise RuntimeError(self.error or 'CoreAudio did not start')
        except BaseException:
            await self.close()
            raise
        finally:
            ready.cancel(); ended.cancel()
            await asyncio.gather(ready, ended, return_exceptions=True)

    async def supervise(self, coroutine):
        try:
            await coroutine
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not self.closing:
                self.error = self.error or str(exc)
                self.ended.set()

    async def read_mic(self):
        while True:
            try:
                raw = await self.process.stdout.readexactly(FRAME_BYTES)
            except asyncio.IncompleteReadError as exc:
                if exc.partial:
                    raise RuntimeError('Truncated microphone frame') from exc
                self.ended.set()
                return
            if self.suspended:
                self.discarded_mic_frames += 1
                continue
            for pcm in self.input_resampler.feed(raw):
                self.track.feed(pcm)
            peak=float(np.max(np.abs(np.frombuffer(raw,dtype='<f4'))))
            self.mic_peak=max(self.mic_peak,peak)
            self.mic_nonzero_frames+=int(peak>.005)
            self.mic_frames += 1

    async def write_reply(self):
        # Pace output even when WebRTC delivers a burst; never fill seconds of
        # stale speech into the OS pipe, beyond the bounded native audio ring.
        deadline = time.monotonic()
        while True:
            await asyncio.sleep(max(0, deadline - time.monotonic()))
            data = self.playback.next_packet()
            if data is not None:
                self.process.stdin.write(data)
                await asyncio.wait_for(self.process.stdin.drain(), .5)
            # Keep the media clock when asyncio wakes a little late. Bound
            # catch-up to 40ms, below the native 128ms audio ring capacity.
            deadline = max(deadline + .02, time.monotonic() - .04)

    async def read_diagnostics(self):
        while line := await self.process.stderr.readline():
            try:
                row = json.loads(line)
            except (ValueError, UnicodeDecodeError):
                continue  # CoreAudio also emits non-JSON diagnostics.
            if not isinstance(row, dict):
                continue
            if len(self.diagnostics) >= 64:
                raise RuntimeError('Too many CoreAudio status events')
            self.diagnostics.append(row)
            if row.get('event') == 'stream_started':
                if row.get('input') != 0 or row.get('output') != 0:
                    raise RuntimeError('CoreAudio start failed')
                self.started.set()

    async def watch_exit(self):
        result = await self.process.wait()
        if result and not self.closing:
            self.error = self.error or f'CoreAudio exited with status {result}'
        self.ended.set()

    async def receive(self, frame):
        if self.suspended:
            return
        generation = self.playback.generation
        for output in self.output_resampler.resample(frame):
            if self.suspended or generation != self.playback.generation:
                return
            pcm = output.to_ndarray().reshape(-1).astype('<f4')
            self.reply_frames += 1
            peak = float(np.max(np.abs(pcm), initial=0))
            self.reply_peak = max(self.reply_peak, peak)
            self.reply_nonzero_frames += int(peak > .005)
            if peak > .005:
                self.reply_square_sum += float(np.dot(pcm.astype('float64'), pcm))
                self.reply_measured_samples += len(pcm)
            await self.playback.feed_wait(pcm.tobytes())

    def interrupt(self):
        self.playback.clear()
        self.output_resampler = av.AudioResampler(format='flt', layout='mono', rate=RATE)

    def suspend(self):
        """Silence/discard audio, retaining the owned endpoint for phone cleanup."""
        self.suspended = True
        self.track.clear()
        self.interrupt()

    async def close(self):
        self.closing = True
        if self.process:
            self.process.stdin.close()
            try:
                await asyncio.wait_for(self.process.wait(), 2)
            except asyncio.TimeoutError:
                self.process.terminate()
                try:
                    await asyncio.wait_for(self.process.wait(), 2)
                except asyncio.TimeoutError:
                    self.process.kill()
                    await self.process.wait()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.ended.set()

    def report(self):
        return dict(mic_frames=self.mic_frames, reply_frames=self.reply_frames,
                    mic_peak=self.mic_peak, mic_nonzero_frames=self.mic_nonzero_frames,
                    reply_nonzero_frames=self.reply_nonzero_frames,
                    reply_peak_before_gain=self.reply_peak,
                    reply_rms_nonzero_frames_before_gain=(self.reply_square_sum / self.reply_measured_samples)**.5 if self.reply_measured_samples else 0,
                    outgoing_dropped_frames=self.track.dropped,
                    playback_dropped_frames=self.playback.dropped,
                    audio_process_exit=self.process.returncode if self.process else None,
                    suspended_for_cleanup=self.suspended, discarded_mic_frames=self.discarded_mic_frames,
                    error=self.error, diagnostics=self.diagnostics)
