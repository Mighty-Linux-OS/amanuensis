#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Register Amanuensis in the invoking user's Cinnamon shortcuts."""
import argparse
import os
import re
from gi.repository import Gio


def accelerator(value):
    return value.lower().replace('<mod4>', '<super>').replace('<primary>', '<control>')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--replace-show-desktop', action='store_true',
                        help='Use Super+D for dictation instead of Cinnamon Show Desktop')
    options = parser.parse_args()
    if os.geteuid() == 0:
        raise SystemExit('Ejecutá amanuensis-setup con tu usuario, sin sudo.')
    if 'cinnamon' not in os.environ.get('XDG_CURRENT_DESKTOP', '').lower() or os.environ.get('XDG_SESSION_TYPE') != 'x11':
        raise SystemExit('Esta edición requiere Cinnamon con sesión X11.')
    source = Gio.SettingsSchemaSource.get_default()
    root = Gio.Settings.new('org.cinnamon.desktop.keybindings')
    children = root.get_strv('custom-list')
    name = 'amanuensis'
    path = '/org/cinnamon/desktop/keybindings/custom-keybindings/'
    target = Gio.Settings.new_with_path('org.cinnamon.desktop.keybindings.custom-keybinding', path + name + '/')
    if name in children and target.get_string('command') != '/usr/bin/amanuensis --toggle':
        raise SystemExit('Ya existe otro atajo llamado amanuensis. Revisalo en Ajustes del teclado.')
    conflicts = []
    desktop = Gio.Settings.new('org.cinnamon.desktop.keybindings.wm')
    previous_desktop = desktop.get_strv('show-desktop')
    schemas, _ = source.list_schemas(True)
    for schema in schemas:
        if schema.startswith('org.cinnamon.desktop.keybindings'):
            settings = Gio.Settings.new(schema)
            for key in settings.props.settings_schema.list_keys():
                value = settings.get_value(key).unpack()
                if isinstance(value, list) and any(isinstance(v, str) and accelerator(v) == '<super>d' for v in value):
                    if not (options.replace_show_desktop and schema == 'org.cinnamon.desktop.keybindings.wm' and key == 'show-desktop'):
                        conflicts.append(schema + '.' + key)
    for child in children:
        if child == name or not re.fullmatch(r'[A-Za-z0-9_-]+', child):
            continue
        settings = Gio.Settings.new_with_path('org.cinnamon.desktop.keybindings.custom-keybinding', path + child + '/')
        if any(accelerator(value) == '<super>d' for value in settings.get_strv('binding')):
            conflicts.append(settings.get_string('name') or child)
    if conflicts:
        raise SystemExit('Super+D ya está asignado a ' + ', '.join(conflicts) + '. Liberalo en Teclado → Atajos. Para reemplazar solo Mostrar escritorio, ejecutá amanuensis-setup --replace-show-desktop.')
    if not root.is_writable('custom-list') or any(not target.is_writable(key) for key in ('name', 'command', 'binding')):
        raise SystemExit('Los atajos están bloqueados para este usuario.')
    if options.replace_show_desktop and not desktop.is_writable('show-desktop'):
        raise SystemExit('El atajo de Mostrar escritorio está bloqueado.')
    if options.replace_show_desktop:
        desktop.set_strv('show-desktop', [value for value in previous_desktop if accelerator(value) != '<super>d'])
    target.delay()
    target.set_string('name', 'Amanuensis')
    target.set_string('command', '/usr/bin/amanuensis --toggle')
    target.set_strv('binding', ['<Super>d'])
    target.apply()
    if name not in children:
        root.set_strv('custom-list', [*children, name])
    Gio.Settings.sync()
    if options.replace_show_desktop and any(accelerator(value) == '<super>d' for value in previous_desktop):
        print('Super+D ahora pertenece a Amanuensis. Podés asignar otra combinación a Mostrar escritorio en Teclado → Atajos.')
    print('Super+D configurado. Abrí Amanuensis y descargá el modelo de voz. Después dictá en tu aplicación con Super+D.')


if __name__ == '__main__':
    main()
