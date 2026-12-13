#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a standalone Cinnamon/X11 package without installing on the host."""
import argparse
import hashlib
from importlib import import_module
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = '0.3.0-1+cinnamon1'
README = '''Amanuensis Cinnamon — edición Alpha para X11
Para Linux Mint 22.3 Cinnamon con sesión X11.

Instalar desde la carpeta del paquete:
  sudo apt install ./amanuensis_0.3.0-1+cinnamon1_amd64.deb

Después, con tu usuario, sin sudo:
  amanuensis-setup --replace-show-desktop

Abrí Amanuensis desde el menú y descargá Large v3 Turbo Q5 (547 MiB), el
modelo recomendado. Turbo (1,5 GiB) y Large v3 (2,9 GiB) son opcionales.
Elegí Español o English y el micrófono. Volvé a tu aplicación y usá Super+D
para empezar a dictar. Repetí Super+D para detener e insertar el texto.
Las notificaciones informan el estado. Si falla la GPU, Amanuensis reintenta
con CPU usando la misma grabación. Para cancelar:
  amanuensis --cancel

En Cinnamon/X11 la integración viene con el paquete. No requiere la extensión
Amanuensis Input de GNOME. El adaptador conserva el destino mientras dictás.
Si detecta un cambio de foco, muestra el texto para revisarlo y copiarlo.
Los saltos de línea se convierten en espacios, también al dictar en Terminal.
Esta edición usa el portapapeles para pegar y conserva allí la última transcripción.
Esta edición Alpha se debe comprobar con el micrófono y aplicaciones habituales.
Sesiones Wayland quedan fuera del alcance de este paquete.

El instalador de paquetes no modifica atajos personales. amanuensis-setup
registra Super+D y avisa si encuentra un conflicto. La opción
--replace-show-desktop libera Super+D de Mostrar escritorio en Cinnamon.
Podés reasignar Mostrar escritorio en Preferencias → Teclado → Atajos. Para quitar el atajo,
abrí Preferencias → Teclado → Atajos → Atajos personalizados y eliminá Amanuensis.

Whisper y whisper.cpp usan licencia MIT. La descarga del modelo requiere
confirmación y se verifica por SHA-256. Interfaz y adaptador GPL-3.0-or-later.
El audio se procesa en tu equipo.
'''


def package(output, archive=None, engine_dir=None):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='amanuensis-cinnamon-') as tmp:
        work = Path(tmp)
        stage = work / 'package'
        if engine_dir is None:
            engine_dir = work / 'engine'
            import_module('build-dictation-engine').build_engine(engine_dir, archive)
        app = stage/'usr/share/amanuensis'
        app.mkdir(parents=True)
        source = ROOT/'app/dictation'
        for name in ('core.py', 'engine-lock.json'):
            shutil.copy2(source/name, app/name)
        engines = app / 'engine'
        engines.mkdir()
        for name in ('whisper-cpu', 'whisper-cpu-avx2', 'whisper-vulkan', 'LICENSE.whisper.cpp'):
            destination = engines / name
            shutil.copy2(engine_dir / name, destination)
            destination.chmod(0o755 if name.startswith('whisper-') else 0o644)
        shutil.copy2(source/'mint_input_bridge.py', app/'input_bridge.py')
        gui = (source/'gui.py').read_text()
        replacements = {
            "application_id='org.mighty.Dictation'": "application_id='org.mighty.Dictation.Cinnamon'",
            "                notification = Gio.Notification.new(title)\n                if model != DEFAULT_MODEL:\n                    notification.set_body(advice)\n                self.get_application().send_notification('dictation-cpu-retry', notification)":
                "                self.bridge.notify(title if model == DEFAULT_MODEL else f'{title} {advice}', replace=False)",
            "DEFAULT_LANGUAGE = 'es'": "DEFAULT_LANGUAGE = None",
            "['/usr/bin/gnome-control-center', 'sound']": "['/usr/bin/cinnamon-settings', 'sound']",
            'Independent GNOME integration for Mighty. Version ': 'Cinnamon/X11 integration · Alpha. Version ',
            'Integración independiente con GNOME para Mighty. Versión ': 'Integración Cinnamon/X11 · Alpha. Versión ',
            'Application dictation needs Amanuensis Input. Enable it with the button below or in Extensions.': 'This Alpha edition requires Cinnamon on X11, xdotool and xclip. Check the installed dependencies.',
            'El dictado en aplicaciones necesita Amanuensis Input. Activala con el botón de abajo o en Extensiones.': 'Esta edición Alpha requiere Cinnamon con X11, xdotool y xclip. Revisá las dependencias instaladas.',
            'self.integration.set_visible(not available)': 'self.integration.set_visible(False)',
            'Enable Amanuensis Input when prompted.': 'Cinnamon/X11 integration is included in this package.',
            'Activá Amanuensis Input cuando se solicite.': 'La integración Cinnamon/X11 viene con este paquete.',
            'The panel indicator lets you cancel.': 'Notifications show the state. Run amanuensis --cancel to cancel.',
            'El indicador del panel permite cancelar.': 'Las notificaciones muestran el estado. Ejecutá amanuensis --cancel para cancelar.',
        }
        for old, new in replacements.items():
            if old not in gui:
                raise ValueError('Review GUI adaptation: ' + old)
            gui = gui.replace(old, new)
        (app/'gui.py').write_text(gui)
        binary = stage/'usr/bin'
        binary.mkdir(parents=True)
        (binary/'amanuensis').write_text('#!/bin/sh\nexec /usr/bin/python3 /usr/share/amanuensis/gui.py "$@"\n')
        shutil.copy2(source/'mint_setup.py', binary/'amanuensis-setup')
        for path in binary.iterdir():
            path.chmod(0o755)
        desktop = stage/'usr/share/applications/amanuensis.desktop'
        desktop.parent.mkdir(parents=True)
        desktop.write_text('''[Desktop Entry]
Type=Application
Name=Amanuensis
Comment=Local English and Spanish dictation · Cinnamon Alpha
Comment[es]=Dictado local en inglés y español · Cinnamon Alpha
Exec=/usr/bin/amanuensis
Icon=mighty-amanuensis
Terminal=false
Categories=Utility;Accessibility;
StartupNotify=true
''')
        for size in (16, 24, 32, 48, 64, 128, 256, 512):
            icon = stage/f'usr/share/icons/hicolor/{size}x{size}/apps/mighty-amanuensis.png'
            icon.parent.mkdir(parents=True)
            shutil.copy2(ROOT/f'assets/branding/apps/amanuensis-b2/mighty-amanuensis-{size}.png', icon)
        doc = stage/'usr/share/doc/amanuensis'
        doc.mkdir(parents=True)
        (doc/'README.es.txt').write_text(README)
        shutil.copy2(ROOT/'LICENSE', doc/'copyright')
        control = stage/'DEBIAN'
        control.mkdir()
        (control/'control').write_text(f'''Package: amanuensis
Version: {VERSION}
Architecture: amd64
Maintainer: Mighty Project <mighty@localhost>
Section: utils
Priority: optional
Installed-Size: {sum(p.stat().st_size for p in stage.rglob('*') if p.is_file()) // 1024 + 1}
Depends: python3 (>= 3.11), python3-gi, python3-xlib, gir1.2-gtk-4.0, gir1.2-adw-1 (>= 1.2), pipewire-bin, xdotool, xclip, cinnamon, libgomp1, libstdc++6, libnotify-bin
Recommends: libvulkan1, mesa-vulkan-drivers
Description: Local English and Spanish dictation for Cinnamon/X11 (Alpha)
 GTK interface for local Whisper dictation. Download the speech model
 on first use. Register Super+D using amanuensis-setup as your desktop user.
''')
        target = output/f'amanuensis_{VERSION}_amd64.deb'
        for path in stage.rglob('*'):
            path.chmod(0o755 if path.is_dir() or path.stat().st_mode & 0o111 else 0o644)
        subprocess.run(['dpkg-deb', '--root-owner-group', '--build', str(stage), str(target)], check=True)
        subprocess.run(['dpkg-deb', '--info', str(target)], check=True)
    (output/'README-CINNAMON.txt').write_text(README)
    sources = ['LICENSE', 'scripts/package-amanuensis-cinnamon.py', 'app/dictation/core.py',
               'app/dictation/gui.py', 'app/dictation/engine-lock.json',
               'app/dictation/mint_input_bridge.py', 'app/dictation/mint_setup.py',
               'scripts/build-dictation-engine.py']
    sources += [str(path.relative_to(ROOT)) for path in (ROOT/'assets/branding/apps/amanuensis-b2').glob('*.png')]
    sources += ['assets/branding/apps/amanuensis-b2/README.md']
    with tarfile.open(output/f'amanuensis_{VERSION}_sources.tar.gz', 'w:gz') as archive:
        for name in sources:
            archive.add(ROOT/name, arcname='amanuensis-source/'+name)
    lines = [hashlib.sha256(path.read_bytes()).hexdigest() + '  ' + path.name
             for path in sorted(output.iterdir()) if path.is_file() and path.name != 'SHA256SUMS']
    (output/'SHA256SUMS').write_text('\n'.join(lines) + '\n')
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT/'output/amanuensis-cinnamon')
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--engine-dir', type=Path)
    options = parser.parse_args()
    print(package(options.output, options.archive, options.engine_dir))
