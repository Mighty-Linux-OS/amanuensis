# Amanuensis

Dictado local para GNOME Shell 48 en Mighty. Whisper de OpenAI se ejecuta con
whisper.cpp. Amanuensis incluye el motor y descarga solo el modelo que elijas,
después de confirmar. El audio se procesa en tu equipo.

| Modelo | Espacio en disco |
| --- | ---: |
| Large v3 Turbo Q5 (predeterminado) | 547 MiB |
| Large v3 Turbo | 1,5 GiB |
| Large v3 | 2,9 GiB |

1. Abrí Amanuensis, elegí idioma y modelo, y pulsá **Descargar modelo de voz**.
2. Seleccioná un campo de texto y pulsá **Super+D** para grabar.
3. Volvé a pulsar **Super+D** para detener e insertar el texto. Si cambió
   el destino, Amanuensis muestra el resultado para revisar y copiar.

La prueba de micrófono funciona antes de descargar un modelo. El audio
temporal se elimina al terminar o cancelar. El idioma, el micrófono y el
modelo elegidos se guardan para el próximo dictado.

Amanuensis usa Vulkan si el motor detecta una GPU compatible, incluida una
integrada. Si no la encuentra, usa CPU. Si la ejecución con Vulkan falla,
reintenta con CPU una vez, con el mismo modelo y la misma grabación.
El aviso recomienda Turbo Q5 si se había elegido un modelo más pesado.

## Construir los paquetes

En un entorno de compilación Linux amd64 con Python 3.11 o posterior,
CMake, C/C++, cabeceras de Vulkan y SPIR-V, glslc, curl y dpkg-deb:

```sh
python3 scripts/package-amanuensis-gnome.py --output output/amanuensis-gnome
```

El script verifica el SHA-256 de la versión fijada de whisper.cpp y genera
el paquete y el archivo de fuentes. Los pesos se verifican por tamaño y SHA-256
en la descarga y se guardan en `$XDG_DATA_HOME/mighty/amanuensis/models`
(`~/.local/share` por defecto). El paquete GNOME está pensado para actualizar Amanuensis en Mighty, donde
ya se configura el atajo y la extensión.

Para Linux Mint Cinnamon con X11, ejecutá
`python3 scripts/package-amanuensis-cinnamon.py`. Usá `amanuensis-setup`
con tu usuario si todavía no configuraste Super+D. La opción
`--replace-show-desktop` permite reasignar el atajo de Mostrar escritorio.

Whisper y whisper.cpp usan licencia MIT. La interfaz y la integración
de Amanuensis usan GPL-3.0-or-later.
