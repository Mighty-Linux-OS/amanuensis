# Amanuensis

[**Mighty Linux OS**](https://github.com/Mighty-Linux-OS) · Linux 4 everyone

Dictado local para GNOME Shell 48 y Cinnamon en X11. Permite guardar vocabulario y correcciones, y comparar tiempo, memoria y precisión de los modelos instalados.

## Primeros pasos

Con Python 3 y GTK disponibles, abrí la vista previa. En este modo quedan desactivados el micrófono, las descargas y el portapapeles.

```sh
/usr/bin/python3 app/dictation/gui.py --preview
```

Para dictar, instalá la edición de tu escritorio y elegí un modelo. Con **Super+D** iniciás y detenés la grabación. Revisá el texto antes de enviarlo a otra aplicación.

[Guía y compilación](app/dictation/README.md) · [Motor y modelos](app/dictation/engine-lock.json)

## Pruebas

Desde la raíz del proyecto, ejecutá `python3 -m unittest discover -s tests -v`.

## Licencia y responsabilidad

El [código propio](LICENSE) se distribuye bajo la [GPL versión 3 o posterior](COPYING). El motor whisper.cpp y los modelos Whisper se obtienen por separado y conservan sus licencias. El proceso de compilación prepara el motor para los paquetes. Se conserva el [texto de licencia incluido con Kora](assets/desktop-choices/licenses/kora.txt).

Mighty es una distribución personal. La instalación y el uso quedan bajo la exclusiva responsabilidad de quien utiliza el software. Se ofrece sin garantías. En la medida permitida por la legislación aplicable, los autores y colaboradores no responden por daños derivados de su uso. Consultá los apartados 15 a 17 de la licencia.
