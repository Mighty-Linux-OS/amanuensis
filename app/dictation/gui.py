#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Small native dictation window. The engine exists only for one transcription."""
import argparse
import json
import locale
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import threading
import time
from input_bridge import InputBridge
from core import read_dictionary, save_dictionary, vocabulary, correct_text
from core import Job, Cancelled, VERSION, MODELS, DEFAULT_MODEL, data_dir, private_dir, ready, engine_ready, microphone_sources, read_preferences, save_preferences, default_preferences, recording_command

DEFAULT_LANGUAGE = 'es'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version',action='version',version='Amanuensis '+VERSION)
    parser.add_argument('--cancel', action='store_true', help='Cancel an active dictation')
    parser.add_argument('--toggle',action='store_true',help='Start or stop dictation using the running window')
    parser.add_argument('--preview',action='store_true',help='Display only; microphone, downloads and clipboard are disabled')
    parser.add_argument('--language',choices=['en','es'],help='Interface language')
    options=parser.parse_args()
    import gi
    gi.require_version('Gtk','4.0');gi.require_version('Adw','1')
    from gi.repository import Adw,Gtk,Gio,GLib
    es=(options.language or locale.getlocale()[0] or 'en').startswith('es')
    def tr(en,spanish):return spanish if es else en

    class Window(Adw.ApplicationWindow):
        def __init__(self,app):
            super().__init__(application=app,title='Amanuensis',default_width=510,default_height=540)
            self.state='idle';self.job=None;self.recorder=None;self.temp=None;self.started=0;self.closing=False;self.timer=None
            self.target_token=None;self.bridge=None;self.background=False
            self.shortcut_test = False
            self.set_icon_name('mighty-amanuensis')
            self.directory=data_dir()
            self.preferences = default_preferences(DEFAULT_LANGUAGE)
            if not options.preview:
                try:self.preferences = read_preferences(DEFAULT_LANGUAGE)
                except (OSError, ValueError):pass
            self.microphones = []
            self.loading_microphones = False
            box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12);header=Adw.HeaderBar();box.append(header)
            body=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
            for side in ['top','bottom','start','end']:getattr(body,'set_margin_'+side)(18)
            scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=body)
            box.append(scroll);self.set_content(box)
            menu = Gio.Menu()
            for name, label, callback in (
                ('help', tr('Dictation help', 'Ayuda de dictado'), self.help),
                ('about', tr('About Amanuensis', 'Acerca de Amanuensis'), self.about),
                ('close', tr('Quit', 'Salir'), lambda *_: self.close()),
            ):
                action = Gio.SimpleAction.new(name, None)
                action.connect('activate', callback)
                self.add_action(action)
                menu.append(label, 'win.' + name)
            header.pack_end(Gtk.MenuButton(icon_name='open-menu-symbolic', menu_model=menu,
                                           tooltip_text=tr('Main menu', 'Menú principal')))
            identity = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18, css_classes=['card'])
            identity_icon = Gtk.Image.new_from_icon_name('mighty-amanuensis');identity_icon.set_pixel_size(64)
            identity.append(identity_icon)
            identity_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            identity_text.append(Gtk.Label(label=tr('Local dictation', 'Dictado local'), xalign=0, css_classes=['title-2']))
            identity_text.append(Gtk.Label(label='Super + D', xalign=0, css_classes=['accent']))
            identity.append(identity_text);body.append(identity)
            self.status=Gtk.Label(label=tr('Super+D: start or stop dictation.',
                'Super+D: iniciar o detener el dictado.'),wrap=True,xalign=0);body.append(self.status)
            self.language=Gtk.DropDown.new_from_strings([tr('Detect language','Detectar idioma'),'Español','English']);body.append(self.language)
            self.language.set_selected(['auto', 'es', 'en'].index(self.preferences['language']))
            self.model_ids = list(MODELS)
            self.model = Gtk.DropDown.new_from_strings([
                f"{info['label']} · {info['display_size']}" +
                (tr(' (recommended)', ' (recomendado)') if model == DEFAULT_MODEL else '')
                for model, info in MODELS.items()
            ])
            self.model.update_property([Gtk.AccessibleProperty.LABEL],
                                       [tr('Speech model', 'Modelo de voz')])
            self.model.set_selected(self.model_ids.index(self.preferences['model']))
            body.append(self.model)
            self.microphone = Gtk.DropDown.new_from_strings([tr('System default microphone', 'Micrófono predeterminado del sistema')])
            audio = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            audio_settings = Gtk.Expander(label=tr('Microphone and audio test', 'Micrófono y prueba de audio'),
                                          child=audio)
            body.append(audio_settings)
            audio.append(self.microphone)
            self.refresh_microphones_button = Gtk.Button(label=tr('Choose / refresh microphones', 'Elegir / actualizar micrófonos'), sensitive=not options.preview)
            self.refresh_microphones_button.connect('clicked', self.refresh_microphones)
            audio.append(self.refresh_microphones_button)
            self.sound = Gtk.Button(label=tr('Sound settings…', 'Ajustes de sonido…'), sensitive=not options.preview)
            self.sound.connect('clicked', lambda *_: subprocess.Popen(['/usr/bin/gnome-control-center', 'sound']))
            audio.append(self.sound)
            self.mic_sample = None
            test_row = Gtk.Box(spacing=8)
            self.test_mic = Gtk.Button(label=tr('Test microphone', 'Probar micrófono'))
            self.test_mic.connect('clicked', self.test_microphone)
            test_row.append(self.test_mic)
            self.play_mic = Gtk.Button(label=tr('Listen', 'Escuchar'), sensitive=False)
            self.play_mic.connect('clicked', self.listen_to_microphone)
            test_row.append(self.play_mic)
            audio.append(test_row)
            self.mic_level = Gtk.LevelBar.new_for_interval(0, 1)
            self.mic_level.set_visible(False)
            self.mic_level.update_property([Gtk.AccessibleProperty.LABEL],
                                           [tr('Recorded microphone level', 'Nivel grabado del micrófono')])
            audio.append(self.mic_level)
            if self.preferences['microphone']:
                self.microphone.set_model(Gtk.StringList.new([tr('System default microphone', 'Micrófono predeterminado del sistema'), self.preferences.get('microphone_label', self.preferences['microphone'])]))
                self.microphones = [{'name': self.preferences['microphone'], 'label': self.preferences.get('microphone_label', self.preferences['microphone'])}]
                self.microphone.set_selected(1)
            self.integration = Gtk.Button(label=tr('Enable dictation in applications', 'Activar dictado en aplicaciones'), visible=False)
            self.integration.connect('clicked', self.enable_integration)
            body.append(self.integration)
            self.download=Gtk.Button(label=tr('Download speech model','Descargar modelo de voz'))
            self.download.connect('clicked',self.confirm_download);body.append(self.download)
            self.record=Gtk.Button(label=tr('Start dictation','Iniciar dictado'),css_classes=['suggested-action']);self.record.connect('clicked',lambda *_:self.toggle());body.append(self.record)
            self.cancelbutton=Gtk.Button(label=tr('Cancel','Cancelar'));self.cancelbutton.connect('clicked',self.cancel);body.append(self.cancelbutton)
            test_label = tr('Try Super+D here', 'Probá Super+D acá')
            body.append(Gtk.Label(label=test_label, xalign=0, css_classes=['heading']))
            body.append(Gtk.Label(label=tr('Focus the text field and press the shortcut twice to dictate.',
                                           'Poné el cursor en el campo y pulsá el atajo dos veces para dictar.'),
                                  wrap=True, xalign=0, css_classes=['dim-label']))
            self.text=Gtk.TextView(editable=True,wrap_mode=Gtk.WrapMode.WORD_CHAR)
            self.text.update_property([Gtk.AccessibleProperty.LABEL], [test_label])
            scroller=Gtk.ScrolledWindow(min_content_height=112, vexpand=True, child=self.text,
                                        css_classes=['card']);body.append(scroller)
            self.copy=Gtk.Button(label=tr('Copy text · then paste with Ctrl+V','Copiar texto · después pegá con Ctrl+V'));self.copy.connect('clicked',self.copy_text);body.append(self.copy)
            self.dictionary = ''
            if not options.preview:
                try:
                    self.dictionary = read_dictionary()
                except (ValueError, OSError):
                    self.status.set_text(tr('Check your personal dictionary.', 'Revisá tu diccionario personal.'))
            self.tools = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            body.append(self.tools)
            self.words = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
            self.words.get_buffer().set_text(self.dictionary)
            editor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            editor.append(Gtk.Label(xalign=0, wrap=True, label=tr(
                'One term per line. Use MYT => Mighty for automatic corrections. The first 600 characters of vocabulary guide Whisper.',
                'Un término por línea. Usá MYT => Mighty para correcciones automáticas. Los primeros 600 caracteres del vocabulario orientan a Whisper.')))
            editor.append(Gtk.ScrolledWindow(min_content_height=100, child=self.words))
            save = Gtk.Button(label=tr('Save dictionary', 'Guardar diccionario'))
            save.connect('clicked', self.save_words)
            editor.append(save)
            self.tools.append(Gtk.Expander(label=tr('Personal dictionary', 'Diccionario personal'), child=editor))
            remember = Gtk.Button(label=tr('Remember this correction', 'Recordar esta corrección'))
            remember.connect('clicked', self.remember_correction)
            self.tools.append(remember)
            panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            panel.append(Gtk.Label(xalign=0, wrap=True, label=tr(
                'Test the microphone first. Each downloaded model uses that same sample without corrections. Enter the exact words for word error rate. Time includes model checks. RAM is sampled peak RSS, excluding GPU memory.',
                'Primero probá el micrófono. Cada modelo descargado usa la misma muestra sin correcciones. Escribí lo que dijiste para medir errores. El tiempo incluye verificar el modelo. RAM indica el pico observado del proceso y excluye memoria de GPU.')))
            self.reference = Gtk.Entry(placeholder_text=tr('Reference text', 'Texto de referencia'), max_length=500)
            self.reference.connect('changed', lambda *_: self.results.set_text(''))
            panel.append(self.reference)
            self.compare = Gtk.Button(label=tr('Compare downloaded models', 'Comparar modelos descargados'))
            self.compare.connect('clicked', self.compare_sample)
            panel.append(self.compare)
            self.results = Gtk.Label(xalign=0, selectable=True, wrap=True)
            panel.append(self.results)
            self.tools.append(Gtk.Expander(label=tr('Model comparison', 'Comparación de modelos'), child=panel))
            self.language.connect('notify::selected', self.remember_preferences)
            self.model.connect('notify::selected', self.model_changed)
            self.microphone.connect('notify::selected', self.remember_preferences)
            self.microphone.connect('notify::selected', self.clear_microphone_sample)
            self.connect('close-request',self.close_requested);self.update()
            if not options.preview and not engine_ready():
                self.status.set_text(tr('The Amanuensis speech engine is missing. Reinstall Amanuensis.',
                                        'Falta el motor de voz. Reinstalá Amanuensis.'))

        def save_words(self, *_):
            buf = self.words.get_buffer()
            value = buf.get_text(*buf.get_bounds(), False)
            try:
                save_dictionary(value)
            except (OSError, ValueError):
                self.status.set_text(tr('Could not save. Check duplicate or incomplete rules.',
                                        'No se pudo guardar. Revisá las reglas repetidas o incompletas.'))
                return False
            self.dictionary = value
            self.status.set_text(tr('Dictionary saved.', 'Diccionario guardado.'))
            return True

        def remember_correction(self, *_):
            buf = self.text.get_buffer()
            selection = buf.get_selection_bounds()
            original = buf.get_text(*selection, False) if selection else ''
            dialog = Adw.MessageDialog(transient_for=self, heading=tr('Remember this correction', 'Recordar esta corrección'))
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            source = Gtk.Entry(text=original, placeholder_text=tr('Recognized phrase', 'Texto reconocido'))
            target = Gtk.Entry(placeholder_text=tr('Replace with', 'Reemplazar por'))
            box.append(source)
            box.append(target)
            dialog.set_extra_child(box)
            dialog.add_response('cancel', tr('Cancel', 'Cancelar'))
            dialog.add_response('save', tr('Save', 'Guardar'))

            def respond(_, answer):
                if answer != 'save':
                    return
                old, new = source.get_text().strip(), target.get_text().strip()
                if not old or not new or '=>' in old + new:
                    self.status.set_text(tr('Check both phrases.', 'Revisá las dos frases.'))
                    return
                words = self.words.get_buffer()
                previous = words.get_text(*words.get_bounds(), False)
                words.set_text((previous.rstrip() + '\n' + old + ' => ' + new).strip())
                if not self.save_words():
                    words.set_text(previous)
                elif selection and old == original:
                    buf.delete_selection(True, True)
                    buf.insert_at_cursor(new)
            dialog.connect('response', respond)
            dialog.present()

        def compare_sample(self, *_):
            runtime = self.microphone_runtime()
            if not runtime or not self.mic_sample:
                return
            sample = self.mic_sample
            reference = self.reference.get_text()
            language = ['auto', 'es', 'en'][self.language.get_selected()]
            self.results.set_text('')

            def finished(rows):
                lines = []
                for name, result in rows:
                    if result is None:
                        lines.append(name + tr(' · failed', ' · falló'))
                        continue
                    elapsed, peak, error, text = result
                    memory = f'{peak / 1024:.0f} MiB' if peak else '—'
                    rate = f' · WER {error:.1f}%' if error is not None else ''
                    lines.append(f'{name} · {elapsed:.2f} s · {memory}{rate}\n{text}')
                self.results.set_text('\n\n'.join(lines) or tr('Download a model first.', 'Primero descargá un modelo.'))
                self.status.set_text(tr('Comparison finished.', 'Comparación terminada.'))

            self.work('comparing', lambda job: job.compare(self.directory, runtime, sample, language, reference), finished)

        def update(self):
            engine_available = not options.preview and engine_ready()
            installed = engine_available and ready(self.directory, self.selected_model())
            self.download.set_visible(not installed and (options.preview or engine_available))
            self.download.set_sensitive(engine_available and self.state == 'idle')
            self.tools.set_sensitive(self.state == 'idle' and not options.preview)
            self.compare.set_sensitive(self.mic_sample is not None and engine_available)
            self.model.set_sensitive(self.state == 'idle')
            self.record.set_sensitive(installed and self.state in ('idle','recording'))
            self.record.set_label(tr('Stop and transcribe','Detener y transcribir') if self.state=='recording' else tr('Start dictation','Iniciar dictado'))
            self.cancelbutton.set_sensitive(self.state!='idle');self.language.set_sensitive(self.state=='idle')
            self.copy.set_sensitive(self.state=='idle' and not options.preview)
            self.microphone.set_sensitive(self.state == 'idle' and not options.preview)
            self.refresh_microphones_button.set_sensitive(self.state == 'idle' and not options.preview)
            self.sound.set_sensitive(self.state == 'idle' and not options.preview)
            self.test_mic.set_sensitive(self.state == 'idle' and not options.preview)
            self.play_mic.set_sensitive(self.state == 'idle' and not options.preview and self.mic_sample is not None)

            self.integration.set_sensitive(self.state == 'idle' and not options.preview)

        def clear_microphone_sample(self, *_):
            self.mic_sample = None
            self.play_mic.set_sensitive(False)
            self.mic_level.set_visible(False)

        def microphone_runtime(self):
            runtime = os.environ.get('XDG_RUNTIME_DIR')
            if runtime and Path(runtime).is_dir():
                return Path(runtime) / 'mighty-dictation'
            self.status.set_text(tr('A desktop user session is required.', 'Se necesita una sesión de escritorio.'))
            return None

        def test_microphone(self, *_):
            runtime = self.microphone_runtime()
            if runtime is None:
                return
            microphone = self.selected_microphone()
            self.mic_sample = None
            self.results.set_text('')
            self.mic_level.set_visible(False)

            def done(result):
                data, peak = result
                self.mic_sample = data
                self.mic_level.set_value(peak)
                self.mic_level.set_visible(True)
                self.update()
                if peak < 0.025:
                    message = tr('Low input. Check the selected microphone and input volume in Sound settings.',
                                 'Nivel bajo. Revisá el micrófono elegido y el volumen de entrada en Ajustes de sonido.')
                elif peak >= 0.99:
                    message = tr('Peaks near maximum. Lower the input volume if the sample sounds distorted.',
                                 'Nivel cerca del máximo. Bajá el volumen de entrada si la muestra suena distorsionada.')
                else:
                    message = tr('Input detected. Listen to the sample to check clarity.',
                                 'Entrada detectada. Escuchá la muestra para comprobar que se entienda.')
                self.status.set_text(message)

            self.work('testing-microphone', lambda job: job.sample_microphone(runtime, microphone), done)
            self.status.set_text(tr('Speak normally for five seconds…', 'Hablá normalmente durante cinco segundos…'))

        def listen_to_microphone(self, *_):
            runtime = self.microphone_runtime()
            if runtime is None or self.mic_sample is None:
                return
            data = self.mic_sample
            self.work('playing-microphone', lambda job: job.play_sample(runtime, data),
                      lambda _: self.status.set_text(tr('Sample finished.', 'Terminó la muestra.')))
            self.status.set_text(tr('Playing microphone sample…', 'Reproduciendo muestra del micrófono…'))

        def refresh_microphones(self, *_):
            if options.preview or self.state != 'idle':
                return
            self.refresh_microphones_button.set_sensitive(False)
            selected = self.selected_microphone()
            def finished(sources, error):
                self.refresh_microphones_button.set_sensitive(self.state == 'idle')
                if self.state != 'idle':
                    return False
                if error:
                    self.status.set_text(tr('Could not list microphones. Open Sound settings.', 'No se pudieron listar micrófonos. Abrí Ajustes de sonido.'))
                    return False
                self.loading_microphones = True
                self.microphones = sources
                self.microphone.set_model(Gtk.StringList.new([tr('System default microphone', 'Micrófono predeterminado del sistema')] + [source['label'] for source in sources]))
                index = next((i + 1 for i, source in enumerate(sources) if source['name'] == selected), 0)
                self.microphone.set_selected(index)
                self.loading_microphones = False
                self.remember_preferences()
                if selected and index == 0:
                    self.status.set_text(tr('Previous microphone is unavailable. System default selected.', 'El micrófono anterior no está disponible. Se seleccionó el predeterminado.'))
                return False
            def worker():
                try:
                    result = subprocess.run(['/usr/bin/pw-dump'], capture_output=True, timeout=5, check=True)
                    sources, error = microphone_sources(json.loads(result.stdout)), False
                except (OSError, ValueError, subprocess.SubprocessError):
                    sources, error = [], True
                GLib.idle_add(finished, sources, error)
            threading.Thread(target=worker, daemon=True).start()

        def selected_model(self):
            return self.model_ids[self.model.get_selected()]

        def model_changed(self, *_):
            self.remember_preferences()
            self.update()
            if not options.preview and engine_ready():
                message = (tr('Ready to dictate.', 'Listo para dictar.')
                           if ready(self.directory, self.selected_model())
                           else tr('Download the selected model to dictate.',
                                   'Descargá el modelo elegido para dictar.'))
                self.status.set_text(message)

        def selected_microphone(self):
            index = self.microphone.get_selected()
            return self.microphones[index - 1]['name'] if 0 < index <= len(self.microphones) else ''

        def remember_preferences(self, *_):
            if options.preview or self.loading_microphones:
                return
            language = ['auto', 'es', 'en'][self.language.get_selected()]
            microphone = self.selected_microphone()
            index = self.microphone.get_selected()
            label = self.microphones[index - 1]['label'] if 0 < index <= len(self.microphones) else ''
            try:
                save_preferences(language, microphone, label, self.selected_model())
            except (OSError, ValueError):
                self.status.set_text(tr('Could not save your dictation preferences.',
                                        'No se pudieron guardar tus preferencias de dictado.'))

        def enable_integration(self, *_):
            if options.preview:
                return
            def operation(job):
                job.check()
                subprocess.run(['/usr/bin/gnome-extensions', 'enable', 'mighty-dictation@mighty.local'],
                               check=True, capture_output=True, timeout=5)
                deadline = time.monotonic() + 3
                bridge = InputBridge()
                while time.monotonic() < deadline:
                    job.check()
                    if bridge.available():
                        return True
                    time.sleep(0.1)
                raise RuntimeError('Integration is unavailable')
            def done(_):
                self.integration.set_visible(False)
                self.status.set_text(tr('Integration ready. Place the cursor in your application and press Super+D.',
                    'Integración lista. Poné el cursor en tu aplicación y pulsá Super+D.'))
            self.work('enabling', operation, done)

        def help(self,*_):
            dialog=Adw.MessageDialog(transient_for=self,heading=tr('Dictate locally','Dictá localmente'),
                body=tr('Download a speech model once. Your language and model selections are saved immediately. Enable Amanuensis Input when prompted. Place the cursor in your application and press Super+D. Speak, then press Super+D again to stop and insert the text. Recording has no time limit. The panel indicator lets you cancel. If the target changes, review the result in this window. Audio is removed after processing or cancellation. Review names and numbers.',
                'Descargá un modelo de voz una vez. El idioma y el modelo se guardan apenas los elegís. Activá Amanuensis Input cuando se solicite. Poné el cursor en tu aplicación y pulsá Super+D. Hablá y volvé a pulsar Super+D para detener e insertar el texto. La grabación no tiene límite de tiempo. El indicador del panel permite cancelar. Si cambia el destino, revisá el resultado en esta ventana. El audio se elimina al procesarlo o cancelar. Revisá nombres y números.'))
            dialog.add_response('close',tr('Close','Cerrar'));dialog.present()

        def about(self, *_):
            dialog = Adw.AboutWindow(
                transient_for=self, modal=True, application_name='Amanuensis',
                application_icon='mighty-amanuensis', version=VERSION,
                developer_name='Mighty contributors',
                comments=tr('Whisper by OpenAI, using whisper.cpp. Independent GNOME integration for Mighty. Version ' + VERSION,
                            'Whisper de OpenAI, con whisper.cpp. Integración independiente con GNOME para Mighty. Versión ' + VERSION),
            )
            dialog.present()

        def confirm_download(self,*_):
            if options.preview or self.state != 'idle' or not engine_ready():
                return
            model = self.selected_model()
            info = MODELS[model]
            dialog = Adw.MessageDialog(
                transient_for=self, modal=True,
                heading=tr('Download speech model?', '¿Descargar modelo de voz?'),
                body=tr(
                    f"{info['label']} · {info['display_size']}. Download from Hugging Face. Audio is processed locally.",
                    f"{info['label']} · {info['display_size']}. Se descarga de Hugging Face. El audio se procesa en tu equipo."))
            dialog.add_response('cancel',tr('Cancel','Cancelar'));dialog.add_response('download',tr('Download','Descargar'));dialog.set_default_response('cancel');dialog.set_close_response('cancel')
            def response(_dialog,answer):
                if answer == 'download' and self.state == 'idle' and self.selected_model() == model:
                    self.work('downloading', lambda job: job.download(self.directory, model),
                              lambda _result: self.status.set_text(tr('Ready to dictate.', 'Listo para dictar.')))
            dialog.connect('response',response);dialog.present()

        def work(self,state,operation,done):
            self.state=state;self.job=Job();job=self.job;self.update()
            self.status.set_text(tr('Enabling application dictation…', 'Activando dictado en aplicaciones…') if state == 'enabling' else tr('Downloading…','Descargando…') if state=='downloading' else tr('Transcribing locally…','Transcribiendo localmente…'))
            def finish(result,error):
                self.job=None;self.state='idle';self.cleanup();self.update()
                if self.closing:self.destroy();return False
                if isinstance(error,Cancelled):self.status.set_text(tr('Cancelled.','Cancelado.'))
                elif error:
                    self.clear_target();self.background=False;self.present()
                    if state == 'enabling':
                        self.status.set_text(tr('Open Extensions, turn on the main extensions switch and enable Amanuensis Input. If it reports an error, keep that message for support.',
                            'Abrí Extensiones, prendé el interruptor general y activá Amanuensis Input. Si indica un error, conservá ese mensaje para pedir ayuda.'))
                    elif state == 'testing-microphone':
                        self.status.set_text(tr('Unable to record. Check the selected input in Sound settings.',
                                                 'No se pudo grabar. Revisá la entrada elegida en Ajustes de sonido.'))
                    elif state == 'playing-microphone':
                        self.status.set_text(tr('Unable to play the sample. Check the sound output.',
                                                 'No se pudo reproducir la muestra. Revisá la salida de sonido.'))
                    else:
                        self.status.set_text(tr('Could not complete the operation. Check the download, microphone or model and try again.',
                            'No se pudo completar. Revisá la descarga, el micrófono o el modelo y volvé a intentar.'))
                else:done(result)
                return False
            def run():
                try:result=operation(job);error=None
                except Exception as exc:result=None;error=exc
                GLib.idle_add(finish,result,error)
            threading.Thread(target=run,daemon=True).start()

        def toggle(self):
            if options.preview:return
            if self.state=='recording':self.stop_recording();return
            if self.state!='idle':self.present();return
            if not engine_ready():
                self.status.set_text(tr('The Amanuensis speech engine is missing. Reinstall Amanuensis.',
                                        'Falta el motor de voz. Reinstalá Amanuensis.'))
                self.present()
                return
            if not ready(self.directory, self.selected_model()):
                self.status.set_text(tr('Download the selected speech model first.',
                                        'Primero descargá el modelo de voz elegido.'))
                self.present()
                return
            runtime=os.environ.get('XDG_RUNTIME_DIR')
            if not runtime or not Path(runtime).is_dir():
                self.status.set_text(tr('A desktop user session is required.','Se necesita una sesión de escritorio.'));return
            try:
                base=private_dir(Path(runtime)/'mighty-dictation')
                self.temp=tempfile.TemporaryDirectory(prefix='recording-',dir=base);self.audio=Path(self.temp.name)/'audio.wav'
                microphone = self.selected_microphone()
                language = ['auto', 'es', 'en'][self.language.get_selected()]
                selected = self.microphone.get_selected()
                label = self.microphones[selected - 1]['label'] if 0 < selected <= len(self.microphones) else ''
                save_preferences(language, microphone, label, self.selected_model())
                self.recorder = subprocess.Popen(recording_command(self.audio, microphone), stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, start_new_session=True, umask=0o077)
                self.started=time.monotonic();self.state='recording'
                if not self.background:self.present()
                self.update()
                self.timer=GLib.timeout_add(250,self.tick)
            except (OSError, ValueError):self.clear_target();self.cleanup();self.background=False;self.present();self.status.set_text(tr('Could not start the microphone.','No se pudo iniciar el micrófono.'))

        def tick(self):
            if self.state!='recording':self.timer=None;return False
            if self.recorder.poll() is not None:
                self.state='idle';self.clear_target();self.cleanup();self.background=False;self.present();self.update();self.status.set_text(tr('Microphone unavailable. Check Sound settings.','Micrófono no disponible. Revisá Ajustes de sonido.'));self.timer=None;return False
            elapsed=time.monotonic()-self.started
            self.status.set_text(tr(f'Recording · {int(elapsed)} seconds',f'Grabando · {int(elapsed)} segundos'))
            return True

        def stop_recording(self):
            self.stop_timer()
            if self.recorder is not None:
                try:self.recorder.send_signal(signal.SIGINT);self.recorder.wait(timeout=2)
                except subprocess.TimeoutExpired:self.recorder.kill();self.recorder.wait();self.state='idle';self.clear_target();self.cleanup();self.background=False;self.present();self.update();self.status.set_text(tr('Recording failed.','Falló la grabación.'));return
                self.recorder=None
            if self.target_token and self.bridge:
                try:self.bridge.processing(self.target_token)
                except Exception:pass
            audio=self.audio;language=['auto','es','en'][self.language.get_selected()]
            model = self.selected_model()
            self.work('transcribing', lambda job: job.transcribe(
                self.directory, audio, language, model,
                prompt=vocabulary(self.dictionary)[0],
                on_cpu_retry=lambda: GLib.idle_add(self.notify_cpu_retry, job, model)),
                self.transcribed)

        def notify_cpu_retry(self, job, model):
            if self.job is not job or job.cancelled.is_set():
                return False
            title = tr('GPU failed. Retrying on CPU.', 'Falló la GPU. Reintentando con CPU.')
            advice = tr('Use Large v3 Turbo Q5 for a lighter model.',
                        'Elegí Large v3 Turbo Q5 para usar un modelo más liviano.')
            self.status.set_text(title if model == DEFAULT_MODEL else f'{title} {advice}')
            if self.background and not self.shortcut_test:
                notification = Gio.Notification.new(title)
                if model != DEFAULT_MODEL:
                    notification.set_body(advice)
                self.get_application().send_notification('dictation-cpu-retry', notification)
            return False

        def transcribed(self, text):
            text = correct_text(text, vocabulary(self.dictionary)[1])
            if self.background and self.target_token:
                test = self.shortcut_test
                self.shortcut_test = False
                token = self.target_token
                self.target_token = None
                try:
                    inserted = bool(text) and self.bridge.commit(token, text)
                    if not inserted:
                        self.bridge.cancel(token)
                except Exception:
                    inserted = False
                if test:
                    self.background = False
                    if inserted:
                        self.status.set_text(tr('Shortcut worked. Text inserted at the cursor.',
                                                'El atajo funcionó. Texto insertado en el cursor.'))
                        return
                    if not text:
                        self.status.set_text(tr('No speech detected.', 'No se detectó voz.'))
                        return
                if inserted or not text:
                    self.get_application().quit()
                    return
                self.background = False
                self.text.get_buffer().set_text(text)
                self.present()
                self.status.set_text(tr(
                    'Text is ready. Review the result in this window.',
                    'El texto está listo. Revisá el resultado en esta ventana.'))
                return
            self.text.get_buffer().set_text(text)
            if text:
                self.copy_text()
                self.status.set_text(tr(
                    'Copied. Review and paste with Ctrl+V.',
                    'Copiado. Revisá y pegá con Ctrl+V.'))
            else:
                self.status.set_text(tr('No speech detected.', 'No se detectó voz.'))

        def copy_text(self,*_):
            if options.preview:return
            buf=self.text.get_buffer();text=buf.get_text(buf.get_start_iter(),buf.get_end_iter(),False)
            if text:self.get_clipboard().set(text)

        def stop_timer(self):
            if self.timer is not None:GLib.source_remove(self.timer);self.timer=None

        def cleanup(self):
            self.stop_timer()
            if self.recorder is not None:
                if self.recorder.poll() is None:self.recorder.kill()
                self.recorder.wait();self.recorder=None
            if self.temp is not None:self.temp.cleanup();self.temp=None

        def clear_target(self):
            self.shortcut_test = False
            if self.target_token and self.bridge:
                try:
                    self.bridge.cancel(self.target_token)
                except Exception:
                    pass
            self.target_token = None

        def shortcut(self):
            if self.state not in ('idle', 'recording'):
                return
            if self.state == 'idle' and not options.preview and engine_ready() and ready(self.directory, self.selected_model()):
                try:
                    self.bridge = InputBridge()
                    self.target_token = self.bridge.begin()
                except Exception:
                    self.background = False
                    self.present()
                    available = self.bridge is not None and self.bridge.available()
                    self.integration.set_visible(not available)
                    self.status.set_text(tr(
                        'Choose a text field in your application and press Super+D again.' if available else 'Application dictation needs Amanuensis Input. Enable it with the button below or in Extensions.',
                        'Elegí un campo de texto en tu aplicación y volvé a pulsar Super+D.' if available else 'El dictado en aplicaciones necesita Amanuensis Input. Activala con el botón de abajo o en Extensiones.'))
                    return
                self.background = True
                self.shortcut_test = self.is_active() and self.text.has_focus()
                if self.get_visible() and not self.shortcut_test:
                    self.set_visible(False)
            elif self.state == 'idle':
                self.background = False
                self.present()
            self.toggle()

        def cancel(self, *_):
            if self.shortcut_test:
                self.background = False
            self.clear_target()
            if self.job is not None:
                self.closing = self.background or self.closing
                self.job.cancel()
                return
            self.state = 'idle'
            self.cleanup()
            self.update()
            self.status.set_text(tr('Cancelled.', 'Cancelado.'))
            if self.background:
                self.destroy()

        def close_requested(self,*_):
            if self.job is not None:self.closing=True;self.cancel();return True
            self.clear_target();self.cleanup();return False

    class App(Adw.Application):
        def __init__(self):
            super().__init__(application_id='org.mighty.Dictation',flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE | (Gio.ApplicationFlags.NON_UNIQUE if options.preview else Gio.ApplicationFlags.FLAGS_NONE))
            self.window=None
        def do_command_line(self, command):
            arguments = command.get_arguments()
            if '--cancel' in arguments:
                if self.window is not None:
                    self.window.cancel()
                return 0
            if self.window is None:
                self.window = Window(self)
            if '--toggle' in arguments:
                self.window.shortcut()
            else:
                self.window.present()
            return 0
    return App().run(['mighty-dictation',*os.sys.argv[1:]])

if __name__=='__main__':raise SystemExit(main())
