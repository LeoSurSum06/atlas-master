"""Pruebas sin navegador: nombres, carpetas, firmas, sesión, revisión, descargas y actualizador."""
import io, json, os, sys, tempfile, shutil, time, threading, hashlib
from pathlib import Path
T = Path(tempfile.mkdtemp())
os.environ["APPDATA"] = str(T / "roaming"); os.environ["LOCALAPPDATA"] = str(T / "local")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import almacen, motor as M

# 1 rutas largas
c = Path("C:/Users/fredy/OneDrive/Documentos/UNIR/Clases") / ("X" * 90) / "4 Clases"
b = M.ajustar_base(c, "2026-04-07 1200 - " + "titulo largo " * 12)
assert len(str(c)) + 1 + len(b) + 10 <= 250, len(str(c)) + len(b)
assert M.ajustar_base(Path("C:/a"), "corto") == "corto"

# 2 búsqueda exacta: "Tema 1" no debe encontrar "Tema 1. Parte 2.pdf"
d = T / "sec"; d.mkdir()
(d / "Clase A. Parte 2.mp4").write_bytes(b"x")
assert M.buscar_existente(d, "Clase A") is None
(d / "Clase A.mp4").write_bytes(b"x")
assert M.buscar_existente(d, "Clase A").name == "Clase A.mp4"
(d / "Vacía.pdf").write_bytes(b"")
assert M.buscar_existente(d, "Vacía") is None
(d / "Parcial.mp4.part").write_bytes(b"x")
assert M.buscar_existente(d, "Parcial") is None

# 3 carpetas de materias repetidas
cursos = {
 "12015": {"nombre_corto": "Aula de Información General", "inicio": 1743465600},
 "14249": {"nombre_corto": "Aula de Información General", "inicio": 1769904000},
 "14428": {"nombre_corto": "Procesamiento del Lenguaje Natural", "inicio": 1769904000},
 "999":   {"nombre_corto": "Aula de Información General"},
}
M.asignar_carpetas(cursos)
cs = [cursos[k]["carpeta"] for k in cursos]
assert len({x.casefold() for x in cs}) == 4, cs
assert cursos["14428"]["carpeta"] == "Procesamiento del Lenguaje Natural"
print("carpetas:", cs)
antes = dict((k, v["carpeta"]) for k, v in cursos.items())
cursos["555"] = {"nombre_corto": "Procesamiento del Lenguaje Natural", "inicio": 1769904000}
M.asignar_carpetas(cursos)
assert all(cursos[k]["carpeta"] == v for k, v in antes.items()), "una carpeta asignada cambió"
assert cursos["555"]["carpeta"] != cursos["14428"]["carpeta"], cursos["555"]

# 4 firmas
assert M.cambio_real("t:1", "t:2") and M.cambio_real("h:a", "h:b")
assert not M.cambio_real("b:1", "b:2") and not M.cambio_real("u:1", "u:2") and not M.cambio_real(None, "t:1")
assert not M.cambio_real("t:1", "h:1") and not M.cambio_real("t:1", "t:1")

# 5 secreto y bloqueo
r = T / "s.bin"; almacen.guardar_secreto(r, [{"name": "a"}]); assert almacen.leer_secreto(r) == [{"name": "a"}]
assert almacen.leer_secreto(T / "no") is None
l1 = almacen.instancia_unica(); assert l1 is not None
assert almacen.instancia_unica() is None, "segunda instancia no bloqueada"
l1.close(); l2 = almacen.instancia_unica(); assert l2 is not None; l2.close()

# 6 motor sin navegador: revisión, limpieza, duplicados, guardar
cfg = almacen.Config(); per = cfg.crear("Prueba", str(T / "mat"))
est = almacen.Estado(per["id"])
eventos = []
class Mfalso(M.Motor):
    def __init__(s, *a):
        s.perfil, s.estado, s.emitir = per, est, lambda t, **k: eventos.append((t, k))
        s.dir_tmp = est.dir / "temporal"; s.dir_tmp.mkdir(parents=True, exist_ok=True)
        s._cancel = threading.Event(); s._prog_cache = {}; s._cont = {}
        s.listas = {}
        s.llamadas = []
    def _listo(s): pass
    def _secciones(s, cid): return {etq: "https://x/" + k for k, etq, *_ in M.SECCIONES}
for k in ("programacion", "temario", "audiovisuales", "clases"):
    def f(s, cid, url, k=k):
        s.llamadas.append(k); return s.listas.get(k, [])
    setattr(Mfalso, "_listar_" + k, f)
m = Mfalso()
cur = est.curso(14428); cur.update(nombre="PLN", nombre_corto="PLN", estado="en_curso"); M.asignar_carpetas(est.datos["cursos"])
m.listas = {
 "programacion": [{"key": "prog", "titulo": "Programación semanal", "base": "Programación semanal", "firma": "b:1"}],
 "temario": [{"key": "tema:01", "titulo": "Tema 01 - A", "base": "Tema 01 - A", "firma": "h:1"}],
 "audiovisuales": [{"key": "av:Intro", "titulo": "Intro", "base": "Intro", "original": "Intro", "ocurrencia": 0},
                   {"key": "av:Intro#2", "titulo": "Intro (2)", "base": "Intro (2)", "original": "Intro", "ocurrencia": 1},
                   {"key": "av:Viejo", "titulo": "Viejo", "base": "Viejo", "original": "Viejo", "ocurrencia": 0}],
 "clases": [{"key": "clase:c1", "titulo": "c1", "base": "c1", "disponible": False}],
}
m._t_escanear(["14428"], True)
it = est.curso(14428)["items"]
assert set(it) == {"prog", "tema:01", "av:Intro", "av:Intro#2", "av:Viejo", "clase:c1"}, set(it)
assert it["clase:c1"]["estado"] == "sin_grabacion"
nov = [e for e in eventos if e[0] == "novedades"][-1][1]
assert len(nov["items"]) == 5 and all(x["nuevo"] for x in nov["items"]) and nov["items"][0]["curso"] == "PLN"
# simula descarga de prog y tema guardando archivos
raiz = M.carpeta_de(per["carpeta"], est.curso(14428))
m._cont = {"i": 0, "n": 2, "ok": 0, "fallas": []}
tmp = m.dir_tmp / "dl_a.pdf"; tmp.write_bytes(b"%PDF uno")
it["prog"]["firma_remota"] = "b:1"; m._guardar(14428, "prog", tmp, raiz / "1 Programación semanal")
tmp = m.dir_tmp / "dl_b.pdf"; tmp.write_bytes(b"%PDF t1")
it["tema:01"]["firma_remota"] = "h:1"; m._guardar(14428, "tema:01", tmp, raiz / "2 Temario")
assert (raiz / "2 Temario" / "Tema 01 - A.pdf").read_bytes() == b"%PDF t1"
assert not list((raiz / "2 Temario").glob("*.part"))
# segunda revisión: video viejo desaparece, PDF de programación cambia solo en bytes, tema cambia etag
m.listas["audiovisuales"] = m.listas["audiovisuales"][:2]
m.listas["programacion"][0]["firma"] = "b:2"
m.listas["temario"][0]["firma"] = "h:2"
m.llamadas.clear()
m._t_escanear(["14428"], False)
it = est.curso(14428)["items"]
assert "av:Viejo" not in it, "no se limpió lo desaparecido"
assert it["prog"]["estado"] == "descargado", it["prog"]
assert it["tema:01"]["estado"] == "actualizado", it["tema:01"]
# revisión automática al rato: la programación no se regenera
m.llamadas.clear(); m._t_escanear(["14428"], True)
assert "programacion" not in m.llamadas, m.llamadas
# reemplazo del tema actualizado
m._cont = {"i": 0, "n": 1, "ok": 0, "fallas": []}
tmp = m.dir_tmp / "dl_c.pdf"; tmp.write_bytes(b"%PDF t2")
m._guardar(14428, "tema:01", tmp, raiz / "2 Temario")
assert (raiz / "2 Temario" / "Tema 01 - A.pdf").read_bytes() == b"%PDF t2"
assert it["tema:01"]["estado"] == "descargado" and it["tema:01"]["firma"] == "h:2"
# pedidos con clave inexistente no cuentan
calls = []
Mfalso._bajar_temario = lambda s, cid, url, carpeta, keys: calls.append(keys)
m._t_descargar([{"cid": "14428", "key": "tema:01"}, {"cid": "14428", "key": "no-existe"}, {"cid": "1", "key": "x"}])
fin = [e for e in eventos if e[0] == "descarga_fin"][-1][1]
assert fin["n"] == 1 and calls == [["tema:01"]], (fin, calls)
# sección que no carga: lo que faltaba cuenta como falla
def roto(s, cid, url, carpeta, keys): raise RuntimeError("no cargó")
Mfalso._bajar_temario = roto
m._t_descargar([{"cid": "14428", "key": "tema:01"}])
fin = [e for e in eventos if e[0] == "descarga_fin"][-1][1]
assert fin["fallas"] == ["Tema 01 - A"], fin

# 7 actualizador
import actualizador as A
assert A.numero("v1.2.3") == (1, 2, 3) and A.numero("1.10.0") > A.numero("1.9.9") and A.numero("x") is None
dato = b"instalador falso"
rel = {"tag_name": "v1.0.2", "body": "Cambios", "html_url": "https://github.com/LeoSurSum06/atlas-master/releases/tag/v1.0.2",
       "assets": [
         {"name": "AtlasMaster-Instalador-1.0.2.exe", "size": len(dato),
          "browser_download_url": A.PREFIJO + "v1.0.2/AtlasMaster-Instalador-1.0.2.exe",
          "digest": "sha256:" + hashlib.sha256(dato).hexdigest()},
         {"name": "AtlasMaster-Instalador-9.9.9.exe", "size": 1,
          "browser_download_url": "https://otro.sitio/malo.exe"}]}
class Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): self.close()
def falso(url, timeout):
    if url == A.API: return Resp(json.dumps(rel).encode())
    if url.startswith(A.PREFIJO): return Resp(dato)
    raise AssertionError("URL inesperada: " + url)
A._abrir = falso
info = A.buscar("1.0.1")
assert info and info["version"] == "1.0.2" and info["url"].startswith(A.PREFIJO), info
assert A.buscar("1.0.2") is None and A.buscar("2.0.0") is None
ruta = A.descargar(info, lambda h, t: None)
assert ruta.read_bytes() == dato; ruta.unlink()
info["sha256"] = "0" * 64
try:
    A.descargar(info, lambda h, t: None); raise SystemExit("aceptó un instalador con huella distinta")
except RuntimeError:
    pass
rel["assets"][0]["digest"] = None
try:
    A.descargar(A.buscar("1.0.1"), lambda h, t: None); raise SystemExit("aceptó un instalador sin huella")
except RuntimeError:
    pass

print("todas las pruebas pasaron")
shutil.rmtree(T)
