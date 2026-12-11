"""Versiones nuevas desde GitHub Releases: buscar, descargar con verificación SHA-256 e instalar."""

import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path

REPO = "LeoSurSum06/atlas-master"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGINA = f"https://github.com/{REPO}/releases/latest"
PREFIJO = f"https://github.com/{REPO}/releases/download/"
RE_INSTALADOR = re.compile(r"^AtlasMaster-Instalador-\d+\.\d+\.\d+\.exe$")


def numero(v: str | None) -> tuple[int, int, int] | None:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (v or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def _abrir(url: str, timeout: float):
    pedido = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "AtlasMaster-actualizador"})
    return urllib.request.urlopen(pedido, timeout=timeout)


def buscar(version_actual: str, timeout: float = 8) -> dict | None:
    """Devuelve la versión publicada si es más nueva que la instalada, o None."""
    with _abrir(API, timeout) as r:
        rel = json.load(r)
    nueva, actual = numero(rel.get("tag_name")), numero(version_actual)
    if not nueva or not actual or nueva <= actual or rel.get("draft") or rel.get("prerelease"):
        return None
    instalador = huella = None
    for a in rel.get("assets") or []:
        nombre, url = a.get("name") or "", a.get("browser_download_url") or ""
        if not url.startswith(PREFIJO):
            continue
        if RE_INSTALADOR.match(nombre):
            instalador = a
        elif nombre.endswith(".exe.sha256"):
            huella = a
    if not instalador:
        return None
    digest = instalador.get("digest") or ""
    pagina = rel.get("html_url") or ""
    return {
        "version": ".".join(map(str, nueva)),
        "notas": (rel.get("body") or "").strip()[:3000],
        "url": instalador["browser_download_url"],
        "tamano": int(instalador.get("size") or 0),
        "sha256": digest[7:].lower() if digest.startswith("sha256:") else None,
        "url_sha256": huella["browser_download_url"] if huella else None,
        "pagina": pagina if pagina.startswith(f"https://github.com/{REPO}/") else PAGINA,
    }


def descargar(info: dict, progreso) -> Path:
    """Descarga el instalador y comprueba su huella. Si no coincide, lo borra y falla."""
    esperado = info.get("sha256")
    if not esperado and info.get("url_sha256"):
        with _abrir(info["url_sha256"], 15) as r:
            esperado = r.read(300).decode("ascii", "ignore").split()[0].lower()
    if not esperado or not re.fullmatch(r"[0-9a-f]{64}", esperado):
        raise RuntimeError("Esta versión no publicó su huella SHA-256. Descárgala desde la página de GitHub.")
    destino = Path(tempfile.gettempdir()) / f"AtlasMaster-Instalador-{info['version']}.exe"
    parcial = destino.with_name(destino.name + ".part")
    h, total = hashlib.sha256(), 0
    with _abrir(info["url"], 30) as r, open(parcial, "wb") as f:
        while True:
            bloque = r.read(1 << 16)
            if not bloque:
                break
            f.write(bloque)
            h.update(bloque)
            total += len(bloque)
            progreso(total, info.get("tamano") or 0)
    if h.hexdigest() != esperado:
        parcial.unlink(missing_ok=True)
        raise RuntimeError("El archivo descargado no coincide con su huella. No se instaló nada.")
    os.replace(parcial, destino)
    return destino


def instalar(ruta: Path) -> None:
    """Lanza el instalador en modo silencioso; cierra la app vieja y abre la nueva al terminar."""
    banderas = 0x00000008 | 0x00000200 if os.name == "nt" else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(ruta), "/SILENT", "/SP-", "/CLOSEAPPLICATIONS", "/NORESTART"],
                     close_fds=True, creationflags=banderas)
