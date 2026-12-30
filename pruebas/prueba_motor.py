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
assert "av:Viejo" in it, "una sola lista incompleta no debe quitar una pieza pendiente"
m._t_escanear(["14428"], False); assert it["av:Viejo"]["ausencias"] == 2
m._t_escanear(["14428"], False); assert "av:Viejo" not in it, "no se limpió lo desaparecido"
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

# 9 lectura de materias y detección de bloqueo del campus (fallo de la 1.0.1)
ahora_s = 1_800_000_000
r = M.clasificar_por_fechas([{"id": 1, "inicio": ahora_s - 10, "fin": ahora_s + 10},
                             {"id": 2, "inicio": ahora_s + 99, "fin": 0},
                             {"id": 3, "inicio": ahora_s - 99, "fin": ahora_s - 5},
                             {"id": 4, "inicio": 0, "fin": 0}], ahora_s)
assert [c["id"] for c in r["inprogress"]] == [1, 4] and r["future"][0]["id"] == 2 and r["past"][0]["id"] == 3

per2 = cfg.crear("Bloqueo", str(T / "mat2")); est2 = almacen.Estado(per2["id"])
class Pag:
    url = M.CAMPUS + "/my/"
    def __init__(s): s.respuestas = []
    def evaluate(s, js, *a): return s.respuestas.pop(0) if s.respuestas else {"error": "x"}
    def goto(s, url, **k): s.url = url
    def wait_for_url(s, *a, **k): pass
class Mc(M.Motor):
    def __init__(s):
        s.perfil, s.estado = per2, est2
        s.ev = []; s.emitir = lambda t, **k: s.ev.append((t, k))
        s._cancel = threading.Event(); s.page = Pag(); s._visible = False
        s.cargas = []; s.abiertos = 0; s.enlaces = []
    def _listo(s): pass
    def _ir(s, url): s.page.url = url
    def _campus_listo(s, espera=0): return s.cargas.pop(0) if s.cargas else {"moodle": True, "anonimo": False, "titulo": ""}
    def _enlaces_cursos(s): return s.enlaces
    def _abrir(s, visible): s.abiertos += 1
    def _guardar_sesion(s): pass
    def _log(s, t): s.ev.append(("log", {"t": t}))
    def _eval(s, js, arg=None, segundos=45): return s.page.evaluate(js)

mc = Mc()
# a) Akamai devuelve su página en /my/: se pasa al modo oculto y se reintenta
mc.cargas = [{"moodle": False, "anonimo": False, "titulo": "Access Denied"},
             {"moodle": True, "anonimo": False, "titulo": "Inicio"}]
mc.page.respuestas = ["Fredy"]
assert mc._verificar() is True and mc.abiertos == 1 and est2.datos["modo_nav"] == "oculto"
# b) bloqueado también en modo oculto: no se da la sesión por buena
mc.cargas = [{"moodle": False, "anonimo": False, "titulo": "Access Denied"}]
assert mc._verificar() is False and mc.abiertos == 1
assert mc.ev[-1][0] == "sesion" and mc.ev[-1][1]["estado"] == "requerida"
# c) sesión caducada
mc.cargas = [{"moodle": False, "anonimo": True, "titulo": ""}]
assert mc._verificar() is False
# d) clasificación normal
mc.ev.clear()
mc.page.respuestas = [{"inprogress": [{"id": 10, "nombre": "Visión artificial (PER 1)", "categoria": "", "inicio": 1, "fin": 0}],
                       "future": [], "past": [{"id": 11, "nombre": "Estadística (PER 1)", "categoria": "", "inicio": 1, "fin": 2}]}]
mc._t_cursos()
assert est2.datos["cursos"]["10"]["estado"] == "en_curso" and est2.datos["cursos"]["11"]["estado"] == "cursada"
assert not [e for e in mc.ev if e[0] == "aviso"]
# e) una clasificación falla: se piden todas y se clasifican por fechas
mc.page.respuestas = [{"todas": [{"id": 12, "nombre": "Redes (PER 1)", "categoria": "", "inicio": 1, "fin": 0}]}]
mc._t_cursos()
assert est2.datos["cursos"]["12"]["estado"] == "en_curso"
# f) la clasificación falla dos veces: plan B por enlaces, sin borrar lo sabido
mc.ev.clear(); mc.page.respuestas = [{"error": "HTTP 403"}, {"error": "HTTP 403"}]
mc.enlaces = [{"id": 10, "nombre": "otro nombre", "categoria": ""}, {"id": 13, "nombre": "Nueva", "categoria": ""}]
mc._t_cursos()
assert est2.datos["cursos"]["10"]["estado"] == "en_curso" and est2.datos["cursos"]["10"]["nombre"] == "Visión artificial (PER 1)"
assert est2.datos["cursos"]["13"]["estado"] == "sin_clasificar"
assert any(e[0] == "aviso" and "clasificación" in e[1]["mensaje"] for e in mc.ev)
# g) todo falla: aviso con el detalle y la lista intacta
mc.ev.clear(); mc.page.respuestas = [{"error": "HTTP 403"}, {"error": "HTTP 403"}]; mc.enlaces = []
mc._t_cursos()
av = [e for e in mc.ev if e[0] == "aviso"]
assert av and "HTTP 403" in av[0][1]["mensaje"] and "13" in est2.datos["cursos"]
assert [e for e in mc.ev if e[0] == "cursos"]

# 10 una sección trabada no detiene la revisión de las demás
eventos.clear()
def trabado(s, cid, url): raise RuntimeError("UNIR dejó de enviar el archivo")
Mfalso._listar_programacion = trabado
m.llamadas.clear()
m._t_escanear(["14428"], False)
assert m.llamadas == ["temario", "audiovisuales", "clases"], m.llamadas
assert any(e[0] == "aviso" and "Programación semanal no respondió" in e[1]["mensaje"] for e in eventos)
assert [e for e in eventos if e[0] == "novedades"]

# 11 Detener descarta lo que esperaba en la cola (antes, «Revisar en curso» seguía tras detener «cursos»)
class Mq(M.Motor):
    def __init__(s):
        import queue as q
        s._q = q.Queue(); s._cancel = threading.Event()
mq = Mq(); mq.tarea("cursos"); mq.tarea("revisar_en_curso")
mq.cancelar()
assert mq._q.empty() and mq._cancel.is_set()
mq.tarea("cursos"); mq._q.put(None); mq.cancelar()
assert mq._q.get_nowait() is None and mq._q.empty()

# 12 el vigilante cierra Edge si Detener no responde
muertos = []
M.matar_navegador = lambda pid: muertos.append(pid)
M.VIGILANTE_DETENER = 1
class Mv(M.Motor):
    def __init__(s):
        s.perfil, s.estado = per2, est2
        s._cancel = threading.Event(); s.ocupado = True
        s._paso, s._t_paso, s._t_cancel = "clic para descargar", time.time(), 0.0
        s._hilo = threading.Thread(target=time.sleep, args=(4,)); s._hilo.start()
mv = Mv(); mv._cancel.set()
mv._vigilante()
assert muertos == [per2["id"]], muertos

# 13 la revisión automática reintenta sola las descargas que fallaron, hasta REINTENTOS_MAX
its = m.estado.curso("14428")["items"]
claves = list(its)[:3]
for k in claves:
    its[k]["estado"] = "pendiente"; its[k].pop("fallos", None)
m._cont = {"i": 0, "n": 1, "ok": 0, "fallas": []}
m._fallo(its[claves[0]], RuntimeError("x"))
assert its[claves[0]]["fallos"] == 1
its[claves[1]]["fallos"] = M.REINTENTOS_MAX          # agotado: ya no se reintenta solo
pedidos = []
m._escanear_curso = lambda cid, desde, auto: None
m._t_descargar = lambda ped: pedidos.append(ped)
m._t_escanear(["14428"], False)
assert pedidos == [], pedidos                         # a mano: solo pregunta
m._t_escanear(["14428"], True)
assert pedidos == [[{"cid": "14428", "key": claves[0]}]], pedidos
assert any(e[0] == "aviso" and "Reintentando 1 descarga" in e[1]["mensaje"] for e in eventos)
assert [x for x in M.detalle_curso(m.estado.copia(), "14428")["secciones"] for y in x["items"] if y.get("fallos")]

# 14 cerrar en pleno trabajo (Regresar a inicio) descarta la cola: la tarea siguiente no llega a arrancar
hechas = []
class Mcola(M.Motor):
    def _t_larga(self):
        hechas.append("larga")
        while True:
            self._chk(); time.sleep(0.02)
    def _t_otra(self): hechas.append("otra")
mq = Mcola(per, est, lambda *a, **k: None)
mq.tarea("larga"); mq.tarea("otra")
fin = time.time() + 15
while not hechas and time.time() < fin: time.sleep(0.02)
assert mq.cerrar() and hechas == ["larga"], hechas

# 15 el registro del inicio de sesión no lleva parámetros, correos ni códigos
assert M.ruta_segura("https://crosscutting.unir.net/login?user=a@b.c&x=1#t") == "crosscutting.unir.net/login"
assert M.ruta_segura("https://x.unir.net/u/ana%40b.c/" + "f" * 50 + "/fin") == "x.unir.net/u/…/…/fin"

# 16 cada cinta usa su campus; un valor raro en el estado no saca a la app de unir.net
mc2 = Mc(); assert mc2.campus == M.CAMPUS
est2.datos["campus"] = "https://campusvirtual.educacion.unir.net"
assert mc2.campus == "https://campusvirtual.educacion.unir.net" and mc2._en_mi_campus(mc2.campus + "/my/")
assert not mc2._en_mi_campus(M.CAMPUS + "/my/")
for malo in ("https://unir.net.malo.com", "http://campusonline.unir.net", "https://malo.com/x.unir.net", 7):
    est2.datos["campus"] = malo; assert mc2.campus == M.CAMPUS, malo

# 17 una descarga que nunca empieza cuenta como fallo, y se reintenta sola pocas veces
its[claves[2]].update(estado="pendiente"); its[claves[2]].pop("fallos", None)
m._cont = {"i": 0, "n": 1, "ok": 0, "fallas": []}
m._guardar(14428, claves[2], None, T)
assert its[claves[2]]["fallos"] == 2 and len(m._cont["fallas"]) == 1
assert "el campus no empezó la descarga" in (est.dir / "registro.log").read_text(encoding="utf-8")
assert {"cid": "14428", "key": claves[2]} in M.para_reintentar(m.estado.datos, ["14428"])
m._guardar(14428, claves[2], None, T); m._guardar(14428, claves[2], None, T)
assert {"cid": "14428", "key": claves[2]} not in M.para_reintentar(m.estado.datos, ["14428"])

# 18 una clase se reconoce por fecha y hora aunque el campus cambie su nombre
P, Q = "2026-09-10 0600 - 696073 CODIGO", "2026-09-10 0600 - Semana 1"
def it_(base, estado): return {"seccion": "clases", "base": base, "titulo": base, "estado": estado}
def en_(base, disp): return {"key": "clase:" + base, "base": base, "titulo": base, "disponible": disp}
its = {"clase:" + Q: it_(Q, "descargado"), "clase:" + P: it_(P, "sin_grabacion")}
r = M.unificar_clases(its, [en_(P, False)])                       # descargada y vuelve el código: se queda la descargada
assert list(its) == ["clase:" + Q] and r[0]["key"] == "clase:" + Q, (its, r)
its = {"clase:" + Q: it_(Q, "pendiente")}
r = M.unificar_clases(its, [en_(P, False)]); assert r[0]["key"] == "clase:" + Q and r[0]["disponible"] and its
its = {"clase:" + P: it_(P, "sin_grabacion")}
r = M.unificar_clases(its, [en_(Q, True)]); assert r[0]["key"] == "clase:" + Q and not its   # llega el nombre real
its = {"clase:" + P: it_(P, "descargado")}
r = M.unificar_clases(its, [en_(Q, True)]); assert r[0]["key"] == "clase:" + P and its        # no se baja dos veces
dos = [en_("2026-09-10 0600 - Grupo A", True), en_("2026-09-10 0600 - Grupo B", True)]
its = {"clase:" + Q: it_(Q, "pendiente")}
assert M.unificar_clases(its, dos) == dos and its                 # dos clases a la misma hora: no se tocan
assert M.sesion_de("sin-fecha 0600 - x") == "" and M.sesion_de("2026-09-10  - x") == ""

# 19 nombre de las carpetas de Documentación
D = "Documentación + ANA PÉREZ"
assert M.nombre_carpeta(D + " Grupo/s Ver Nº de subcarpetas 3", ["Documentación", D]) == D
assert M.nombre_carpeta("Ver", ["Desarrollo Sostenible", D]) == D
assert M.nombre_carpeta("Recursos Grupo/s Ver Nº de archivos 24", []) == "Recursos"
assert M.nombre_carpeta("", []) == ""

print("todas las pruebas pasaron")
shutil.rmtree(T)

# Las llamadas internas a Playwright (_impl_obj) deben cuadrar con la versión instalada:
# en la 1.66 esos métodos dejaron de tener valores por defecto y la app falló al cerrar Edge.
import inspect as _insp
from playwright._impl.browser_context import BrowserContext as _BC
from playwright._impl.page import Page as _PG
from playwright._impl.download import Download as _DL
_insp.signature(_BC.close).bind(None, None)
_insp.signature(_BC.cookies).bind(None, None)
_insp.signature(_BC.add_cookies).bind(None, [])
_insp.signature(_PG.close).bind(None, None, None)
_insp.signature(_PG.evaluate).bind(None, "1", None)
_insp.signature(_DL.failure).bind(None)
_insp.signature(_DL.path).bind(None)
print("firmas internas de Playwright: ok")
