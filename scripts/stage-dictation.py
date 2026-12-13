#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage the GNOME dictation application and optional built engines."""
import argparse
from pathlib import Path
import shutil
ROOT=Path(__file__).resolve().parents[1]

def stage(target, engine_dir=None):
    target=Path(target).absolute()
    if target.resolve()==Path('/') or any(p.is_symlink() for p in [target,*target.parents]):
        raise ValueError('Separate staging root required')
    directory=target/'usr/local/share/mighty/dictation'
    if any(p.is_symlink() for p in [directory,*directory.parents]):raise ValueError('Linked staging directory refused')
    directory.mkdir(parents=True,exist_ok=True)
    for name in ['core.py','gui.py','input_bridge.py','engine-lock.json','README.md']:
        dest=directory/name
        if dest.is_symlink():raise ValueError('Linked staging file refused')
        shutil.copyfile(ROOT/'app/dictation'/name,dest)
    if engine_dir is not None:
        engines = directory / 'engine'
        if engines.is_symlink():
            raise ValueError('Linked engine staging directory refused')
        engines.mkdir(exist_ok=True)
        for name in ('whisper-cpu', 'whisper-cpu-avx2', 'whisper-vulkan', 'LICENSE.whisper.cpp'):
            if (engines / name).is_symlink():
                raise ValueError('Linked engine staging file refused')
            shutil.copy2(Path(engine_dir) / name, engines / name)
    extension=target/'usr/share/gnome-shell/extensions/mighty-dictation@mighty.local'
    if any(p.is_symlink() for p in [extension,*extension.parents]):
        raise ValueError('Linked extension directory refused')
    extension.mkdir(parents=True,exist_ok=True)
    for name in ['extension.js','metadata.json']:
        if (extension/name).is_symlink():raise ValueError('Linked extension file refused')
        shutil.copyfile(ROOT/'app/dictation/gnome-extension'/name,extension/name)
    shutil.copyfile(ROOT/'assets/desktop-choices/licenses/kora.txt',extension/'COPYING')
    launcher=target/'usr/local/bin/mighty-dictation'
    if any(p.is_symlink() for p in launcher.parents):raise ValueError('Linked launcher directory refused')
    launcher.parent.mkdir(parents=True,exist_ok=True)
    if launcher.is_symlink():raise ValueError('Linked launcher refused')
    launcher.write_text('#!/bin/sh\nexec /usr/bin/python3 /usr/local/share/mighty/dictation/gui.py "$@"\n')
    launcher.chmod(0o755)
    desktop=target/'usr/share/applications/org.mighty.Dictation.desktop'
    if any(p.is_symlink() for p in desktop.parents):raise ValueError('Linked desktop directory refused')
    desktop.parent.mkdir(parents=True,exist_ok=True)
    if desktop.is_symlink():raise ValueError('Linked desktop file refused')
    desktop.write_text('''[Desktop Entry]
Type=Application
Name=Amanuensis
Name[es]=Amanuensis
Comment=Dictate locally with Whisper
Comment[es]=Dictá localmente con Whisper
Exec=/usr/local/bin/mighty-dictation
Icon=mighty-amanuensis
Terminal=false
Categories=Utility;Accessibility;
StartupNotify=true
''')
if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', type=Path, required=True)
    parser.add_argument('--engine-dir', type=Path)
    options = parser.parse_args()
    stage(options.target, options.engine_dir)
