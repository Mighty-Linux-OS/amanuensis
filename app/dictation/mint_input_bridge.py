# SPDX-License-Identifier: GPL-3.0-or-later
"""Cinnamon/X11 adapter for the standalone Cinnamon package."""
import os
import secrets
import shutil
import subprocess


class InputBridge:
    def __init__(self):
        if os.environ.get('XDG_SESSION_TYPE') != 'x11' or 'cinnamon' not in os.environ.get('XDG_CURRENT_DESKTOP', '').lower():
            raise RuntimeError('This package requires Cinnamon on X11')
        from Xlib.display import Display
        self.display = Display()
        self.target = None
        self.valid = False
        self.watch = None
        self.notification = None

    def available(self):
        return all(shutil.which(name) for name in ('xdotool', 'xclip'))

    def focus(self):
        root = self.display.screen().root
        active = root.get_full_property(self.display.intern_atom('_NET_ACTIVE_WINDOW'), 0)
        focused = self.display.get_input_focus().focus
        if active is None or not len(active.value) or not hasattr(focused, 'id'):
            raise RuntimeError('No text destination')
        return int(active.value[0]), focused.id

    def observe(self):
        try:
            self.valid = self.valid and self.focus() == self.target['focus']
        except Exception:
            self.valid = False
        return True

    def notify(self, message, *, replace=True):
        if not shutil.which('notify-send'):
            return
        command = ['notify-send', '--app-name=Amanuensis', '--icon=mighty-amanuensis', '--print-id']
        if replace and self.notification:
            command.append('--replace-id=' + self.notification)
        try:
            result = subprocess.run([*command, 'Amanuensis', message], capture_output=True,
                                    text=True, timeout=3, check=False)
            if replace and result.returncode == 0 and result.stdout.strip().isdigit():
                self.notification = result.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass

    def begin(self):
        from gi.repository import GLib
        if not self.available():
            raise RuntimeError('Install xdotool and xclip')
        active, focused = self.focus()
        window = self.display.create_resource_object('window', active)
        token = secrets.token_urlsafe(24)
        self.target = {'token': token, 'focus': (active, focused),
                       'class': ' '.join(window.get_wm_class() or ()).lower()}
        self.valid = True
        self.watch = GLib.timeout_add(100, self.observe)
        self.notify('Super+D para detener / Super+D to stop. Cancelar / Cancel: amanuensis --cancel')
        return token

    def processing(self, token):
        if self.target and token == self.target['token']:
            self.observe()
            self.notify('Transcribiendo / Transcribing…')

    def finish(self):
        from gi.repository import GLib
        if self.watch is not None:
            GLib.source_remove(self.watch)
            self.watch = None
        self.target = None
        self.valid = False

    def commit(self, token, text):
        if not self.target or token != self.target['token']:
            return False
        self.observe()
        valid = self.valid
        destination = self.target['focus']
        window_class = self.target['class']
        self.finish()
        if not valid:
            self.notify('Revisá el texto en Amanuensis / Review the text in Amanuensis')
            return False
        # Keep dictation as editable text, including in terminal command lines.
        text = ' '.join(''.join(c if c.isprintable() else ' ' for c in text).split())
        if not text:
            return False
        # Clipboard transfer preserves accented characters independently of the X keymap.
        subprocess.run(['xclip', '-selection', 'clipboard', '-in'], input=text, text=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=True)
        if self.focus() != destination:
            return False
        terminal_names = ('terminal', 'terminator', 'tilix', 'konsole', 'xterm', 'kitty',
                          'alacritty', 'wezterm', 'guake', 'tilda', 'sakura', 'terminology')
        key = 'ctrl+shift+v' if any(name in window_class for name in terminal_names) else 'ctrl+v'
        result = subprocess.run(['xdotool', 'key', '--clearmodifiers', key],
                                capture_output=True, timeout=5, check=False)
        self.notify('Dictado terminado / Dictation finished')
        return result.returncode == 0

    def cancel(self, token):
        if self.target and token == self.target['token']:
            self.finish()
            self.notify('Dictado cancelado / Dictation cancelled')
