# SPDX-License-Identifier: GPL-3.0-or-later
"""Session-local GNOME text insertion, using the original focused window token."""


class InputBridge:
    def __init__(self):
        from gi.repository import Gio
        self.connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)

    def _call(self, method, parameters, result_type):
        from gi.repository import Gio
        return self.connection.call_sync(
            'org.gnome.Shell', '/org/mighty/Dictation', 'org.mighty.Dictation',
            method, parameters, result_type, Gio.DBusCallFlags.NONE, 2000, None)

    def available(self):
        from gi.repository import Gio, GLib
        try:
            reply = self.connection.call_sync(
                'org.gnome.Shell', '/org/mighty/Dictation',
                'org.freedesktop.DBus.Introspectable', 'Introspect', None,
                GLib.VariantType.new('(s)'), Gio.DBusCallFlags.NONE, 2000, None)
            return 'interface name="org.mighty.Dictation"' in reply.unpack()[0]
        except GLib.Error:
            return False

    def begin(self):
        from gi.repository import GLib
        return self._call('Begin', None, GLib.VariantType.new('(s)')).unpack()[0]

    def commit(self, token, text):
        from gi.repository import GLib
        return self._call('Commit', GLib.Variant('(ss)', (token, text)),
                          GLib.VariantType.new('(b)')).unpack()[0]

    def processing(self, token):
        from gi.repository import GLib
        self._call('Processing', GLib.Variant('(s)', (token,)), GLib.VariantType.new('()'))

    def cancel(self, token):
        from gi.repository import GLib
        self._call('Cancel', GLib.Variant('(s)', (token,)), GLib.VariantType.new('()'))
