"""W300 USB turn-taking: saved AMR -> local STT -> Codex -> earpiece MP3.

No live microphone capture, firmware writes, or automatic handset playback.
Only the known Codex reply slot may be replaced, after a backup and hash check.
"""
import argparse
import array
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import wave
import xml.etree.ElementTree as ET

from se_obex import Obex
from usb_audio import validate_amr

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'build/voice'
SLOT = 'codex-reply-01.mp3'
INITIAL_SHA = '21fdba777f32ddc7fd033b811caeb8db183d0bbc5e28aefd084bc949e1d12090'
FOLDERS = {'phone': ('Память телефона', 'Звуки'),
           'card': ('Memory Stick', 'MSSEMC', 'Media files', 'audio')}

def digest(data):
    return hashlib.sha256(data).hexdigest()

def save_json(path, data):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    temporary.chmod(0o600)
    temporary.replace(path)

def run(command, **kwargs):
    return subprocess.run(command, check=True, timeout=180, **kwargs)

def capture(port, stem, storage, directory):
    if not re.fullmatch(r'codex-turn-[0-9]{2,6}', stem):
        raise ValueError('Recording name must be codex-turn-NN (without extension)')
    allowed = {stem, stem + '.amr', stem + '.amr.amr'}
    found = []
    with Obex(port) as phone:
        for location in (FOLDERS if storage == 'auto' else [storage]):
            depth = 0
            try:
                for folder in FOLDERS[location]:
                    phone.setpath(folder)
                    depth += 1
                listing = ET.fromstring(phone.get(listing=True))
                for entry in listing.findall('file'):
                    if entry.get('name') in allowed:
                        found.append((location, entry.get('name')))
            finally:
                for _ in range(depth): phone.setpath(parent=True)
        if len(found) != 1:
            raise ValueError(f'Expected one recording {stem}; found {found}')
        location, filename = found[0]
        for folder in FOLDERS[location]: phone.setpath(folder)
        data = phone.get(filename)
    meta = validate_amr(data)
    if not 1 <= meta['duration_seconds'] <= 60:
        raise ValueError('Record between 1 and 60 seconds')
    (directory / 'input.amr').write_bytes(data)
    return {'storage': location, 'filename': filename, 'sha256': digest(data), **meta}

def transcribe(directory):
    from faster_whisper import WhisperModel
    wav = directory / 'input.wav'
    run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', str(directory / 'input.amr'),
         '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(wav)])
    # The recorder is quiet. Normalize only this saved utterance, not device gain.
    with wave.open(str(wav), 'rb') as f:
        samples = array.array('h', f.readframes(f.getnframes()))
    peak = max(abs(v) for v in samples)
    if peak < 10: raise ValueError('Recording is nearly silent; please record again')
    scale = min(20.0, 24000 / peak)
    samples = array.array('h', (int(v * scale) for v in samples))
    with wave.open(str(wav), 'wb') as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(16000)
        f.writeframes(samples.tobytes())
    model = WhisperModel('base', device='cpu', compute_type='int8',
                         download_root=str(WORK / 'models'), local_files_only=True)
    segments, info = model.transcribe(str(wav), language='ru', beam_size=5,
                                     vad_filter=True, condition_on_previous_text=False)
    parts = [dict(text=s.text.strip(), start=s.start, end=s.end,
                  avg_logprob=s.avg_logprob, no_speech_prob=s.no_speech_prob) for s in segments]
    text = ' '.join(p['text'] for p in parts).strip()
    save_json(directory / 'transcription.json', {'text': text, 'segments': parts,
              'model': 'faster-whisper/base', 'normalized_gain': scale,
              'original_peak': peak, 'duration_after_vad': info.duration_after_vad})
    if not text or not any(p['avg_logprob'] > -1.2 and p['no_speech_prob'] < .6 for p in parts):
        raise ValueError('No sufficiently clear speech recognized; no reply was sent')
    (directory / 'question.txt').write_text(text + '\n')
    return text

def answer(directory, question, history_file=None):
    history_file = history_file or WORK / 'history.json'
    history = json.loads(history_file.read_text()) if history_file.exists() else []
    prompt = ('Ты — разговорный Codex в прототипе Sony Ericsson W300i. '
              'Речь пользователя распознана автоматически. Ответь по-русски естественно, '
              'кратко, одним-тремя предложениями, без Markdown. '
              'Все числа и даты пиши словами, так как ответ будет озвучен. '
              'Для текущих курсов, новостей и других изменяющихся фактов используй веб-поиск. '
              'Не выдумывай актуальные данные; если проверить не удалось, скажи об этом. '
              'Назови дату котировки и источник коротко словами, без URL в озвучиваемом тексте. '
              'Это этап голосового диалога: не выполняй команды '
              'и не утверждай, что что-то изменил или проверил. '
              'Если распознавание непонятно, попроси повторить. '
              'У тебя есть только приведённая история этого голосового прототипа; '
              'нет доступа к текущему чату приложения.\n'
              + json.dumps({'history': history[-6:], 'utterance': question}, ensure_ascii=False))
    runtime = WORK / 'runtime'
    runtime.mkdir(exist_ok=True)
    command = ['codex', 'exec', '--ephemeral', '--ignore-user-config', '--skip-git-repo-check',
               '-C', str(runtime), '--sandbox', 'read-only', '--disable', 'shell_tool',
               '--disable', 'multi_agent', '--disable', 'multi_agent_v2', '--disable', 'apps',
               '--disable', 'apply_patch_freeform', '-c', 'web_search="live"',
               '-o', str(directory / 'answer.txt'), '-']
    with (directory / 'codex.log').open('w') as log:
        run(command, input=prompt, text=True, stdout=log, stderr=log)
    reply = (directory / 'answer.txt').read_text().strip()
    if not reply or len(reply) > 1600:
        raise ValueError('Empty or overly long answer; not uploaded')
    return reply

def synthesize(directory):
    # Keep citations in answer.txt; speaking raw Markdown URLs sounds like noise.
    spoken = speech_text((directory / 'answer.txt').read_text())
    (directory / 'spoken.txt').write_text(spoken)
    config_path = WORK / 'tts-config.json'
    config = json.loads(config_path.read_text()) if config_path.exists() else {'provider': 'macos'}
    provider = config.get('provider')
    if provider == 'codex':
        speech_dir = directory / 'codex-speech'
        run([sys.executable, str(ROOT / 'scripts/codex_speech.py'),
             '--text-file', str(directory / 'spoken.txt'),
             '--directory', str(speech_dir), '--voice', config.get('voice', 'cove')])
        proof = json.loads((speech_dir / 'report.json').read_text())
        if not proof.get('audio_received') or not proof.get('verbatim_verified'):
            raise ValueError('Codex speech was not verified; reply not uploaded')
        audio_source = speech_dir / 'sample.wav'
    elif provider == 'macos':
        audio_source = directory / 'answer.aiff'
        run(['say', '-v', 'Milena (Russian (Russia))', '-r', '175',
             '-f', str(directory / 'spoken.txt'), '-o', str(audio_source)])
    else:
        raise ValueError('Unknown configured speech provider')
    output = directory / SLOT
    run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', str(audio_source),
         '-ar', '16000', '-ac', '1', '-c:a', 'libmp3lame', '-b:a', '32k', str(output)])
    probe = run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                 '-of', 'json', str(output)], capture_output=True, text=True)
    duration = float(json.loads(probe.stdout)['format']['duration'])
    if not 0 < duration <= 60: raise ValueError('Reply must fit within 60 seconds')
    return {'sha256': digest(output.read_bytes()), 'duration_seconds': duration,
            'bytes': output.stat().st_size, 'tts_provider': provider,
            'voice': config.get('voice', 'cove') if provider == 'codex' else 'Milena'}

def speech_text(text):
    text = re.sub(r'\[([^\]]+)\]\(https?://[^\s)]+\)', r'\1', text)
    text = re.sub(r'https?://\S+', '', text)
    text = re.sub(r'[^]*', '', text)
    return re.sub(r'\s+', ' ', text.replace('**', '').replace('`', '')).strip()

def replace_reply(phone, data, expected, backup):
    """Back up then replace only the known slot; W300 auto-renames collisions."""
    old = phone.get(SLOT)
    if digest(old) != expected:
        raise ValueError('Reply slot changed unexpectedly; refusing to overwrite')
    backup.write_bytes(old)
    backup.chmod(0o600)
    phone.delete_reply_slot(expected)
    phone.put(SLOT, data)
    if phone.get(SLOT) != data:
        raise ValueError('Reply upload readback mismatch; previous file is saved locally')

def deliver(port, directory):
    statefile = WORK / 'reply-slot.json'
    state = json.loads(statefile.read_text()) if statefile.exists() else {'sha256': INITIAL_SHA}
    data = (directory / SLOT).read_bytes()
    with Obex(port) as phone:
        for folder in FOLDERS['phone']: phone.setpath(folder)
        if phone.get(SLOT) != data:
            replace_reply(phone, data, state['sha256'], directory / 'previous-reply.mp3')
    save_json(statefile, {'sha256': digest(data), 'turn': str(directory)})
    historyfile = WORK / 'history.json'
    history = json.loads(historyfile.read_text()) if historyfile.exists() else []
    if not any(h['turn'] == directory.name for h in history):
        history.append({'turn': directory.name, 'user': (directory / 'question.txt').read_text().strip(),
                        'assistant': (directory / 'answer.txt').read_text().strip()})
        save_json(historyfile, history)

def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', default='/dev/cu.usbmodem21304')
    sub = parser.add_subparsers(dest='command', required=True)
    new = sub.add_parser('turn')
    new.add_argument('--name', default='codex-turn-01')
    new.add_argument('--storage', choices=['auto', 'phone', 'card'], default='auto')
    new.add_argument('--input', type=Path, help='Use an already downloaded AMR')
    new.add_argument('--no-upload', action='store_true')
    upload = sub.add_parser('deliver')
    upload.add_argument('directory', type=Path)
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True, mode=0o700)
    # One process owns the serial port and the expected slot hash at a time.
    import fcntl
    with (WORK / 'bridge.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.command == 'deliver':
            directory = args.directory.resolve()
            deliver(args.port, directory)
            statusfile = directory / 'status.json'
            status = json.loads(statusfile.read_text()) if statusfile.exists() else {}
            status.update(status='uploaded_verified_awaiting_playback', heard_on_phone=False)
            save_json(statusfile, status)
            print('Ответ передан и проверен. Открой Codex → Hear Mac reply.', flush=True)
            return
        directory = WORK / datetime.now(timezone.utc).strftime('turn-%Y%m%dT%H%M%S%fZ')
        directory.mkdir(mode=0o700)
        report = {'directory': str(directory), 'status': 'started', 'timings': {},
                  'live_stream': False, 'heard_on_phone': False}
        started = time.monotonic()
        try:
            print('Получаю запись. ' + str(directory), flush=True)
            if args.input:
                data = args.input.read_bytes()
                report['recording'] = {**validate_amr(data), 'sha256': digest(data)}
                if not 1 <= report['recording']['duration_seconds'] <= 60:
                    raise ValueError('Recording must be 1–60 seconds')
                (directory / 'input.amr').write_bytes(data)
            else:
                report['recording'] = capture(args.port, args.name, args.storage, directory)
            for phase, operation in [('transcribe', lambda: transcribe(directory)),
                                     ('answer', lambda: answer(directory, (directory / 'question.txt').read_text())),
                                     ('synthesize', lambda: synthesize(directory))]:
                report['status'] = phase
                save_json(directory / 'status.json', report)
                print(phase, flush=True)
                before = time.monotonic()
                result = operation()
                report['timings'][phase] = time.monotonic() - before
                if phase == 'transcribe': print('Распознано: ' + result, flush=True)
                if phase == 'synthesize': report['reply'] = result
            report['status'] = 'ready_to_upload'
            save_json(directory / 'status.json', report)
            if not args.no_upload:
                print('Передаю ответ. Если телефон спросит о замене codex-reply-01.mp3, подтверди.', flush=True)
                before = time.monotonic()
                deliver(args.port, directory)
                report['timings']['upload'] = time.monotonic() - before
                report['status'] = 'uploaded_verified_awaiting_playback'
                print('Ответ передан и проверен. Открой Codex → Hear Mac reply.', flush=True)
        except Exception as exc:
            report['failed_phase'] = report['status']
            report['status'] = 'failed'
            report['error'] = str(exc)
            raise
        finally:
            report['timings']['total'] = time.monotonic() - started
            save_json(directory / 'status.json', report)

if __name__ == '__main__':
    main()
