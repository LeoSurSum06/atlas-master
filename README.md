<p align="center"><img src="recursos/atlas.png" alt="Logo de ATLAS·MÁSTER" width="120"></p>

# ATLAS·MÁSTER

Aplicación de escritorio para Windows que descarga y ordena el material de las materias del campus de UNIR (campusonline.unir.net o campusvirtual.educacion.unir.net): Programación semanal, Temario, Recursos audiovisuales y grabaciones de Clases. Cada vez que se abre revisa las materias en curso, muestra lo nuevo y descarga lo que el estudiante elija.

## Descargar

Descarga el instalador de [la última versión](https://github.com/LeoSurSum06/atlas-master/releases/latest), en Assets: AtlasMaster-Instalador-X.Y.Z.exe. No necesita Python ni permisos de administrador. Una vez instalada, la app avisa y se actualiza sola con un clic.

## Manuales

- [Manual de instalación](docs/manual-de-instalacion.md): requisitos, instalación, actualización y cómo publicar versiones.
- [Manual de uso](docs/manual-de-uso.md): cintas, revisión, grabación, ajustes y problemas frecuentes.

Los dos manuales vienen en PDF con cada versión y dentro de la app, en la tecla Manual.

## Privacidad

La app no ve ni guarda contraseñas: el inicio de sesión ocurre en una ventana de Microsoft Edge. La sesión queda en el PC del usuario, cifrada con su cuenta de Windows, y nunca sale de ahí. El material del campus pertenece a UNIR y a sus docentes; la app es para estudio personal.

## Estructura

| Archivo o carpeta | Contenido |
| --- | --- |
| app.py | Ventana (pywebview) y métodos que llama la interfaz |
| motor.py | Sesión, materias, revisión y descargas con Playwright y Edge |
| almacen.py | Cintas, estado y sesión cifrada en el PC |
| actualizador.py | Busca versiones en Releases, verifica SHA-256 e instala |
| version.py | Número de versión; lo actualiza el flujo Publicar versión |
| ui/ | Interfaz en HTML, CSS y JS, con fuentes locales (licencia OFL) |
| docs/ | Manuales en Markdown |
| herramientas/manuales.py | Genera el manual de la app y los PDF |
| pruebas/ | Pruebas sin navegador |
| atlas_master.spec, instalador.iss, construir.bat | Empaquetado con PyInstaller e Inno Setup |
| .github/workflows/ | Comprobar (cada cambio) y Publicar versión (botón manual) |

## Desarrollo

```
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt -r requirements-construir.txt
python herramientas/manuales.py
python app.py
```

Con `ATLAS_DEBUG=1` se abren las herramientas de desarrollo de la ventana y con `ATLAS_ACTUALIZAR=1` se prueba el actualizador fuera de la app instalada.

Desarrollada por Fredy Leonardo Martínez Rodríguez - 2026
