# SPDX-License-Identifier: GPL-3.0-or-later
"""Dictation integrity and cancellation with invented data only."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import wave

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('dictation_core',ROOT/'app/dictation/core.py')
core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)


def info(data):return {'size':len(data),'sha256':hashlib.sha256(data).hexdigest(),'url':'https://example.invalid/fixture'}


class Dictation(unittest.TestCase):
    def test_dictionary_and_model_comparison(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, XDG_CONFIG_HOME=tmp):
            core.save_dictionary('Nautilus\nM Y T => Mighty\nMYT => Mighty')
            prompt, rules = core.vocabulary(core.read_dictionary())
            self.assertEqual(prompt, 'Nautilus, Mighty')
            self.assertEqual(core.correct_text('myt, M Y T y MYTOS', rules), 'Mighty, Mighty y MYTOS')
            self.assertRaises(ValueError, core.save_dictionary, 'a => b\nA => c')
            self.assertEqual(core.word_error_rate('Hola, mundo', 'hola'), 50)
            self.assertIsNone(core.word_error_rate('', 'hola'))
            with patch.object(core, 'ready', return_value=True), patch.object(core.Job, 'transcribe', return_value='hola'):
                rows = core.Job().compare(tmp, tmp, b'test', 'es', 'Hola')
                self.assertEqual(len(rows), len(core.MODELS))
                self.assertTrue(all(result[2] == 0 for _, result in rows))
                self.assertFalse(list(Path(tmp).glob('*/sample.wav')))

    def test_mighty_spanish_default_respects_saved_language(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {'LANG': 'en_US.UTF-8', 'XDG_CONFIG_HOME': directory}, clear=True):
                self.assertEqual(core.read_preferences(default_language='es')['language'], 'es')
                core.save_preferences('en', '')
                self.assertEqual(core.read_preferences(default_language='es')['language'], 'en')

    def test_first_use_follows_system_language_with_supported_fallback(self):
        cases = [({'LANG': 'es_AR.UTF-8'}, 'es'),
                 ({'LANG': 'en_US.UTF-8'}, 'en'),
                 ({'LANG': 'fr_FR.UTF-8'}, 'auto'),
                 ({'LANG': 'en_US.UTF-8', 'LANGUAGE': 'es:en'}, 'es'),
                 ({'LANG': 'en_US.UTF-8', 'LC_MESSAGES': 'es_ES.UTF-8'}, 'es'),
                 ({'LANG': 'es_AR.UTF-8', 'LC_ALL': 'en_GB.UTF-8'}, 'en'),
                 ({'LANG': 'es-MX'}, 'es'), ({'LANG': 'C.UTF-8'}, 'auto')]
        for environment, expected in cases:
            with self.subTest(environment=environment), tempfile.TemporaryDirectory() as directory:
                with patch.dict(os.environ, {**environment, 'XDG_CONFIG_HOME': directory}, clear=True):
                    self.assertEqual(core.read_preferences()['language'], expected)

    def test_saved_choice_overrides_the_system_default_including_auto(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {'LANG': 'es_AR.UTF-8', 'XDG_CONFIG_HOME': directory}, clear=True):
                self.assertEqual(core.read_preferences()['language'], 'es')
                for choice in ('en', 'auto', 'es'):
                    core.save_preferences(choice, '')
                    self.assertEqual(core.read_preferences()['language'], choice)

    def test_legacy_preferences_keep_language_and_microphone(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'XDG_CONFIG_HOME': temp}):
            path = core.preferences_path()
            path.parent.mkdir()
            path.write_text('{"language":"en","microphone":"mic","microphone_label":"USB"}')
            self.assertEqual(core.read_preferences(), {
                'language': 'en', 'microphone': 'mic', 'microphone_label': 'USB',
                'model': 'turbo-q5',
            })
            core.save_preferences('en', 'mic', 'USB', 'large')
            self.assertEqual(core.read_preferences()['model'], 'large')

    def test_model_download_verifies_bytes_and_cleans_partial_download(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            path = directory / 'model.bin'
            path.write_bytes(b'old')
            model = {core.DEFAULT_MODEL: {**info(b'expected'), 'file': path.name}}
            with patch.object(core, 'MODELS', model):
                with self.assertRaises(ValueError):
                    core.Job().download(directory, opener=lambda *args, **kwargs: io.BytesIO(b'invalid!'))
                self.assertEqual(path.read_bytes(), b'old')
                self.assertEqual(list(directory.iterdir()), [path])
                job = core.Job()
                job.cancel()
                with self.assertRaises(core.Cancelled):
                    job.download(directory, opener=lambda *args, **kwargs: self.fail('network called'))
                core.Job().download(directory, opener=lambda *args, **kwargs: io.BytesIO(b'expected'))
                self.assertTrue(core.ready(directory))
                path.write_bytes(b'changed!')
                self.assertFalse(core.valid_file(path, model[core.DEFAULT_MODEL]))

    def audio(self, directory):
        path = directory / 'voice.wav'
        with wave.open(str(path), 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(b'\0' * 32000)
        return path

    def engine(self, directory, name, script):
        path = directory / name
        path.write_text('#!/bin/sh\n' + script + '\n')
        path.chmod(0o700)

    def test_gpu_success_unavailable_and_retry(self):
        for code, expected, retried in (
            (0, 'GPU', False), (75, 'CPU', False), (1, 'CPU', True),
        ):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp)
                audio = self.audio(directory)
                result = """while [ "$1" != --output-file ]; do shift; done
output="$2.txt"
shift 2
"""
                self.engine(directory, "whisper-vulkan", result + f'printf GPU > "$output"; exit {code}')
                self.engine(directory, 'whisper-cpu', result + """
test "$3" = --no-gpu && test ! -e "$output" && printf CPU > "$output"
""")
                retry = []
                with patch.object(core, 'ENGINE_DIRECTORY', directory), patch.object(core, 'ready', return_value=True), patch.object(core, 'valid_file', return_value=True):
                    actual = core.Job().transcribe(directory, audio, 'es', 'large',
                                                   on_cpu_retry=lambda: retry.append(True))
                self.assertEqual(actual, expected)
                self.assertEqual(retry, [True] if retried else [])
                self.assertFalse(list(directory.glob('transcript-*')))

    def test_cancel_terminates_gpu_without_retrying_cpu(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            audio = self.audio(directory)
            self.engine(directory, 'whisper-vulkan', 'sleep 20')
            self.engine(directory, 'whisper-cpu', 'exit 1')
            job = core.Job()
            errors = []
            retry = []
            def run():
                try:
                    job.transcribe(directory, audio, on_cpu_retry=lambda: retry.append(True))
                except Exception as error:
                    errors.append(error)
            with patch.object(core, 'ENGINE_DIRECTORY', directory), patch.object(core, 'ready', return_value=True), patch.object(core, 'valid_file', return_value=True):
                thread = threading.Thread(target=run)
                thread.start()
                deadline = time.monotonic() + 2
                while job.process is None and time.monotonic() < deadline:
                    time.sleep(.01)
                job.cancel()
                thread.join(timeout=3)
            self.assertFalse(thread.is_alive())
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], core.Cancelled)
            self.assertFalse(retry)

    def test_staging_never_bundles_model_or_runs_installers(self):
        spec=importlib.util.spec_from_file_location('stage_dictation',ROOT/'scripts/stage-dictation.py')
        stage=importlib.util.module_from_spec(spec);spec.loader.exec_module(stage)
        with tempfile.TemporaryDirectory() as temp:
            stage.stage(temp)
            self.assertTrue((Path(temp)/'usr/local/bin/mighty-dictation').is_file())
            self.assertFalse(list(Path(temp).rglob('ggml-*.bin')))
        with self.assertRaises(ValueError):stage.stage('/')
