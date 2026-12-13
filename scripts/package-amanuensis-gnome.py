#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the GNOME package without installing it on the host."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

from importlib import import_module

build_engine = import_module('build-dictation-engine').build_engine
stage = import_module('stage-dictation').stage
ROOT = Path(__file__).resolve().parents[1]
VERSION = '0.3.0-1'


def package(output, archive=None, engine_dir=None):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    target = output / f'amanuensis-gnome_{VERSION}_amd64.deb'
    with tempfile.TemporaryDirectory(prefix='amanuensis-gnome-') as temporary:
        work = Path(temporary)
        if engine_dir is None:
            engine_dir = work / 'engine'
            build_engine(engine_dir, archive)
        root = work / 'package'
        stage(root, engine_dir=engine_dir)
        for icon in (ROOT / 'assets/branding/apps/amanuensis-b2').glob('mighty-amanuensis-*.png'):
            size = icon.stem.rsplit('-', 1)[1]
            destination = root / f'usr/share/icons/hicolor/{size}x{size}/apps/mighty-amanuensis.png'
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(icon, destination)
        docs = root / 'usr/share/doc/amanuensis-gnome'
        docs.mkdir(parents=True)
        shutil.copy2(ROOT / 'LICENSE', docs / 'copyright')
        control = root / 'DEBIAN'
        control.mkdir()
        (control / 'control').write_text(f'''Package: amanuensis-gnome
Version: {VERSION}
Architecture: amd64
Maintainer: Mighty Project <mighty@localhost>
Section: utils
Priority: optional
Depends: python3 (>= 3.11), python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1 (>= 1.2), gnome-shell (>= 48), pipewire-bin, libstdc++6, libgomp1
Recommends: libvulkan1, mesa-vulkan-drivers
Description: Local English and Spanish dictation for GNOME
 Amanuensis transcribes microphone recordings with Whisper and inserts
 text in the active application using its GNOME Shell extension.
''')
        for path in root.rglob('*'):
            path.chmod(0o755 if path.is_dir() or path.stat().st_mode & 0o111 else 0o644)
        subprocess.run(['dpkg-deb', '--root-owner-group', '--build', str(root), str(target)], check=True)
    sources = output / f'amanuensis-gnome_{VERSION}_sources.tar.gz'
    with tarfile.open(sources, 'w:gz') as bundle:
        for name in ('LICENSE', 'app/dictation', 'scripts/stage-dictation.py',
                     'scripts/build-dictation-engine.py', 'scripts/package-amanuensis-gnome.py',
                     'assets/branding/apps/amanuensis-b2', 'assets/desktop-choices/licenses/kora.txt'):
            bundle.add(ROOT / name, arcname='amanuensis-source/' + name,
                       filter=lambda info: None if ('__pycache__' in info.name or
                                                   Path(info.name).name.startswith('mint_') or
                                                   info.name.endswith('.bak')) else info)
        license_path = Path('/usr/share/common-licenses/GPL-3')
        bundle.add(license_path, arcname='amanuensis-source/COPYING')
    with (output / 'SHA256SUMS').open('w') as sums:
        for path in (target, sources):
            with path.open('rb') as stream:
                sums.write(f"{hashlib.file_digest(stream, 'sha256').hexdigest()}  {path.name}\n")
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--engine-dir', type=Path)
    options = parser.parse_args()
    print(package(options.output, options.archive, options.engine_dir))
