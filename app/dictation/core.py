# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded on-demand dictation jobs. No network during transcription."""
from array import array
from functools import lru_cache
import hashlib
import re
import json
import os
from pathlib import Path
import signal
import sys
import subprocess
import tempfile
import threading
import time
import urllib.request
import wave

VERSION = '0.3.0-dev'
LOCK = json.loads(Path(__file__).with_name('engine-lock.json').read_text())
MODELS = LOCK['models']
DEFAULT_MODEL = 'turbo-q5'
ENGINE_DIRECTORY = Path(__file__).resolve().parent / 'engine'


def private_dir(path):
    path = Path(path)
    if path.is_symlink():
        raise ValueError('Linked dictation directory refused')
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.stat().st_uid != os.getuid():
        raise ValueError('Dictation directory belongs to another user')
    path.chmod(0o700)
    return path


def data_dir():
    return Path(os.environ.get('XDG_DATA_HOME', str(Path.home()/'.local/share')))/'mighty/amanuensis/models'


def ready(directory, model=DEFAULT_MODEL):
    entry = MODELS[model]
    path = Path(directory) / entry['file']
    try:
        return not path.is_symlink() and path.is_file() and path.stat().st_size == entry['size']
    except OSError:
        return False


def valid_file(path, entry):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != entry['size']:
        return False
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() == entry['sha256']


def engine_ready():
    return os.access(ENGINE_DIRECTORY / 'whisper-cpu', os.X_OK)


@lru_cache(maxsize=1)
def cpu_engine(directory):
    baseline = directory / 'whisper-cpu'
    optimized = directory / 'whisper-cpu-avx2'
    required = {'avx', 'avx2', 'bmi2', 'fma', 'f16c', 'sse4_2'}
    if os.access(optimized, os.X_OK):
        try:
            with open('/proc/cpuinfo') as cpu_info:
                flags = [set(line.partition(':')[2].split())
                         for line in cpu_info if line.partition(':')[0].strip() == 'flags']
        except OSError:
            return baseline
        if flags and all(required <= cpu for cpu in flags):
            return optimized
    return baseline


def recording_command(destination, microphone=''):
    command = ['/usr/bin/pw-record', '--rate', '16000', '--channels', '1', '--format', 's16']
    if microphone:
        command.append('--target=' + microphone)
    return [*command, str(destination)]


class Cancelled(Exception):
    pass


class Job:
    def __init__(self):
        self.cancelled = threading.Event()
        self.peak_kib = 0
        self.process = None

    def cancel(self):
        self.cancelled.set()
        process = self.process
        if process is not None and process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def check(self):
        if self.cancelled.is_set():
            raise Cancelled('Cancelled')

    def download(self, directory, model=DEFAULT_MODEL, opener=urllib.request.urlopen):
        directory = private_dir(directory)
        self.check()
        info = MODELS[model]
        destination = directory / info['file']
        if valid_file(destination, info):
            return True
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=directory, prefix='.download-', delete=False) as stream:
                temp = Path(stream.name)
                digest = hashlib.sha256()
                size = 0
                with opener(info['url'], timeout=30) as response:
                    while chunk := response.read(65536):
                        self.check()
                        size += len(chunk)
                        if size > info['size']:
                            raise ValueError('Download exceeds expected size')
                        stream.write(chunk)
                        digest.update(chunk)
            if size != info['size'] or digest.hexdigest() != info['sha256']:
                raise ValueError('Download checksum mismatch')
            self.check()
            os.replace(temp, destination)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
        return True

    def sample_microphone(self, runtime, microphone=''):
        """Record a short WAV and release the recording process before reading it."""
        with tempfile.TemporaryDirectory(prefix='mic-test-', dir=private_dir(runtime)) as temporary:
            sample = Path(temporary) / 'sample.wav'
            command = recording_command(sample, microphone)
            self.check()
            process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       start_new_session=True)
            self.process = process
            try:
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    self.check()
                    if process.poll() is not None:
                        raise RuntimeError('Microphone recording stopped early')
                    time.sleep(0.1)
                process.send_signal(signal.SIGINT)
                process.wait(timeout=2)
                self.check()
                with wave.open(str(sample), 'rb') as recording:
                    if recording.getnframes() == 0:
                        raise ValueError('Empty recording')
                    values = array('h')
                    values.frombytes(recording.readframes(recording.getnframes()))
                    if sys.byteorder != 'little':
                        values.byteswap()
                peak = max(map(abs, values), default=0) / 32768
                return sample.read_bytes(), peak
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                self.process = None

    def play_sample(self, runtime, data):
        with tempfile.TemporaryDirectory(prefix='mic-play-', dir=private_dir(runtime)) as temporary:
            sample = Path(temporary) / 'sample.wav'
            sample.write_bytes(data)
            self.check()
            process = subprocess.Popen(['/usr/bin/pw-play', str(sample)], stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, start_new_session=True)
            self.process = process
            try:
                result = process.wait(timeout=12)
                self.check()
                if result:
                    raise RuntimeError('Sample playback failed')
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                self.process = None

    def transcribe(self, directory, audio, language='auto', model=DEFAULT_MODEL, on_cpu_retry=None, prompt=""):
        if language not in ('auto', 'en', 'es'):
            raise ValueError('Unsupported dictation language')
        if model not in MODELS or not ready(directory, model):
            raise ValueError('Download and verify the selected speech model first')
        if not engine_ready():
            raise RuntimeError('The Amanuensis speech engine is missing')
        with wave.open(str(audio), 'rb') as wav:
            if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (16000, 1, 2):
                raise ValueError('Expected mono 16 kHz PCM16 audio')
            if not wav.getnframes():
                return ''
            seconds = wav.getnframes() / wav.getframerate()
        model_path = Path(directory) / MODELS[model]['file']
        if not valid_file(model_path, MODELS[model]):
            raise ValueError('The selected speech model did not pass verification')
        cpu_threads = min(4, len(os.sched_getaffinity(0)))
        with tempfile.TemporaryDirectory(prefix='transcript-', dir=Path(audio).parent) as temp:
            output = Path(temp) / 'result'
            arguments = ['--model', str(model_path), '--file', str(audio),
                         '--language', language, '--threads', str(cpu_threads),
                         '--output-txt', '--output-file', str(output), '--no-prints',
                         '--suppress-nst']
            if prompt:
                arguments.extend(['--prompt', prompt])
            result_path = output.with_suffix('.txt')
            gpu = ENGINE_DIRECTORY / 'whisper-vulkan'
            if os.access(gpu, os.X_OK):
                try:
                    code = self.run_engine(gpu, arguments, timeout=45 + 2 * seconds)
                except (OSError, subprocess.TimeoutExpired):
                    code = 1
                if code == 0 and result_path.is_file():
                    return result_path.read_text().strip()
                # Exit 75 means the Vulkan backend found no compatible hardware.
                if code != 75 and on_cpu_retry is not None:
                    self.check()
                    on_cpu_retry()
                result_path.unlink(missing_ok=True)
            code = self.run_engine(cpu_engine(ENGINE_DIRECTORY), [*arguments, '--no-gpu'])
            if code or not result_path.is_file():
                raise RuntimeError('The local speech engine could not transcribe this recording')
            return result_path.read_text().strip()

    def compare(self, directory, runtime, sample, language, reference):
        results = []
        with tempfile.TemporaryDirectory(dir=private_dir(runtime)) as work:
            audio = Path(work) / 'sample.wav'
            audio.write_bytes(sample)
            for model, info in MODELS.items():
                if not ready(directory, model):
                    continue
                self.check()
                self.peak_kib = 0
                start = time.monotonic()
                try:
                    transcript = self.transcribe(directory, audio, language, model)
                except (OSError, RuntimeError, ValueError):
                    self.check()
                    results.append((info['label'], None))
                    continue
                elapsed = time.monotonic() - start
                results.append((info['label'], (elapsed, self.peak_kib, word_error_rate(reference, transcript), transcript)))
        return results

    def run_engine(self, executable, arguments, timeout=None):
        self.check()
        command = ['/usr/bin/nice', '-n', '10', str(executable), *arguments]
        environment = os.environ.copy()
        environment.pop('GGML_VK_VISIBLE_DEVICES', None)
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True, env=environment)
        self.process = process
        deadline = time.monotonic() + timeout if timeout is not None else None
        try:
            while True:
                self.check()
                try:
                    try:
                        status = Path(f'/proc/{process.pid}/status').read_text()
                        peak = re.search(r'^VmHWM:\s+(\d+)', status, re.M)
                        if peak:
                            self.peak_kib = max(self.peak_kib, int(peak[1]))
                    except OSError:
                        pass
                    code = process.wait(timeout=.2)
                    break
                except subprocess.TimeoutExpired:
                    if deadline is not None and time.monotonic() >= deadline:
                        raise
            self.check()
            return code
        finally:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            self.process = None


def microphone_sources(snapshot):
    """Keep capture sources only. The GUI never displays the full PipeWire graph."""
    sources = []
    seen = set()
    for node in snapshot:
        properties = (node.get('info') or {}).get('props') or {}
        name = properties.get('node.name')
        if properties.get('media.class') != 'Audio/Source' or not isinstance(name, str) or name in seen:
            continue
        seen.add(name)
        sources.append({'name': name, 'label': str(properties.get('node.description', name))})
    return sources


def preferences_path():
    base = Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home() / '.config')))
    return base / 'mighty/amanuensis.json'


def default_preferences(default_language=None):
    if default_language is not None:
        return {'language': default_language, 'microphone': '', 'model': DEFAULT_MODEL}
    language = (os.environ.get('LANGUAGE') or os.environ.get('LC_ALL') or
                os.environ.get('LC_MESSAGES') or os.environ.get('LANG') or '')
    primary = language.split(':', 1)[0].replace('-', '_').split('_', 1)[0]
    primary = primary.split('.', 1)[0].split('@', 1)[0].lower()
    return {'language': primary if primary in ('es', 'en') else 'auto', 'microphone': '', 'model': DEFAULT_MODEL}


def read_preferences(default_language=None):
    path = preferences_path()
    if not path.exists():
        return default_preferences(default_language)
    if any(parent.is_symlink() for parent in (path, *path.parents)) or path.stat().st_size > 4096:
        raise ValueError('Invalid Amanuensis preferences')
    data = json.loads(path.read_text())
    if data.get('language') not in ('auto', 'es', 'en') or not isinstance(data.get('microphone'), str):
        raise ValueError('Invalid Amanuensis preferences')
    if not isinstance(data.get('microphone_label', ''), str):
        raise ValueError('Invalid microphone label')
    if data.get('model') not in tuple(MODELS):
        data['model'] = DEFAULT_MODEL
    return data


def save_preferences(language, microphone, label='', model=DEFAULT_MODEL):
    if language not in ('auto', 'es', 'en') or not isinstance(microphone, str) or len(microphone) > 1024:
        raise ValueError('Invalid Amanuensis preferences')
    if not isinstance(label, str) or len(label) > 1024:
        raise ValueError('Invalid microphone label')
    if model not in MODELS:
        raise ValueError('Invalid dictation model')
    path = preferences_path()
    if any(parent.is_symlink() for parent in (path, *path.parents)):
        raise ValueError('Linked Amanuensis preferences refused')
    private_dir(path.parent)
    if path.is_symlink():
        raise ValueError('Linked Amanuensis preferences refused')
    fd, temporary = tempfile.mkstemp(prefix='.preferences-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            data = {'language': language, 'microphone': microphone, 'model': model}
            if label:
                data['microphone_label'] = label
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def vocabulary(text):
    """One term or source => replacement per line. Longest match wins once."""
    terms = []
    rules = {}
    if len(text) > 16000:
        raise ValueError('Dictionary too large')
    for line in text.splitlines():
        if not line.strip():
            continue
        source, separator, target = line.partition('=>')
        source = source.strip()
        target = target.strip() if separator else source
        if not source or not target or '=>' in target or '\0' in line:
            raise ValueError('Invalid dictionary entry')
        if separator:
            key = source.lower()
            if key in rules and rules[key] != target:
                raise ValueError('Conflicting corrections')
            rules[key] = target
        if target not in terms:
            terms.append(target)
    return ', '.join(terms)[:600], rules


def correct_text(text, rules):
    if not rules:
        return text
    alternatives = '|'.join(re.escape(key) for key in sorted(rules, key=len, reverse=True))
    return re.sub(r'(?<!\w)(?:' + alternatives + r')(?!\w)',
                  lambda match: rules.get(match[0].lower(), match[0]), text, flags=re.I)


def dictionary_path():
    return preferences_path().with_name('amanuensis-dictionary.txt')


def read_dictionary():
    path = dictionary_path()
    if not path.exists():
        return ''
    if path.is_symlink() or path.stat().st_size > 64000:
        raise ValueError('Invalid dictionary file')
    text = path.read_text()
    vocabulary(text)
    return text


def save_dictionary(text):
    vocabulary(text)
    path = dictionary_path()
    if any(parent.is_symlink() for parent in (path, *path.parents)):
        raise ValueError('Linked dictionary refused')
    private_dir(path.parent)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(text)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def word_error_rate(reference, transcript):
    expected = re.findall(r'\w+', reference.casefold())
    if not expected:
        return None
    distances = list(range(len(expected) + 1))
    for word in re.findall(r'\w+', transcript.casefold()):
        row = [distances[0] + 1]
        for index, target in enumerate(expected):
            row.append(min(row[-1] + 1, distances[index + 1] + 1,
                           distances[index] + (word != target)))
        distances = row
    return 100 * distances[-1] / len(expected)
