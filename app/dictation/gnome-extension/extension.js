// SPDX-License-Identifier: GPL-3.0-or-later
// Original Mighty integration. Uses GNOME 48 input APIs, as does its OSK.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import St from 'gi://St';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const INTERFACE = `<node><interface name="org.mighty.Dictation">
  <method name="Begin"><arg type="s" direction="out"/></method>
  <method name="Commit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="b" direction="out"/></method>
  <method name="Processing"><arg type="s" direction="in"/></method>
  <method name="Cancel"><arg type="s" direction="in"/></method>
</interface></node>`;

export default class MightyDictationInput extends Extension {
    enable() {
        this._indicator = new PanelMenu.Button(0, 'Amanuensis');
        this._icon = new St.Icon({icon_name: 'audio-input-microphone-symbolic', style_class: 'system-status-icon'});
        this._indicator.add_child(this._icon);
        const cancel = new PopupMenu.PopupMenuItem('Cancel dictation');
        cancel.connect('activate', () => {
            const localLauncher = GLib.build_filenamev([GLib.get_home_dir(), '.local', 'bin', 'mighty-dictation']);
            const launcher = GLib.file_test(localLauncher, GLib.FileTest.IS_EXECUTABLE)
                ? localLauncher : 'mighty-dictation';
            Gio.Subprocess.new([launcher, '--cancel'], Gio.SubprocessFlags.NONE);
        });
        this._indicator.menu.addMenuItem(cancel);
        Main.panel.addToStatusArea(this.uuid, this._indicator);
        this._indicator.hide();
        this._target = null;
        this._pending = null;
        this._idle = 0;
        this._generation = 0;
        this._focusSignal = global.display.connect('notify::focus-window', () => {
            this._generation++;
        });
        this._device = Clutter.get_default_backend().get_default_seat()
            .create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        this._exported = Gio.DBusExportedObject.wrapJSObject(INTERFACE, this);
        this._exported.export(Gio.DBus.session, '/org/mighty/Dictation');
    }

    disable() {
        this._clear();
        this._indicator?.destroy();
        this._indicator = null;
        this._exported?.unexport();
        this._exported = null;
        if (this._focusSignal)
            global.display.disconnect(this._focusSignal);
        this._focusSignal = 0;
        this._device?.run_dispose();
        this._device = null;
    }

    Begin() {
        const window = global.display.focus_window;
        if (!window || Main.sessionMode.isLocked)
            throw new Error('Choose a text field in an application first');
        this._clear();
        const token = GLib.uuid_string_random();
        const app = Shell.WindowTracker.get_default().get_window_app(window);
        const appId = (app?.get_id() ?? window.get_wm_class() ?? '').toLowerCase();
        this._target = {
            token,
            window,
            generation: this._generation,
            terminal: /terminal|kgx|kitty|alacritty|wezterm|konsole|xterm/.test(appId),
        };
        this._icon.icon_name = 'audio-input-microphone-symbolic';
        this._indicator.show();
        return token;
    }

    _hasTarget(token) {
        return this._target?.token === token &&
            this._target.generation === this._generation &&
            this._target.window === global.display.focus_window &&
            !Main.sessionMode.isLocked;
    }

    Commit(token, text) {
        if (!this._hasTarget(token)) {
            this._clear();
            return false;
        }
        const purpose = Main.inputMethod.content_purpose;
        if (purpose === Clutter.InputContentPurpose.PASSWORD ||
            purpose === Clutter.InputContentPurpose.PIN) {
            this._clear();
            return false;
        }
        // Dictation in a terminal adds text to the command line. Never inject
        // control sequences or an Enter that could execute the resulting text.
        if (this._target.terminal)
            text = text.replace(/[\x00-\x1f\x7f]+/g, ' ');
        if (Main.inputMethod.currentFocus) {
            Main.inputMethod.commit(text);
            this._clear();
            return true;
        }
        // GNOME's own OSK falls back to virtual keyvals for X11 clients.
        // Feed a bounded batch per idle iteration to keep the shell responsive.
        this._pending = Array.from(text);
        this._offset = 0;
        this._idle = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            if (!this._hasTarget(token)) {
                this._idle = 0;
                this._clear();
                Main.notify('Amanuensis', 'Dictation stopped because the active window changed.');
                return GLib.SOURCE_REMOVE;
            }
            const end = Math.min(this._offset + 32, this._pending.length);
            while (this._offset < end) {
                const character = this._pending[this._offset++];
                const key = Clutter.unicode_to_keysym(character.codePointAt(0));
                const timestamp = GLib.get_monotonic_time();
                this._device.notify_keyval(timestamp, key, Clutter.KeyState.PRESSED);
                this._device.notify_keyval(timestamp, key, Clutter.KeyState.RELEASED);
            }
            if (this._offset < this._pending.length)
                return GLib.SOURCE_CONTINUE;
            this._idle = 0;
            this._clear();
            return GLib.SOURCE_REMOVE;
        });
        return true;
    }

    Processing(token) {
        if (this._target?.token === token)
            this._icon.icon_name = 'emblem-synchronizing-symbolic';
    }

    Cancel(token) {
        if (this._target?.token === token)
            this._clear();
    }

    _clear() {
        this._indicator?.hide();
        if (this._idle)
            GLib.source_remove(this._idle);
        this._idle = 0;
        this._pending = null;
        this._target = null;
    }
}
