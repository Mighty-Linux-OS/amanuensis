#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build pinned whisper.cpp executables for the Amanuensis packages."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ENGINE = json.loads((ROOT / 'app/dictation/engine-lock.json').read_text())['engine']


def replace_source(path, original, replacement):
    text = path.read_text()
    if text.count(original) != 1:
        raise ValueError(f'Unexpected upstream source in {path.name}')
    path.write_text(text.replace(original, replacement))


def build_engine(output, archive=None):
    output = Path(output).resolve()
    with tempfile.TemporaryDirectory(prefix='amanuensis-engine-') as temporary:
        work = Path(temporary)
        if archive is None:
            archive = work / 'source.tar.gz'
            subprocess.run(['curl', '--fail', '--location', '--silent', '--show-error',
                            '--retry', '2', '--output', str(archive), ENGINE['url']], check=True)
        with Path(archive).open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != ENGINE['sha256']:
                raise ValueError('Unexpected whisper.cpp source checksum')
            stream.seek(0)
            with tarfile.open(fileobj=stream) as source_archive:
                source_archive.extractall(work / 'source', filter='data')
        source, = (work / 'source').iterdir()
        # Report hardware absence before opening the model. A separate CPU
        # process handles Vulkan loader failures and device errors.
        replace_source(source / 'examples/cli/cli.cpp', '    // remove non-existent files',
                       '''    if (params.use_gpu &&
        !ggml_backend_dev_by_type(GGML_BACKEND_DEVICE_TYPE_GPU) &&
        !ggml_backend_dev_by_type(GGML_BACKEND_DEVICE_TYPE_IGPU)) {
        return 75;
    }

    // remove non-existent files''')
        replace_source(source / 'src/whisper.cpp',
                       '        result.push_back(backend_gpu);\n    }',
                       '''        result.push_back(backend_gpu);
    } else if (params.use_gpu) {
        throw std::runtime_error("failed to initialize requested GPU");
    }''')
        # Vulkan enumeration may otherwise select an unsupported non-CPU
        # device after rejecting it in its normal compatibility checks.
        vulkan = source / 'ggml/src/ggml-vulkan/ggml-vulkan.cpp'
        text = vulkan.read_text()
        start = text.index('        // If no GPUs found, fall back')
        end = text.index('        if (vk_instance.device_indices.empty()) {\n            GGML_LOG_INFO', start)
        vulkan.write_text(text[:start] + text[end:])
        output.mkdir(parents=True, exist_ok=True)
        for name, vulkan_enabled, avx2_enabled in (
            ('cpu', 'OFF', 'OFF'), ('cpu-avx2', 'OFF', 'ON'), ('vulkan', 'ON', 'OFF'),
        ):
            build = work / name
            cpu_options = [f'-DGGML_{feature}={avx2_enabled}'
                           for feature in ('AVX', 'AVX2', 'BMI2', 'FMA', 'F16C', 'SSE42')]
            subprocess.run(['cmake', '-S', str(source), '-B', str(build),
                            '-DCMAKE_BUILD_TYPE=Release', '-DBUILD_SHARED_LIBS=OFF',
                            '-DGGML_NATIVE=OFF', *cpu_options, f'-DGGML_VULKAN={vulkan_enabled}',
                            '-DWHISPER_BUILD_TESTS=OFF', '-DWHISPER_BUILD_SERVER=OFF'], check=True)
            subprocess.run(['cmake', '--build', str(build), '--target', 'whisper-cli',
                            '--parallel', str(min(4, len(os.sched_getaffinity(0))))], check=True)
        for name in ('cpu', 'cpu-avx2', 'vulkan'):
            binary = work / name / 'bin/whisper-cli'
            target = output / f'whisper-{name}'
            temporary = output / f'.whisper-{name}.new'
            shutil.copy2(binary, temporary)
            temporary.chmod(0o755)
            temporary.replace(target)
        shutil.copy2(source / 'LICENSE', output / 'LICENSE.whisper.cpp')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--archive', type=Path)
    options = parser.parse_args()
    build_engine(options.output, options.archive)
