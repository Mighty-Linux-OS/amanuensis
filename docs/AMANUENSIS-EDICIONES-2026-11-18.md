# Amanuensis GNOME y Amanuensis Cinnamon

Se definen dos ediciones según el escritorio. Se conserva Whistle como
único modelo, inglés y español. No implementar selector ni modelos adicionales.

- Amanuensis GNOME es la edición integrada en Mighty. Backend de inserción
  mediante Amanuensis Input, extensión propia de GNOME.
- Amanuensis Cinnamon es la edición independiente para Cinnamon/X11. Antes
  llamada Mint. Usa integración X11 y portapapeles, con atajo por usuario.
  Se confirmó que el dictado con Super+D funciona en Mint el 18/11.

## Entrega Cinnamon

output/amanuensis-cinnamon/amanuensis_0.1.3-1+cinnamon1_amd64.deb
Fuentes e instrucciones README-CINNAMON.txt en esa misma carpeta.
Constructor scripts/package-amanuensis-cinnamon.py. El constructor anterior
package-amanuensis-mint.py conserva una entrada compatible a la nueva versión.
El nombre de paquete Debian sigue amanuensis para actualizar la instalación
existente. La versión nueva se ordena después de0.1.3~mint1 en dpkg.
Se verificaron etiquetas, versión, orden de actualización, motor sin cambios
y SHA256. El cambio de nombres no se instaló en el anfitrión.

## Mantenimiento

Motor y lock de Whistle, núcleo de descarga/transcripción y ventana se comparten.
La edición GNOME mantiene la extensión y sus APIs de Shell. Cinnamon mantiene
foco X11, pegado y registro de atajos. Revisar estas funciones en actualizaciones
mayores de escritorio, junto con compatibilidad GTK/libadwaita y permisos de audio.

La adaptación actual del constructor Cinnamon sustituye textos concretos de la
ventana común. Conviene consolidar las diferencias explícitas por backend antes
de distribuir ampliamente. Propuesta registrada, sin iniciar ese refactor.
El asistente gráfico para configurar el atajo de Cinnamon sigue pendiente.
