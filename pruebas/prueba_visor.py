"""Pruebas del visor local: rangos, clave, tipos permitidos y orden de las listas."""
import os, sys, tempfile, urllib.request, urllib.error
from pathlib import Path
T = Path(tempfile.mkdtemp())
os.environ["APPDATA"] = str(T / "roaming"); os.environ["LOCALAPPDATA"] = str(T / "local")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import motor as M, visor

# 1 cabecera Range
assert visor.rango(None, 100) is None
assert visor.rango("bytes=0-9", 100) == (0, 9)
assert visor.rango("bytes=90-", 100) == (90, 99)
assert visor.rango("bytes=-10", 100) == (90, 99)
assert visor.rango("bytes=50-500", 100) == (50, 99)
assert visor.rango("bytes=100-", 100) == "fuera"
assert visor.rango("bytes=0-1,5-6", 100) is None
assert visor.decodificar(visor.codificar("audiovisuales|ñ/ü 1")) == "audiovisuales|ñ/ü 1"

# 2 servidor
video = T / "clase.mp4"; video.write_bytes(bytes(range(256)) * 40)
pdf = T / "tema.pdf"; pdf.write_bytes(b"%PDF-1.5\n" + b"x" * 100)
otro = T / "secreto.txt"; otro.write_text("no")
mapa = {("1", "v"): video, ("1", "p"): pdf, ("1", "t"): otro}
v = visor.Visor(lambda cid, key: mapa.get((cid, key)))

def pedir(url, cab=None, metodo="GET"):
    r = urllib.request.Request(url, headers=cab or {}, method=metodo)
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), b""

u = v.url("1", "v")
assert u.startswith("http://127.0.0.1:")
st, h, cuerpo = pedir(u)
assert st == 200 and cuerpo == video.read_bytes() and h["Content-Type"] == "video/mp4", (st, h)
assert h.get("Accept-Ranges") == "bytes" and "no-store" in h.get("Cache-Control", "")
st, h, cuerpo = pedir(u, {"Range": "bytes=100-199"})
assert st == 206 and cuerpo == video.read_bytes()[100:200] and h["Content-Range"] == f"bytes 100-199/{video.stat().st_size}", h
st, h, _ = pedir(u, {"Range": f"bytes={video.stat().st_size}-"})
assert st == 416, st
st, h, cuerpo = pedir(u, metodo="HEAD")
assert st == 200 and cuerpo == b"" and int(h["Content-Length"]) == video.stat().st_size
st, h, cuerpo = pedir(v.url("1", "p"))
assert st == 200 and h["Content-Type"] == "application/pdf" and cuerpo.startswith(b"%PDF")
# tipo no permitido, pieza desconocida, clave falsa y rutas raras
assert pedir(v.url("1", "t"))[0] == 404
assert pedir(v.url("1", "nada"))[0] == 404
puerto = u.split("/")[2]
_, _, ruta = u.partition(puerto)
falsa = "/" + "0" * len(ruta.split("/")[1]) + "/" + "/".join(ruta.split("/")[2:])
assert pedir(f"http://{puerto}{falsa}")[0] == 404
assert pedir(f"http://{puerto}/")[0] == 404
assert pedir(f"http://{puerto}/../../etc/passwd")[0] == 404
v.cerrar()
print("visor: servidor ok")

# 3 orden para ver
clases = [{"key": "b", "base": "2026-03-10 1800 - Sesión 2", "orden": 0},
          {"key": "a", "base": "2026-03-03 1800 - Sesión 1", "orden": 1},
          {"key": "z", "base": "sin-fecha - Repaso", "orden": 2},
          {"key": "c", "base": "2026-04-01 0900 - Sesión 3", "orden": 3}]
assert [x["key"] for x in M.orden_para_ver("clases", clases)] == ["a", "b", "c", "z"]
av = [{"key": "y", "orden": 2, "titulo": "B"}, {"key": "x", "orden": 1, "titulo": "A"}, {"key": "w", "orden": None, "titulo": "C"}]
assert [x["key"] for x in M.orden_para_ver("audiovisuales", av)] == ["x", "y", "w"]

# 4 resolver archivo: ruta guardada, y si no existe, la búsqueda por nombre
raiz = T / "UNIR"; sec = raiz / "Materia" / "4 Clases"; sec.mkdir(parents=True)
f = sec / "2026-03-03 1800 - Sesión 1.mp4"; f.write_bytes(b"x")
cur = {"carpeta": "Materia"}
item = {"archivo": "Materia/4 Clases/2026-03-03 1800 - Sesión 1.mp4", "base": "2026-03-03 1800 - Sesión 1"}
cd = lambda r, c: Path(r) / c["carpeta"]
assert visor.resolver_archivo(raiz, cur, item, "4 Clases", cd, M.buscar_existente) == f
item2 = {"archivo": "otra/ruta.mp4", "base": "2026-03-03 1800 - Sesión 1"}
assert visor.resolver_archivo(raiz, cur, item2, "4 Clases", cd, M.buscar_existente) == f
item3 = {"base": "No existe"}
assert visor.resolver_archivo(raiz, cur, item3, "4 Clases", cd, M.buscar_existente) is None
print("visor: todas las pruebas pasaron")
