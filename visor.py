"""Servidor local del visor: entrega a la ventana de ATLAS·MÁSTER los PDF y videos ya descargados.

Escucha solo en 127.0.0.1, exige un token aleatorio en cada ruta y nunca recibe rutas de archivo:
la interfaz pide una pieza por materia y clave, y el servidor busca el archivo en el estado del perfil.
Admite peticiones por rangos (Range), que el reproductor de video necesita para adelantar y retroceder.
"""
import base64
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TIPOS = {".pdf": "application/pdf", ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm"}
BLOQUE = 1 << 20


def codificar(texto: str) -> str:
    return base64.urlsafe_b64encode(texto.encode("utf-8")).decode("ascii").rstrip("=")


def decodificar(texto: str) -> str:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4)).decode("utf-8")


def rango(cabecera: str | None, tamano: int):
    """Devuelve (inicio, fin) inclusivo, None si no hay rango válido que aplicar, o 'fuera' si no cabe."""
    if not cabecera:
        return None
    m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", cabecera)
    if not m or (not m.group(1) and not m.group(2)):
        return None
    if m.group(1):
        inicio = int(m.group(1))
        fin = int(m.group(2)) if m.group(2) else tamano - 1
    else:  # los últimos N bytes
        n = int(m.group(2))
        inicio, fin = max(tamano - n, 0), tamano - 1
    if inicio >= tamano or inicio > fin:
        return "fuera"
    return inicio, min(fin, tamano - 1)


class _Manejador(BaseHTTPRequestHandler):
    server_version = "Atlas"
    sys_version = ""

    def log_message(self, *a):
        pass

    def do_HEAD(self):
        self._servir(False)

    def do_GET(self):
        self._servir(True)

    def _vacio(self, codigo: int):
        self.send_response(codigo)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _servir(self, con_cuerpo: bool):
        partes = self.path.split("?", 1)[0].strip("/").split("/")
        if len(partes) != 3 or not secrets.compare_digest(partes[0], self.server.token):
            return self._vacio(404)
        try:
            cid, key = str(int(partes[1])), decodificar(partes[2])
        except (ValueError, UnicodeDecodeError):
            return self._vacio(404)
        ruta = self.server.resolver(cid, key)
        if not ruta:
            return self._vacio(404)
        tipo = TIPOS.get(ruta.suffix.lower())
        try:
            tamano = ruta.stat().st_size
            r = rango(self.headers.get("Range"), tamano)
            if r == "fuera":
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{tamano}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            inicio, fin = r or (0, tamano - 1)
            largo = max(fin - inicio + 1, 0)
            self.send_response(206 if r else 200)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(largo))
            self.send_header("Accept-Ranges", "bytes")
            if r:
                self.send_header("Content-Range", f"bytes {inicio}-{fin}/{tamano}")
            self.send_header("Content-Disposition", "inline")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if not con_cuerpo or not largo:
                return
            with open(ruta, "rb") as f:
                f.seek(inicio)
                falta = largo
                while falta:
                    trozo = f.read(min(BLOQUE, falta))
                    if not trozo:
                        break
                    self.wfile.write(trozo)
                    falta -= len(trozo)
        except (ConnectionError, OSError):
            pass  # el reproductor cortó la conexión al adelantar o cerrar


class Visor:
    def __init__(self, resolver):
        """resolver(cid, key) -> Path | None. Solo debe devolver archivos de la carpeta del perfil."""
        def seguro(cid, key):
            try:
                ruta = resolver(cid, key)
            except Exception:
                return None
            if ruta and ruta.is_file() and ruta.suffix.lower() in TIPOS:
                return ruta
            return None

        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), _Manejador)
        self._srv.daemon_threads = True
        self._srv.token = secrets.token_urlsafe(24)
        self._srv.resolver = seguro
        threading.Thread(target=self._srv.serve_forever, name="visor", daemon=True).start()

    def url(self, cid: str, key: str) -> str:
        host, puerto = self._srv.server_address[:2]
        return f"http://{host}:{puerto}/{self._srv.token}/{int(cid)}/{codificar(key)}"

    def cerrar(self):
        self._srv.shutdown()
        self._srv.server_close()


def resolver_archivo(raiz: Path, cur: dict, item: dict, carpeta_seccion: str, carpeta_de, buscar_existente) -> Path | None:
    """Ubica el archivo de una pieza descargada aunque se haya cambiado la carpeta del perfil."""
    raiz = Path(raiz)
    rel = item.get("archivo")
    if rel:
        p = Path(rel)
        p = p if p.is_absolute() else raiz / p
        if p.is_file():
            return p
    base = item.get("base")
    if base:
        return buscar_existente(carpeta_de(raiz, cur) / carpeta_seccion / (item.get("sub") or ""), base)
    return None
