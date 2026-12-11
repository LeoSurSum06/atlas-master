"""Perfiles y estado guardados en el PC del usuario (sin contraseñas)."""

import copy
import json
import os
import re
import shutil
import threading
import uuid
from datetime import datetime
from pathlib import Path

APPDATA = Path(os.environ.get("APPDATA", str(Path.home() / ".config"))) / "AtlasMaster"
LOCAL = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local" / "share"))) / "AtlasMaster"


def ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _leer(ruta: Path, defecto):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return copy.deepcopy(defecto)


def _escribir(ruta: Path, datos) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ruta)


# ---------- datos sensibles cifrados con la cuenta de Windows (DPAPI) ----------

def _dpapi(datos: bytes, cifrar: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    fn = crypt32.CryptProtectData if cifrar else crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    buf = ctypes.create_string_buffer(datos, len(datos))
    entrada = Blob(len(datos), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    salida = Blob()
    if not fn(ctypes.byref(entrada), None, None, None, None, 0x1, ctypes.byref(salida)):
        raise OSError("DPAPI no disponible")
    try:
        return ctypes.string_at(salida.pbData, salida.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(salida.pbData, ctypes.c_void_p))


def guardar_secreto(ruta: Path, datos) -> None:
    """Guarda JSON cifrado para el usuario de Windows actual. Fuera de Windows (desarrollo) va sin cifrar."""
    crudo = json.dumps(datos).encode("utf-8")
    if os.name == "nt":
        crudo = b"DPAPI1" + _dpapi(crudo, True)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_bytes(crudo)
    tmp.replace(ruta)


def leer_secreto(ruta: Path):
    try:
        crudo = ruta.read_bytes()
        if crudo.startswith(b"DPAPI1"):
            crudo = _dpapi(crudo[6:], False)
        elif os.name == "nt":
            return None
        return json.loads(crudo.decode("utf-8"))
    except (OSError, ValueError):
        return None


# ---------- una sola ventana por usuario de Windows ----------

def instancia_unica():
    """Devuelve el archivo de bloqueo abierto, o None si la app ya está abierta."""
    LOCAL.mkdir(parents=True, exist_ok=True)
    f = open(LOCAL / "atlas.lock", "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def dir_perfil(pid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", pid or ""):
        raise ValueError("perfil no válido")
    return LOCAL / "perfiles" / pid


class Config:
    """Lista de perfiles de este PC."""

    def __init__(self):
        self.ruta = APPDATA / "config.json"
        self._lock = threading.Lock()
        self.datos = _leer(self.ruta, {"perfiles": [], "ultimo": None})

    def _guardar(self):
        _escribir(self.ruta, self.datos)

    def perfiles(self) -> list[dict]:
        with self._lock:
            return copy.deepcopy(self.datos["perfiles"])

    def perfil(self, pid: str) -> dict | None:
        with self._lock:
            for p in self.datos["perfiles"]:
                if p["id"] == pid:
                    return copy.deepcopy(p)
        return None

    def crear(self, nombre: str, carpeta: str) -> dict:
        nombre = re.sub(r"\s+", " ", (nombre or "").strip())[:40]
        if not nombre:
            raise ValueError("Escribe un nombre para el perfil.")
        ruta = Path(carpeta or "")
        if not carpeta or not ruta.is_absolute():
            raise ValueError("Elige una carpeta para guardar el material.")
        ruta.mkdir(parents=True, exist_ok=True)
        p = {"id": uuid.uuid4().hex[:12], "nombre": nombre, "carpeta": str(ruta),
             "ver_navegador": False, "creado": ahora()}
        with self._lock:
            self.datos["perfiles"].append(p)
            self.datos["ultimo"] = p["id"]
            self._guardar()
        return copy.deepcopy(p)

    def actualizar(self, pid: str, **campos) -> dict:
        with self._lock:
            for p in self.datos["perfiles"]:
                if p["id"] == pid:
                    p.update(campos)
                    self._guardar()
                    return copy.deepcopy(p)
        raise ValueError("perfil no encontrado")

    def marcar_ultimo(self, pid: str) -> None:
        with self._lock:
            self.datos["ultimo"] = pid
            self._guardar()

    def eliminar(self, pid: str) -> None:
        """Quita el perfil y su sesión guardada. Los archivos descargados no se tocan."""
        d = dir_perfil(pid)
        with self._lock:
            self.datos["perfiles"] = [p for p in self.datos["perfiles"] if p["id"] != pid]
            if self.datos.get("ultimo") == pid:
                self.datos["ultimo"] = None
            self._guardar()
        shutil.rmtree(d, ignore_errors=True)


class Estado:
    """Lo que la app sabe de cada curso de un perfil."""

    def __init__(self, pid: str):
        self.dir = dir_perfil(pid)
        self.ruta = self.dir / "estado.json"
        self._lock = threading.RLock()
        self.datos = _leer(self.ruta, {"cursos": {}, "usuario": ""})

    def guardar(self):
        with self._lock:
            _escribir(self.ruta, self.datos)

    def curso(self, cid) -> dict:
        """Acceso directo para el motor (mismo hilo, con lock)."""
        with self._lock:
            return self.datos["cursos"].setdefault(str(cid), {"items": {}})

    def copia(self) -> dict:
        with self._lock:
            return copy.deepcopy(self.datos)

    def fijar(self, clave: str, valor) -> None:
        with self._lock:
            self.datos[clave] = valor
            self.guardar()

    @property
    def lock(self):
        return self._lock
