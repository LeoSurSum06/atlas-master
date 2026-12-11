# Manual de instalación de ATLAS·MÁSTER

## Requisitos

- Windows 10 u 11 de 64 bits.
- Microsoft Edge, que ya viene con Windows. La app lo usa por dentro para entrar al campus.
- Una cuenta activa de UNIR.
- Espacio en disco. Las grabaciones de clase son lo que más ocupa, y una materia completa puede pasar de varios GB.

No necesitas Python ni ningún otro programa.

## Descargar el instalador

1. Entra a [la última versión de ATLAS·MÁSTER](https://github.com/LeoSurSum06/atlas-master/releases/latest).
2. En Assets, haz clic en AtlasMaster-Instalador-X.Y.Z.exe, donde X.Y.Z es el número de versión.
3. Si Edge dice que el archivo no se descarga con frecuencia, abre el menú de la descarga (los tres puntos), elige Conservar y luego Conservar de todas formas.

En la misma página están este manual y el Manual de uso en PDF.

## Instalar

1. Abre el archivo AtlasMaster-Instalador-X.Y.Z.exe.
2. Si Windows muestra "Windows protegió su PC", haz clic en Más información y después en Ejecutar de todas formas. El aviso aparece porque el instalador no tiene firma digital de pago, no porque tenga algo malo.
3. Sigue el asistente. No pide permisos de administrador porque se instala solo para tu usuario.
4. Al final deja marcada la casilla para abrir ATLAS·MÁSTER.

La app queda en el menú Inicio y, si lo elegiste, en el escritorio. Se abre una sola vez por usuario de Windows: si ya está abierta, búscala en la barra de tareas.

Para empezar a usarla, sigue el capítulo Primer uso del Manual de uso. También lo encuentras dentro de la app, en la tecla Manual.

## Actualizar

No tienes que volver a descargar nada. Cuando hay una versión nueva, la app te avisa al abrirse y la instala con un clic en Actualizar. También puedes buscarla en Ajustes, Buscar actualizaciones. Tus cintas, tu sesión y tu material se conservan.

Si prefieres hacerlo a mano, descarga el instalador nuevo e instálalo encima del anterior.

## Desinstalar

Ve a Configuración, Aplicaciones, ATLAS·MÁSTER, Desinstalar. Desinstalar no borra el material descargado ni tus cintas. Si quieres borrar también la sesión guardada y la lista de cintas, borra las carpetas %LOCALAPPDATA%\AtlasMaster y %APPDATA%\AtlasMaster.

## Si algo sale mal al instalar

| Lo que pasa | Qué hacer |
| --- | --- |
| Edge bloquea la descarga | Menú de la descarga, Conservar, Conservar de todas formas |
| Windows protegió su PC | Más información, Ejecutar de todas formas |
| La ventana de la app sale en blanco | Instala Microsoft Edge WebView2 Runtime desde el sitio de Microsoft |
| El antivirus pone el instalador en cuarentena | Restáuralo desde el antivirus. Es un falso positivo común con programas sin firma |

## Para quien mantiene la app

Esta parte es para Fredy o para quien tenga permiso de escritura en el repositorio LeoSurSum06/atlas-master.

### Publicar una versión nueva

1. Sube los cambios a la rama main.
2. En GitHub, abre la pestaña Actions y elige Publicar versión.
3. Haz clic en Run workflow. Escribe el número de la versión nueva, por ejemplo 1.0.2, y, si quieres, qué cambió.
4. Haz clic en el botón verde Run workflow y espera unos 10 minutos.

GitHub compila la app en Windows, crea el instalador, genera los dos manuales en PDF, calcula la huella SHA-256 y publica todo en Releases con la etiqueta v1.0.2. También guarda el número de versión en el repositorio. Desde ese momento, las apps instaladas ofrecen la actualización.

El número tiene que ser mayor que el de la última versión publicada. Si no, la publicación se detiene sin cambiar nada.

### Editar los manuales

Los manuales están en la carpeta docs, en Markdown: manual-de-uso.md y manual-de-instalacion.md. Al publicar una versión, GitHub los convierte en el manual que se ve dentro de la app y en los PDF de la versión. Para verlos antes en tu PC, ejecuta python herramientas/manuales.py --pdf salida.

### Compilar en tu PC

Haz doble clic en construir.bat. Instala lo que falte (Python 3.13 e Inno Setup 6, con winget), compila y deja el instalador en la carpeta salida. Si algo falla, el detalle queda en construir.log.
