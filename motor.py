"""Trabajo con el campus de UNIR: sesión, materias, revisión y descargas.

Playwright solo admite un hilo, así que todo el trabajo con el navegador pasa por
una cola que atiende un único hilo ("motor"). La interfaz recibe avisos por `emitir`.
"""

import asyncio
import hashlib
import os
import queue
import re
import shutil
import threading
import time
import unicodedata
import uuid
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.sync_api import TimeoutError as PWTimeout

from almacen import ahora, guardar_secreto, leer_secreto

CAMPUS = "https://campusonline.unir.net"
# UNIR reparte las titulaciones en varios campus iguales; una cuenta solo existe en los suyos.
OTROS_CAMPUS = ("https://campusvirtual.educacion.unir.net",)
PORTAL = "https://campusvirtual.unir.net/"  # su botón «Acceder a mis aulas» lleva al campus de cada cuenta
RE_MY = re.compile(r"^(https://(?:[a-z0-9-]+\.)+unir\.net)/my/")

# clave, nombre en el campus, carpeta, lado del casete
SECCIONES = [
    ("programacion", "Programación semanal", "1 Programación semanal", "A"),
    ("temario", "Temario", "2 Temario", "A"),
    ("documentacion", "Documentación", "5 Documentación", "A"),
    ("audiovisuales", "Recursos audiovisuales", "3 Recursos audiovisuales", "B"),
    ("clases", "Clases", "4 Clases", "B"),
]
OTROS_NOMBRES = {"Temas": "Temario"}  # el campus de Educación llama así al Temario
CLASIF = {"inprogress": "en_curso", "future": "por_cursar", "past": "cursada"}
MESES = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7,
         "ago": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12}
MAX_RUTA = 250          # Windows corta en 260 caracteres; se deja margen para .part
PROG_CADA_HORAS = 20    # la revisión automática regenera la programación como mucho una vez al día
VIDEO_MAX_MEMORIA = 400 * 1_048_576
VIGILANTE_DETENER = 20    # segundos que se espera a Detener antes de cerrar Edge a la fuerza
DESCARGA_INICIO = 90       # segundos que se espera a que empiece un video; lo normal son 2 o 3
DESCARGA_CON_PESTANA = 120  # segundos si el reproductor ya abrió la pestaña de la descarga
PESTANA_EN_BLANCO = 20     # segundos que se da a la pestaña que ya llegó al archivo antes de pedirlo directamente
TROZO = 16 * 1_048_576     # tamaño de cada parte cuando el video se pide directamente
REVISION_FALLOS = 2        # al subirlo, los videos que agotaron sus intentos vuelven a probarse solos
DESCARGA_SIN_AVANCE = 180  # segundos sin recibir datos antes de dar una descarga por perdida
REINTENTOS_MAX = 5         # intentos fallidos tras los que la revisión automática deja de reintentar
AUSENCIAS_MAX = 3          # revisiones seguidas sin ver una pieza pendiente antes de quitarla
IGNORAR_CLASE = re.compile(r"^(Duración|Impartidor|He visto|No has|Has asistido|Ver grabación|Descarga)")


JS_MOODLE_O_ANONIMO = r"""() => (typeof M !== 'undefined' && M.cfg && M.cfg.sesskey)
    || (document.body && document.body.classList.contains('notloggedin'))"""

# Página de error del campus cuando no tiene ninguna cuenta ligada al usuario que inició sesión.
JS_CUENTA_RECHAZADA = r"""() => /(^|\.)unir\.net$/.test(location.hostname) && !!document.body
    && /no existe ninguna cuenta asociada a tu usuario/i.test(document.body.innerText)"""

# Diagnóstico: enlaces, botones y títulos de una página, para aprender cómo ofrece el campus sus archivos.
# Lo que habla de documentos o descargas va primero, aunque esté dentro de un menú cerrado.
JS_ESTRUCTURA = r"""() => { const todos = [...document.querySelectorAll('h1,h2,h3,h4,button,a,select,video,iframe,[role=button],[role=tab]')]
        .filter(e => !e.closest('.usermenu, #usernavigation, [id*="user-menu"], [class*="userinitials"]'));  // sin el nombre de la persona
    const clave = e => /documentaci|descarg/i.test((e.textContent || '') + (e.title || ''));
    return [...todos.filter(clave).slice(0, 60), ...todos.filter(e => !clave(e) && (e.offsetParent !== null
        || e.tagName === 'IFRAME')).slice(0, 110)].map(e => {
        const c = s => (s || '').trim().replace(/\s+/g, ' ');
        const u = e.href || e.src || '';
        let r = ''; try { const x = new URL(u); r = x.protocol === 'blob:' ? 'blob:' : x.hostname + x.pathname; } catch (_) {}
        return [e.tagName.toLowerCase(), c(e.id), c(typeof e.className === 'string' ? e.className : '').slice(0, 70),
                c(e.title || e.getAttribute('aria-label')).slice(0, 60), c(e.innerText || e.textContent).slice(0, 70),
                r.slice(0, 120), e.disabled ? 'DESACTIVADO' : '',
                e.offsetParent === null ? 'oculto' : ''].join(' ; '); }); }"""

JS_DENTRO_DE_MOODLE = r"""() => typeof M !== 'undefined' && !!(M.cfg && M.cfg.sesskey)
    && !!document.body && !document.body.classList.contains('notloggedin')"""

# Pide las materias al propio Moodle, con la sesión de la página. Si alguna clasificación
# falla, se piden todas juntas y se clasifican por fechas.
JS_CLASIFICACION = r"""async () => {
    if (typeof M === 'undefined' || !M.cfg || !M.cfg.sesskey)
        return {error: 'la página no es el campus (' + location.pathname + ', «' + document.title.slice(0, 60) + '»)'};
    const fn = 'core_course_get_enrolled_courses_by_timeline_classification';
    const pedir = async (c) => {
        const r = await fetch(M.cfg.wwwroot + '/lib/ajax/service.php?sesskey=' + encodeURIComponent(M.cfg.sesskey) + '&info=' + fn, {
            method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify([{index: 0, methodname: fn,
                args: {offset: 0, limit: 0, classification: c, sort: 'fullname'}}])});
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const j = await r.json();
        if (!Array.isArray(j) || !j[0]) throw new Error('respuesta vacía');
        if (j[0].error) throw new Error((j[0].exception && (j[0].exception.errorcode || j[0].exception.message)) || 'error');
        return j[0].data.courses.map(x => ({id: x.id, nombre: x.fullname,
            categoria: x.coursecategory || '', inicio: x.startdate, fin: x.enddate}));
    };
    const out = {}, errores = [];
    for (const c of ['inprogress', 'future', 'past']) {
        try { out[c] = await pedir(c); } catch (e) { errores.push(c + ': ' + e.message); }
    }
    if (!errores.length) return out;
    try { return {todas: await pedir('all')}; } catch (e) { errores.push('all: ' + e.message); }
    return {error: errores.join('; ')};
}"""


JS_USUARIO = r"""async () => {
    try {
        const r = await fetch(M.cfg.wwwroot + '/lib/ajax/service.php?sesskey=' + encodeURIComponent(M.cfg.sesskey)
            + '&info=core_webservice_get_site_info', {method: 'POST', credentials: 'same-origin',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify([{index: 0, methodname: 'core_webservice_get_site_info', args: {}}])});
        const j = await r.json();
        if (j[0] && !j[0].error && j[0].data.fullname) return j[0].data.fullname;
    } catch (e) {}
    const e = document.querySelector('.usermenu .usertext, .userbutton .usertext, #usernavigation .usertext');
    if (e && e.textContent.trim()) return e.textContent.trim();
    const i = document.querySelector('#user-menu-toggle .userinitials, #user-menu-toggle img');
    return i ? (i.getAttribute('title') || i.getAttribute('aria-label') || i.getAttribute('alt') || '').trim() : '';
}"""


def clasificar_por_fechas(cursos: list[dict], ahora_s: float) -> dict:
    """Reparte las materias en curso, por cursar y cursadas según sus fechas de Moodle."""
    out = {"inprogress": [], "future": [], "past": []}
    for c in cursos:
        inicio, fin = c.get("inicio") or 0, c.get("fin") or 0
        if inicio and inicio > ahora_s:
            out["future"].append(c)
        elif fin and fin < ahora_s:
            out["past"].append(c)
        else:
            out["inprogress"].append(c)
    return out


def ruta_segura(url: str) -> str:
    """Dominio y ruta de una dirección para el registro: sin parámetros, correos ni códigos largos."""
    u = urlsplit(url)
    partes = ["…" if "@" in p or "%40" in p.lower() or len(p) > 40 else p for p in u.path.split("/")]
    return (u.hostname or "") + "/".join(partes)


def matar_navegador(perfil_id: str) -> None:
    """Cierra a la fuerza el Edge de un perfil (solo Windows). Se usa cuando Edge deja de
    responder o quedó abierto de una sesión anterior y bloquea la carpeta del perfil."""
    if os.name != "nt" or not re.fullmatch(r"[0-9a-f]{12}", perfil_id or ""):
        return
    import subprocess
    filtro = f"*\\perfiles\\{perfil_id}\\navegador*"
    orden = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | "
             f"Where-Object {{ $_.CommandLine -like '{filtro}' }} | "
             "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", orden],
                       timeout=30, capture_output=True, creationflags=0x08000000)
    except Exception:
        pass


class SesionVencida(Exception):
    pass


class Cancelado(Exception):
    pass


# ---------------- utilidades ----------------

def limpiar(nombre: str, maxlen: int = 110) -> str:
    """Nombre de archivo válido en Windows."""
    nombre = unicodedata.normalize("NFC", nombre or "")
    nombre = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", nombre)
    nombre = re.sub(r"\s+", " ", nombre).strip()
    nombre = nombre[:maxlen].rstrip(" .")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", nombre):
        nombre = "_" + nombre
    return nombre or "sin nombre"


def nombre_curso(texto: str) -> str:
    t = re.sub(r"^El curso es destacado\s*Nombre del curso\s*", "", (texto or "").strip())
    t = re.sub(r"\s*\(E\).*$", "", t)
    t = re.sub(r"\s*\(PER.*$", "", t)
    t = re.sub(r"\s*[‐\-–]\s*PER\s*\d+.*$", "", t)
    return limpiar(t, 90)


def fecha_iso(texto: str) -> str | None:
    m = re.search(r"(\d{1,2})\s+([a-zñ]+)\.?\s+(\d{4})", (texto or "").lower())
    if not m or m.group(2)[:3] not in MESES:
        return None
    return f"{m.group(3)}-{MESES[m.group(2)[:3]]:02d}-{int(m.group(1)):02d}"


def base_clase(textos: list[str]) -> str:
    fecha = next((f for f in map(fecha_iso, textos) if f), None) or "sin-fecha"
    hora, idx = "", 0
    for n, t in enumerate(textos):
        m = re.match(r"^(\d{1,2}):(\d{2})", t)
        if m:
            hora, idx = f"{int(m.group(1)):02d}{m.group(2)}", n + 1
            break
    titulo = next((t for t in textos[idx:] if not IGNORAR_CLASE.match(t)), "Clase")
    return limpiar(re.sub(r"\s+", " ", f"{fecha} {hora} - {titulo}"))


def base_tema(titulo: str, i: int) -> tuple[str, str]:
    titulo = re.sub(r"\s*Ver esquema.*$", "", titulo or "", flags=re.S).strip()
    m = re.match(r"Tema\s*(\d+)\.?\s*(.*)", titulo, re.I)
    if m:
        n = int(m.group(1))
        return f"tema:{n:02d}", limpiar(f"Tema {n:02d} - {m.group(2)}")
    return f"tema:x{i:02d}", limpiar(titulo or f"Tema {i:02d}")


def ajustar_base(carpeta: Path, base: str) -> str:
    """Recorta el nombre para que la ruta completa no pase del límite de Windows."""
    libre = MAX_RUTA - len(str(carpeta)) - 1 - 10
    if len(base) <= libre:
        return base
    return base[:max(libre, 24)].rstrip(" .") or "pieza"


def mismos_archivos(carpeta: Path, base: str) -> list[Path]:
    """Archivos de la carpeta cuyo nombre, sin la extensión, es exactamente `base`."""
    if not carpeta.is_dir():
        return []
    objetivo = ajustar_base(carpeta, base).casefold()
    return [p for p in carpeta.iterdir()
            if p.is_file() and p.stem.casefold() == objetivo
            and p.suffix.lower() not in (".part", ".tmp")]


def buscar_existente(carpeta: Path, base: str) -> Path | None:
    for p in mismos_archivos(carpeta, base):
        if p.stat().st_size > 0:
            return p
    return None


def sesion_de(base: str) -> str:
    """Fecha y hora de una clase, que la identifican mejor que el nombre: el campus muestra a veces un
    código provisional antes del nombre definitivo. Vacío si la clase no tiene fecha."""
    m = re.match(r"\d{4}-\d\d-\d\d \d{4}(?= - )", base or "")
    return m[0] if m else ""


def unificar_clases(items: dict, encontrados: list[dict]) -> list[dict]:
    """Casa cada clase encontrada con la que ya se conocía de la misma fecha y hora, aunque haya cambiado
    de nombre, y quita de `items` los duplicados sin descargar. Dos clases a la misma hora no se tocan."""
    veces: dict[str, int] = {}
    for e in encontrados:
        veces[sesion_de(e["base"])] = veces.get(sesion_de(e["base"]), 0) + 1
    out = []
    for e in encontrados:
        s = sesion_de(e["base"])
        if not s or veces[s] > 1:
            out.append(e)
            continue
        previas = [k for k, it in items.items() if it.get("seccion") == "clases" and sesion_de(it.get("base") or "") == s]
        guardadas = [k for k in previas if items[k].get("estado") in ("descargado", "actualizado")]
        conserva = e["key"]
        if guardadas:
            conserva = e["key"] if e["key"] in guardadas else guardadas[0]
        elif not e.get("disponible", True):  # nombre provisional: manda el que ya tenía grabación
            conserva = next((k for k in previas if items[k].get("estado") == "pendiente"), e["key"])
        for k in previas:
            if k != conserva and k not in guardadas:
                del items[k]
        if conserva != e["key"]:
            it = items[conserva]
            e = dict(e, key=conserva, base=it["base"], titulo=it.get("titulo") or it["base"], disponible=True)
        out.append(e)
    return out


def nombre_carpeta(enlace: str, titulos: list[str]) -> str:
    """Nombre de una carpeta: el título de su página que aparece en el enlace. El enlace solo no basta,
    porque puede decir «Ver» o llevar también el número de archivos y la fecha."""
    en_enlace = [t for t in titulos if t.casefold() in enlace.casefold()]
    if en_enlace:
        return max(en_enlace, key=len)
    limpio = re.split(r"\s*(?:Grupo/s|Nº de |Última modificación)", enlace)[0].strip()
    if limpio and limpio.casefold() not in ("ver", "descargar carpeta", "documentación"):
        return limpio
    propios = [t for t in titulos if t.casefold() != "documentación"]
    return next((t for t in propios if t.casefold().startswith("documentación")), propios[0] if propios else limpio)


def pieza_documento(cmid: int, carpeta: str, href: str) -> dict | None:
    """Una pieza a partir del enlace de un archivo de una carpeta de Moodle:
    …/pluginfile.php/<contexto>/mod_folder/content/<revisión>/<subcarpetas>/<archivo>"""
    m = re.search(r"/mod_folder/content/\d+/(.+)$", urlsplit(href).path)
    if not m:
        return None
    *subs, archivo = [unquote(x) for x in m[1].split("/")]
    tallo, punto, ext = archivo.rpartition(".")
    if not punto or not tallo:
        tallo, ext = archivo, ""
    ruta = "/".join([*subs, archivo])
    return {"key": f"doc:{cmid}:{hashlib.sha1(ruta.encode()).hexdigest()[:12]}", "ext": ext.lower(),
            "titulo": " / ".join([carpeta, *subs, archivo]), "base": limpiar(tallo, 90), "url": href,
            "sub": "/".join(limpiar(x, 60) for x in [carpeta, *subs])}


def separar_repetidos(piezas: list[dict]) -> list[dict]:
    """Guía.pdf y Guía.docx en la misma carpeta necesitan nombres distintos: la app reconoce
    cada pieza por su nombre sin extensión."""
    grupos: dict[tuple, list[dict]] = {}
    for p in piezas:
        grupos.setdefault((p["sub"].casefold(), p["base"].casefold()), []).append(p)
    for g in grupos.values():
        if len(g) > 1:
            for n, p in enumerate(g):
                otros = [x["ext"] for x in g[:n]]
                p["base"] += f" ({p['ext'] or 'archivo'}{'' if p['ext'] not in otros else ' ' + str(n + 1)})"
    return piezas


def asignar_carpetas(cursos: dict) -> None:
    """Da a cada materia una carpeta propia. Si dos materias se llaman igual, añade el periodo.
    Una carpeta ya asignada no cambia, para no perder lo descargado."""
    usadas = {c["carpeta"].casefold() for c in cursos.values() if c.get("carpeta")}
    grupos: dict[str, int] = {}
    for c in cursos.values():
        if c.get("nombre_corto"):
            k = c["nombre_corto"].casefold()
            grupos[k] = grupos.get(k, 0) + 1
    for cid in sorted(cursos, key=lambda x: int(x) if str(x).isdigit() else 0):
        c = cursos[cid]
        if c.get("carpeta") or not c.get("nombre_corto"):
            continue
        base = limpiar(c["nombre_corto"], 90)
        nombre = base
        if grupos.get(c["nombre_corto"].casefold(), 0) > 1 or nombre.casefold() in usadas:
            periodo = time.strftime("%Y-%m", time.gmtime(c["inicio"] + 43200)) if c.get("inicio") else f"id {cid}"
            nombre = f"{base} ({periodo})"
            if nombre.casefold() in usadas:
                nombre = f"{base} ({periodo}, id {cid})"
        c["carpeta"] = nombre
        usadas.add(nombre.casefold())


def carpeta_de(raiz, cur: dict) -> Path:
    return Path(raiz) / (cur.get("carpeta") or limpiar(cur.get("nombre_corto") or "Curso", 90))


def firma_pdf(ruta: Path) -> str:
    """Huella del texto del PDF, sin las líneas que cambian cada vez que se genera."""
    try:
        from pypdf import PdfReader
        texto = "\n".join((pg.extract_text() or "") for pg in PdfReader(str(ruta)).pages)
        lineas = [l for l in texto.splitlines()
                  if not re.search(r"(?i)(generad|impres|descargad|fecha de emisi)", l)]
        texto = re.sub(r"\s+", " ", " ".join(lineas)).strip()
        if texto:
            return "t:" + hashlib.sha1(texto.encode("utf-8")).hexdigest()
    except Exception:
        pass
    return "b:" + hashlib.sha1(ruta.read_bytes()).hexdigest()


def misma_clase(a: str | None, b: str | None) -> bool:
    return bool(a and b and a[:2] == b[:2])


def cambio_real(a: str | None, b: str | None) -> bool:
    """Solo las huellas de texto (t:) y de cabeceras HTTP (h:) sirven para decir que UNIR cambió algo.
    La de bytes (b:) cambia cada vez que se genera el PDF y la de URL (u:) es solo un respaldo."""
    return misma_clase(a, b) and a[:2] in ("t:", "h:") and a != b


# ---------------- resúmenes para la interfaz ----------------

def _cuentas(items: dict) -> dict:
    sec = {k: {"total": 0, "descargados": 0, "pendientes": 0} for k, *_ in SECCIONES}
    for it in items.values():
        s = sec.get(it.get("seccion"))
        if s is None or it.get("estado") == "sin_grabacion":
            continue
        s["total"] += 1
        if it.get("estado") == "descargado":
            s["descargados"] += 1
        else:
            s["pendientes"] += 1
    return sec


def resumen_cursos(datos: dict) -> list[dict]:
    out = []
    for cid, c in datos.get("cursos", {}).items():
        if not c.get("nombre"):
            continue
        out.append({
            "id": cid,
            "nombre": c.get("nombre_corto") or c["nombre"],
            "completo": c["nombre"],
            "categoria": c.get("categoria", ""),
            "estado": c.get("estado", "sin_clasificar"),
            "inicio": c.get("inicio"),
            "fin": c.get("fin"),
            "revisado": c.get("revisado"),
            "secciones": _cuentas(c.get("items", {})),
        })
    out.sort(key=lambda x: (x["categoria"], x["nombre"]))
    return out


def detalle_curso(datos: dict, cid: str) -> dict | None:
    c = datos.get("cursos", {}).get(str(cid))
    if not c:
        return None
    secciones = []
    for k, etq, carpeta, lado in SECCIONES:
        propias = [dict(it, key=key) for key, it in c.get("items", {}).items() if it.get("seccion") == k]
        items = [{x: it.get(x) for x in ("key", "titulo", "estado", "primera", "descargado", "orden", "reproducido", "fallos")}
                 for it in orden_para_ver(k, propias)]
        secciones.append({"clave": k, "nombre": etq, "lado": lado, "items": items})
    return {"id": str(cid), "nombre": c.get("nombre_corto") or c.get("nombre"),
            "categoria": c.get("categoria", ""), "estado": c.get("estado"),
            "revisado": c.get("revisado"), "secciones": secciones,
            "cuentas": _cuentas(c.get("items", {}))}


def orden_para_ver(seccion: str, items: list[dict]) -> list[dict]:
    """Orden para estudiar: las clases por fecha y hora de la sesión (el nombre empieza por
    AAAA-MM-DD HHMM); lo demás en el orden en que UNIR lo presenta en la materia."""
    if seccion == "clases":
        return sorted(items, key=lambda it: ((it.get("base") or "").startswith("sin-fecha"),
                                             it.get("base") or "", it.get("orden") or 0))
    return sorted(items, key=lambda it: (it.get("orden") is None, it.get("orden") or 0, it.get("titulo") or ""))


def para_reintentar(datos: dict, ids: list[str]) -> list[dict]:
    """Piezas cuya descarga falló y que la revisión automática vuelve a intentar sola."""
    return [{"cid": str(cid), "key": key}
            for cid in ids
            for key, it in datos.get("cursos", {}).get(str(cid), {}).get("items", {}).items()
            if it.get("estado") in ("pendiente", "actualizado") and 0 < (it.get("fallos") or 0) < REINTENTOS_MAX]


def pendientes(datos: dict, ids: list[str], desde: str | None = None) -> list[dict]:
    out = []
    orden = {k: n for n, (k, *_) in enumerate(SECCIONES)}
    for cid in ids:
        c = datos.get("cursos", {}).get(str(cid), {})
        for key, it in c.get("items", {}).items():
            if it.get("estado") in ("pendiente", "actualizado"):
                out.append({"cid": str(cid), "curso": c.get("carpeta") or c.get("nombre_corto") or c.get("nombre", ""),
                            "key": key, "seccion": it.get("seccion"), "titulo": it.get("titulo"),
                            "estado": it.get("estado"), "orden": it.get("orden") or 0,
                            "nuevo": bool(desde and (it.get("primera") or "") >= desde)})
    out.sort(key=lambda x: (x["curso"], x["cid"], orden.get(x["seccion"], 9), x["orden"]))
    return out


# ---------------- vigía del tamaño de la descarga ----------------

class Vigia:
    def __init__(self, carpeta: Path, cb):
        self._carpeta, self._cb = carpeta, cb
        self._alto = threading.Event()
        threading.Thread(target=self._correr, daemon=True).start()

    def _correr(self):
        previo, t = 0, time.time()
        while not self._alto.wait(0.8):
            total = 0
            try:
                for f in self._carpeta.iterdir():
                    if f.is_file() and not f.name.startswith(("dl_", "prog_")):
                        total += f.stat().st_size
            except OSError:
                continue
            dt = max(time.time() - t, 0.1)
            self._cb(total, max(total - previo, 0) / dt)
            previo, t = total, time.time()

    def parar(self):
        self._alto.set()


# ---------------- motor ----------------

class Motor:
    def __init__(self, perfil: dict, estado, emitir):
        self.perfil = perfil
        self.estado = estado
        self.emitir = emitir
        self._renovar_fallos()
        self.dir_nav = estado.dir / "navegador"
        self.dir_tmp = estado.dir / "temporal"
        self._q: queue.Queue = queue.Queue()
        self._cancel = threading.Event()
        self._pw = self._ctx = self.page = None
        self._visible = False
        self._ua = ""  # agente de usuario sin la marca "Headless"
        self._prog_cache: dict[int, Path] = {}
        self._cont = {}
        self.ocupado = False
        self.archivo_sesion = estado.dir / "sesion.bin"
        self._paso, self._t_paso, self._t_cancel = "inicio", time.time(), 0.0
        self._hilo = threading.Thread(target=self._bucle, name="motor", daemon=True)
        self._hilo.start()
        threading.Thread(target=self._vigilante, name="vigilante", daemon=True).start()

    def _vigilante(self):
        """Si se pulsa Detener y el motor no responde en 20 s, cierra Edge a la fuerza: así toda
        espera del navegador termina con error y el motor queda libre. También deja constancia
        en el registro cuando un paso lleva más de dos minutos."""
        avisado = ""
        while self._hilo.is_alive():
            time.sleep(1)
            if not self.ocupado:
                self._t_cancel = 0.0
                continue
            if self._cancel.is_set():
                if not self._t_cancel:
                    self._t_cancel = time.time()
                elif time.time() - self._t_cancel > VIGILANTE_DETENER:
                    self._log(f"Detener sin respuesta en «{self._paso}»: se cierra Edge a la fuerza")
                    matar_navegador(self.perfil.get("id", ""))
                    self._t_cancel = time.time() + 40  # no repetir enseguida
            if time.time() - self._t_paso > 120 and avisado != self._paso:
                avisado = self._paso
                self._log(f"sigue esperando en «{self._paso}» desde hace {time.time() - self._t_paso:.0f} s")

    # ---- control desde la interfaz
    def tarea(self, nombre: str, *args):
        self._q.put((nombre, args))

    def cancelar(self):
        """Detiene lo que está en curso y descarta lo que esperaba en la cola."""
        self._cancel.set()
        cerrar = False
        while True:
            try:
                job = self._q.get_nowait()
            except queue.Empty:
                break
            cerrar = cerrar or job is None
        if cerrar:
            self._q.put(None)

    def cerrar(self, espera: float = 8) -> bool:
        self.cancelar()  # también vacía la cola: si no, la tarea siguiente arrancaría y retrasaría el cierre
        self._q.put(None)
        self._hilo.join(espera)
        if self._hilo.is_alive():  # Edge no respondió: se cierra a la fuerza
            matar_navegador(self.perfil.get("id", ""))
            self._hilo.join(5)
        return not self._hilo.is_alive()

    # ---- bucle
    def _bucle(self):
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                self._pw = pw
                while True:
                    job = self._q.get()
                    if job is None:
                        break
                    nombre, args = job
                    self._cancel.clear()
                    self.ocupado = True
                    self.emitir("ocupado", valor=True, tarea=nombre)
                    try:
                        getattr(self, "_t_" + nombre)(*args)
                    except SesionVencida:
                        self._log("la sesión del campus venció")
                        self.emitir("sesion", estado="requerida",
                                    mensaje="La sesión del campus venció. Conecta tu cuenta de nuevo.")
                    except Cancelado:
                        self.emitir("aviso", mensaje="Detenido.")
                    except Exception as e:
                        if self._cancel.is_set():
                            self.emitir("aviso", mensaje="Detenido.")
                        else:
                            self._log(f"error en {nombre}: {type(e).__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}")
                            self.emitir("error", mensaje=self._texto_error(e))
                    finally:
                        self.ocupado = False
                        self.emitir("ocupado", valor=False)
                self._cerrar_ctx()
        except Exception as e:
            self.emitir("error", mensaje=self._texto_error(e))

    @staticmethod
    def _texto_error(e: Exception) -> str:
        t = str(e)
        if "msedge" in t or "Executable doesn't exist" in t or "distribution" in t:
            return "ATLAS·MÁSTER necesita Microsoft Edge instalado en este PC."
        if "Target" in t and "closed" in t:
            return "Se cerró la ventana del navegador."
        if isinstance(e, PWTimeout):
            return "la página de UNIR no cargó a tiempo."
        if t.strip().endswith("canceled"):
            return "la descarga se cortó antes de terminar."
        return (type(e).__name__ + ": " + t)[:300]

    def _chk(self):
        if self._cancel.is_set():
            raise Cancelado()

    # ---- navegador
    def _acotar(self, coro, segundos: float):
        """Ejecuta una operación de Playwright con límite de tiempo. Varias (cerrar una pestaña,
        evaluar JavaScript, leer cookies) no tienen límite propio y pueden quedarse esperando."""
        anfitrion = self._ctx if self._ctx is not None else self.page
        try:
            return anfitrion._sync(asyncio.wait_for(coro, segundos))
        except asyncio.TimeoutError:
            raise RuntimeError("el navegador no respondió a tiempo") from None

    def _eval(self, js: str, arg=None, segundos: float = 45):
        return self._acotar(self.page._impl_obj.evaluate(js, arg), segundos)

    def _cerrar_pagina(self, p):
        try:
            if p is not self.page and not p.is_closed():
                self._acotar(p._impl_obj.close(None, None), 8)
        except Exception:
            pass

    def _guardar_sesion(self):
        """Edge no conserva las cookies de sesión al cerrarse; se guardan cifradas para la próxima vez."""
        if self._ctx is None:
            return
        try:
            cookies = [c for c in self._acotar(self._ctx._impl_obj.cookies(None), 15)
                       if any(d in c.get("domain", "") for d in ("unir.net", "microsoftonline.com", "live.com"))]
            if cookies:
                guardar_secreto(self.archivo_sesion, cookies)
        except Exception:
            pass

    def _restaurar_sesion(self):
        cookies = leer_secreto(self.archivo_sesion)
        if not isinstance(cookies, list):
            return
        ahora_s = time.time()
        campos = ("name", "value", "domain", "path", "expires", "httpOnly", "secure", "sameSite")
        vigentes = [{k: c[k] for k in campos if k in c} for c in cookies
                    if isinstance(c, dict) and c.get("name") and c.get("domain")
                    and (c.get("expires", -1) in (-1, None) or c.get("expires", 0) > ahora_s)]
        try:
            if vigentes:
                self._acotar(self._ctx._impl_obj.add_cookies(vigentes), 15)
        except Exception:
            pass

    def _cerrar_ctx(self, guardar: bool = True):
        if self._ctx is not None:
            if guardar:
                self._guardar_sesion()
            try:
                self._acotar(self._ctx._impl_obj.close(None), 20)
            except Exception:
                matar_navegador(self.perfil.get("id", ""))
        self._ctx = self.page = None

    def _olvidar_sesion(self):
        """Cierra Edge y borra de este PC la sesión guardada y el perfil del navegador."""
        self._cerrar_ctx(guardar=False)
        self.archivo_sesion.unlink(missing_ok=True)
        for _ in range(10):  # Edge tarda un momento en soltar sus archivos
            shutil.rmtree(self.dir_nav, ignore_errors=True)
            if not self.dir_nav.exists():
                return
            time.sleep(0.5)
        self._log("no se pudo borrar por completo el perfil del navegador")

    def _anotar_recorrido(self, resp):
        """Deja en el registro por dónde pasa el inicio de sesión, para poder diagnosticarlo."""
        try:
            if resp.request.is_navigation_request() and resp.frame.parent_frame is None:
                self._log(f"inicio de sesión: {resp.status} {ruta_segura(resp.url)}")
        except Exception:
            pass

    def _cuenta_rechazada(self, pagina) -> bool:
        try:
            return bool(self._acotar(pagina._impl_obj.evaluate(JS_CUENTA_RECHAZADA, None), 5))
        except Exception:
            return False  # la página está navegando o se cerró

    def _modo_oculto(self) -> bool:
        return self.estado.datos.get("modo_nav") == "oculto"

    def _abrir(self, visible: bool):
        self._cerrar_ctx()
        self.dir_tmp.mkdir(parents=True, exist_ok=True)
        for f in self.dir_tmp.iterdir():
            if f.is_file() and not f.name.startswith("prog_"):
                f.unlink(missing_ok=True)
        # Sin ventana se usa el modo headless de Edge. Si el campus lo rechaza, se pasa al
        # modo "oculto": Edge normal con la ventana fuera de la pantalla.
        oculto = not visible and self._modo_oculto()
        sin_ventana = not visible and not oculto
        opciones = dict(channel="msedge", headless=sin_ventana, accept_downloads=True,
                        downloads_path=str(self.dir_tmp), locale="es-ES",
                        args=["--disable-blink-features=AutomationControlled"])
        if visible:
            opciones["no_viewport"] = True
        else:
            opciones["viewport"] = {"width": 1366, "height": 900}
        if oculto:
            opciones["args"] += ["--window-position=-32000,-32000", "--window-size=1366,900"]
        if sin_ventana and self._ua:
            opciones["user_agent"] = self._ua
        def lanzar(ruta, **op):
            try:
                return self._pw.chromium.launch_persistent_context(ruta, **op)
            except Exception as e:
                if "msedge" in str(e) and "distribution" in str(e):
                    raise
                self._log(f"Edge no abrió ({str(e).splitlines()[0][:160]}); se cierra el anterior y se reintenta")
                matar_navegador(self.perfil.get("id", ""))
                time.sleep(2)
                return self._pw.chromium.launch_persistent_context(ruta, **op)
        self._ctx = lanzar(str(self.dir_nav), **opciones)
        if sin_ventana and not self._ua:
            pagina = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
            self.page = pagina
            ua = self._eval("navigator.userAgent", segundos=20) or ""
            self._ua = ua.replace("HeadlessChrome", "Chrome").replace("HeadlessEdg", "Edg")
            if self._ua != ua:
                self._acotar(self._ctx._impl_obj.close(None), 20)
                opciones["user_agent"] = self._ua
                self._ctx = lanzar(str(self.dir_nav), **opciones)
        self._restaurar_sesion()
        self.page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self.page.set_default_timeout(60_000)
        self._visible = visible

    def _listo(self):
        deseado = bool(self.perfil.get("ver_navegador"))
        if self._ctx is None or self._visible != deseado:
            self._abrir(deseado)
        try:
            if self.page.is_closed():
                self.page = self._ctx.new_page()
        except Exception:
            self._abrir(deseado)

    @property
    def campus(self) -> str:
        """El campus de esta cinta: se averigua al conectar y se recuerda."""
        guardado = self.estado.datos.get("campus") or ""
        return guardado if RE_MY.match(f"{guardado}/my/") else CAMPUS

    def _en_mi_campus(self, url: str) -> bool:
        return (url or "").startswith(self.campus + "/my/")

    def _en_login(self) -> bool:
        u = self.page.url
        return (urlsplit(u).hostname in ("login.microsoftonline.com", "crosscutting.unir.net")
                or u.startswith(self.campus + "/login"))

    def _ir(self, url: str):
        self._chk()
        self._log("abriendo " + re.sub(r"[?#].*", "", url))
        self.page.goto(url, wait_until="domcontentloaded")
        if self._en_login():
            fin = time.time() + 15
            while self._en_login() and time.time() < fin:
                self.page.wait_for_timeout(500)
            if self._en_login():
                raise SesionVencida()

    def _log(self, texto: str):
        """Registro local para diagnóstico. Sin cookies, contraseñas ni direcciones con parámetros."""
        self._paso, self._t_paso = texto[:120], time.time()
        try:
            ruta = self.estado.dir / "registro.log"
            if ruta.exists() and ruta.stat().st_size > 200_000:
                ruta.replace(ruta.with_suffix(".log.1"))
            with open(ruta, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + texto.replace("\n", " ")[:500] + "\n")
        except OSError:
            pass

    def _campus_listo(self, espera: int = 15_000) -> dict:
        """Espera a que Moodle cargue de verdad: la dirección /my/ no basta, porque un
        bloqueo del cortafuegos del campus se sirve en la misma dirección."""
        try:
            self.page.wait_for_load_state("load", timeout=espera)
        except Exception:
            pass
        try:
            self.page.wait_for_function(JS_MOODLE_O_ANONIMO, timeout=espera)
        except Exception:
            pass
        try:
            return self._eval(r"""() => ({
                moodle: typeof M !== 'undefined' && !!(M.cfg && M.cfg.sesskey),
                anonimo: !!document.body && document.body.classList.contains('notloggedin'),
                titulo: (document.title || '').trim().slice(0, 80)})""")
        except Exception as e:
            return {"moodle": False, "anonimo": False, "titulo": str(e).splitlines()[0][:80]}

    # ---- sesión
    def _verificar(self) -> bool:
        self._listo()
        self.emitir("estado", texto="CONECTANDO")
        for intento in (1, 2):
            self.page.goto(self.campus + "/my/", wait_until="domcontentloaded")
            try:
                self.page.wait_for_url(self._en_mi_campus, timeout=25_000)
            except PWTimeout:
                self.emitir("sesion", estado="requerida", mensaje="Conecta tu cuenta de UNIR para empezar.")
                return False
            info = self._campus_listo()
            if self._cuenta_rechazada(self.page):
                self.emitir("sesion", estado="requerida", mensaje=self.MSJ_RECHAZADA)
                return False
            if info["anonimo"]:
                self.emitir("sesion", estado="requerida", mensaje="Conecta tu cuenta de UNIR para empezar.")
                return False
            if info["moodle"]:
                break
            modo = "visible" if self._visible else ("oculto" if self._modo_oculto() else "headless")
            self._log(f"el campus no cargó (modo {modo}, título «{info['titulo']}»)")
            if intento == 1 and not self._visible and not self._modo_oculto():
                self.estado.fijar("modo_nav", "oculto")
                self._abrir(False)
                continue
            self.emitir("sesion", estado="requerida",
                        mensaje="El campus de UNIR no cargó con normalidad. Prueba de nuevo en unos minutos "
                                "o activa «Mostrar Edge mientras trabaja» en Ajustes.")
            return False
        usuario = ""
        try:
            usuario = self._eval(JS_USUARIO, segundos=20) or ""
        except Exception:
            pass
        self.estado.fijar("usuario", usuario)
        self._guardar_sesion()
        self.emitir("sesion", estado="ok", usuario=usuario)
        return True

    def _t_arranque(self):
        if self._verificar():
            self._t_cursos()
            self._t_revisar_en_curso()

    MSJ_RECHAZADA = ("UNIR respondió que no hay ninguna cuenta del campus asociada al usuario que inició sesión. "
                     "Haz clic en Conectar para empezar de cero y entra con el usuario que UNIR te asignó.")

    def _campus_abierto(self, paginas) -> str:
        """El campus en el que ya se entró en alguna pestaña, o vacío."""
        for p in paginas:
            m = RE_MY.match(p.url or "")
            if not m or self._cuenta_rechazada(p):
                continue
            if m[1] == CAMPUS:
                return CAMPUS
            try:  # en otro sitio de unir.net se confirma que es un aula y que la sesión está iniciada
                if self._acotar(p._impl_obj.evaluate(JS_DENTRO_DE_MOODLE, None), 5):
                    return m[1]
            except Exception:
                pass
        return ""

    def _t_iniciar_sesion(self):
        self._abrir(True)
        self._ctx.on("response", self._anotar_recorrido)
        self.emitir("sesion", estado="esperando",
                    mensaje="Se abrió una ventana de Microsoft Edge. Inicia sesión allí con tu cuenta de UNIR.")
        self.page.goto(self.campus + "/my/", wait_until="domcontentloaded")
        # Si la cuenta no existe en un campus se prueba el siguiente, en la misma ventana.
        siguientes = [c + "/my/" for c in (CAMPUS, *OTROS_CAMPUS) if c != self.campus] + [PORTAL]
        fin = time.time() + 600
        listo = rechazada = False
        while time.time() < fin and not listo:
            self._chk()
            paginas = self._ctx.pages if self._ctx else []
            if not paginas:
                break
            con_error = [p for p in paginas if self._cuenta_rechazada(p)]
            if con_error and siguientes:
                destino = siguientes.pop(0)
                self._log(f"la cuenta no existe en {urlsplit(con_error[0].url).hostname}; "
                          f"se prueba {urlsplit(destino).hostname}")
                self.emitir("sesion", estado="esperando", mensaje=(
                    "Tu cuenta no está en los campus que conoce la app. En la ventana de Edge entra al portal de "
                    "UNIR y haz clic en «Acceder a mis aulas»." if destino == PORTAL else
                    "Tu cuenta no está en ese campus de UNIR; se prueba otro. Si Edge vuelve a pedir "
                    "tus datos, escríbelos otra vez."))
                rechazada = False
                try:
                    con_error[0].goto(destino, wait_until="domcontentloaded")
                except Exception as e:
                    self._log(f"no abrió {urlsplit(destino).hostname}: {type(e).__name__}")
                continue
            if con_error and not rechazada:
                # La ventana se deja abierta para que la persona lea el error y pueda corregirlo allí.
                self._log("UNIR no tiene una cuenta asociada al usuario que inició sesión")
                self.emitir("sesion", estado="esperando",
                            mensaje="UNIR respondió que no hay ninguna cuenta del campus asociada a ese usuario. "
                                    "Cierra la ventana de Edge y haz clic en Conectar para probar con otro usuario.")
            rechazada = bool(con_error)
            try:
                paginas[-1].wait_for_timeout(1000)  # deja que Playwright procese los eventos
            except Exception:
                time.sleep(0.3)
            # El error puede servirse en la propia dirección /my/: se mira después de dejarla cargar.
            abierto = self._campus_abierto(paginas)
            if abierto:
                listo = True
                if abierto != self.campus:
                    self._log(f"campus de esta cinta: {urlsplit(abierto).hostname}")
                    self.estado.fijar("campus", abierto)
        if not listo:
            if rechazada:  # guardar esta sesión repetiría el rechazo en el siguiente intento
                self._olvidar_sesion()
                self.emitir("sesion", estado="requerida", mensaje=self.MSJ_RECHAZADA)
                return
            abierta = bool(self._ctx and self._ctx.pages)
            self._cerrar_ctx()
            self.emitir("sesion", estado="requerida", mensaje="Pasaron 10 minutos sin iniciar sesión." if abierta
                        else "Se cerró la ventana antes de iniciar sesión.")
            return
        time.sleep(2)
        self._cerrar_ctx()
        if self._verificar():
            self._t_cursos()
            self._t_revisar_en_curso()

    def _t_cerrar_sesion(self):
        self._olvidar_sesion()
        self.estado.fijar("usuario", "")
        self.emitir("sesion", estado="requerida", mensaje="Sesión cerrada en este PC.")

    # ---- materias
    def _leer_clasificacion(self) -> tuple[dict | None, str]:
        fallo = ""
        for intento in (1, 2):
            try:
                r = self._eval(JS_CLASIFICACION)
            except Exception as e:
                r = {"error": str(e).splitlines()[0][:200]}
            if r and "error" not in r:
                if "todas" in r:
                    r = clasificar_por_fechas(r["todas"], time.time())
                return r, ""
            fallo = (r or {}).get("error", "sin respuesta")
            self._log(f"clasificación, intento {intento}: {fallo}")
            if intento == 1:
                self._ir(self.campus + "/my/")
                self._campus_listo()
        return None, fallo

    def _enlaces_cursos(self) -> list[dict]:
        """Plan B: los cursos enlazados en «Mis cursos» o, si no, en la página de inicio."""
        for ruta in ("/my/courses.php", "/my/"):
            try:
                self._ir(self.campus + ruta)
                self._campus_listo()
                self.page.wait_for_selector('a[href*="/course/view.php"]', timeout=20_000)
            except (SesionVencida, Cancelado):
                raise
            except Exception:
                continue
            lista = self._eval(r"""() => { const r = {};
                document.querySelectorAll('a[href*="/course/view.php"]').forEach(a => {
                    const m = a.href.match(/[?&]id=(\d+)/); if (!m || m[1] === '1') return;
                    const t = (a.innerText || a.title || '').trim().replace(/\s+/g, ' ');
                    if (!r[m[1]] || t.length > r[m[1]].length) r[m[1]] = t; });
                return Object.entries(r).map(([id, nombre]) => ({id: +id, nombre, categoria: ''})); }""")
            if lista:
                return lista
        return []

    def _t_cursos(self):
        self._listo()
        self.emitir("estado", texto="LEYENDO MATERIAS")
        if not self._en_mi_campus(self.page.url):
            self._ir(self.campus + "/my/")
        self._campus_listo()
        datos, fallo = self._leer_clasificacion()
        if not datos:
            lista = self._enlaces_cursos()
            self._log(f"plan B: {len(lista)} materias por enlaces")
            datos = {"sin_clasificar": lista} if lista else None
        if not datos:
            self.emitir("aviso", mensaje="No se pudieron leer tus materias en UNIR. Pulsa «Revisar en curso» "
                                         "para intentarlo de nuevo. Detalle: " + (fallo or "sin respuesta")[:120])
            self.emitir("cursos", cursos=resumen_cursos(self.estado.copia()))
            return
        with self.estado.lock:
            if "sin_clasificar" in datos:
                for cur in self.estado.datos["cursos"].values():
                    cur.pop("visto_en_inicio", None)
            for clasif, lista in datos.items():
                for c in lista:
                    cur = self.estado.curso(c["id"])
                    if clasif in CLASIF or not cur.get("nombre"):
                        if c.get("nombre"):
                            cur.update(nombre=c["nombre"], nombre_corto=nombre_curso(c["nombre"]))
                    if clasif in CLASIF:
                        cur.update(categoria=c.get("categoria", ""), estado=CLASIF[clasif],
                                   inicio=c.get("inicio"), fin=c.get("fin"))
                        cur.pop("visto_en_inicio", None)
                    else:  # plan B: conserva lo que se sabía de antes
                        cur.setdefault("estado", "sin_clasificar")
                        cur["visto_en_inicio"] = True
            asignar_carpetas(self.estado.datos["cursos"])
            self.estado.guardar()
        if "sin_clasificar" in datos:
            self.emitir("aviso", mensaje="No se pudo leer la clasificación de UNIR. Se muestran las materias "
                                         "enlazadas en tu campus, sin separar por estado.")
        self.emitir("cursos", cursos=resumen_cursos(self.estado.copia()))

    def _secciones(self, cid: int) -> dict[str, str]:
        self._ir(f"{self.campus}/course/view.php?id={int(cid)}")
        self.page.wait_for_timeout(1200)
        mapa = self._eval(r"""() => { const r = {};
            document.querySelectorAll('a[href*="/mod/lti/view.php"]').forEach(a => {
                const t = a.textContent.trim().replace(/\s+/g, ' ');
                const m = a.href.match(/[?&]id=(\d+)/);
                if (t && m && !(t in r)) r[t] = m[1]; });
            return r; }""")
        for otro, etq in OTROS_NOMBRES.items():
            if otro in mapa:
                mapa.setdefault(etq, mapa[otro])
        faltan = [etq for _, etq, *_ in SECCIONES if etq not in mapa]
        if faltan:  # para saber cómo llama este campus a las secciones que la app no encontró
            otras = self._eval(r"""() => [...new Set([...document.querySelectorAll('a[href*="/mod/"]')].map(a => {
                const t = a.textContent.trim().replace(/\s+/g, ' ').slice(0, 40), m = a.href.match(/\/mod\/(\w+)\//);
                return t && m ? m[1] + ':' + t : ''; }).filter(Boolean))].slice(0, 25)""") or []
            self._log(f"curso {cid}, sin {', '.join(faltan)}. En el menú: {' | '.join(otras)}")
        self._carpetas_moodle = {(int(cid), int(k)): v for k, v in self._enlaces_carpetas().items()}
        # Enlace «Documentación» de la barra superior; si no está, el índice de carpetas de Moodle.
        docs = self._eval(r"""() => { const a = document.querySelector('a[href*="/folders.php"]'); return a ? a.href : ''; }""")
        if not (docs or "").startswith(self.campus + "/"):
            docs = f"{self.campus}/mod/folder/index.php?id={int(cid)}"
        return {"Documentación": docs} | \
            {t: f"{self.campus}/mod/lti/launch.php?id={int(mid)}" for t, mid in mapa.items()}

    # ---- diagnóstico
    def _anotar_estructura(self, titulo: str, page=None):
        """Guarda en diagnostico.txt, en este PC, los botones y enlaces de la página y sus marcos."""
        page = page or self.page
        lineas = [f"== {time.strftime('%Y-%m-%d %H:%M:%S')} {titulo} · {ruta_segura(page.url)}"]
        for m in page.frames[:8]:
            lineas.append(f"-- marco {ruta_segura(m.url)}")
            try:
                estructura = self._acotar(m._impl_obj.evaluate(JS_ESTRUCTURA, None), 15)
                if len(estructura) < 8:  # página casi vacía: puede ser un error o un «cargando»
                    texto = self._acotar(m._impl_obj.evaluate(
                        "() => document.body && !document.querySelector('.usermenu, #usernavigation') ? document.body.innerText.trim().replace(/\\s+/g, ' ').slice(0, 200) : ''", None), 10)
                    lineas.append("texto: " + re.sub(r"\S+@\S+", "…", texto))
                lineas += estructura
            except Exception as e:
                lineas.append(f"(no se pudo leer: {type(e).__name__})")
        try:
            with open(self.estado.dir / "diagnostico.txt", "a", encoding="utf-8") as f:
                f.write("\n".join(lineas) + "\n")
        except OSError:
            pass

    def _diagnosticar_documentos(self, cid: int):
        """Una vez por materia: mira cómo son «Documentación» y «Temas», que la app aún no sabe leer."""
        cur = self.estado.curso(cid)
        if cur.get("diagnostico") == 2:
            return
        enlaces = self._eval(r"""() => { const r = {};
            document.querySelectorAll('a[href*="/mod/"]').forEach(a => {
                const t = a.textContent.trim().replace(/\s+/g, ' ');
                if (/documentaci|^temas$|^temario$|^clases$|^recursos audiovisuales$|^programación semanal$/i.test(t)) r[a.href] = t.slice(0, 60); });
            return Object.entries(r).slice(0, 8); }""") or []
        self._anotar_estructura(f"curso {cid}, página de la materia")
        for href, texto in enlaces:
            self._chk()
            m = re.search(r"/mod/lti/view\.php\?.*?\bid=(\d+)", href)
            try:
                self._ir(f"{self.campus}/mod/lti/launch.php?id={m[1]}" if m else href)
                self.page.wait_for_timeout(6000)
                self._anotar_estructura(f"curso {cid}, «{texto}»")
            except (SesionVencida, Cancelado):
                raise
            except Exception as e:
                self._log(f"diagnóstico, curso {cid}, «{texto}»: {str(e).splitlines()[0][:160] if str(e) else type(e).__name__}")
        cur["diagnostico"] = 2
        self.estado.guardar()

    def _carpeta_curso(self, cur: dict) -> Path:
        return carpeta_de(self.perfil["carpeta"], cur)

    # ---- revisión
    def _t_revisar_en_curso(self):
        datos = self.estado.copia()
        ids = [cid for cid, c in datos["cursos"].items() if c.get("estado") == "en_curso"]
        if not ids:  # sin clasificación: las materias que muestra la página de inicio
            ids = [cid for cid, c in datos["cursos"].items()
                   if c.get("estado") == "sin_clasificar" and c.get("visto_en_inicio")]
        self._t_escanear(ids, True)

    def _t_escanear(self, ids: list[str], automatico: bool = False):
        self._log(f"revisión de {len(ids)} materias ({'automática' if automatico else 'a mano'})")
        self._listo()
        desde = ahora()
        for n, cid in enumerate(ids, 1):
            self._chk()
            cur = self.estado.curso(cid)
            nombre = cur.get("nombre_corto") or f"Curso {cid}"
            self.emitir("revision", cid=str(cid), nombre=nombre, paso=n, total=len(ids))
            try:
                self._escanear_curso(int(cid), desde, automatico)
            except (SesionVencida, Cancelado):
                raise
            except Exception as e:
                if self._cancel.is_set():  # Edge se cerró por Detener
                    raise Cancelado()
                self.emitir("aviso", mensaje=f"{nombre}: no se pudo revisar ({self._texto_error(e)})")
        datos = self.estado.copia()
        reintentar = para_reintentar(datos, [str(i) for i in ids]) if automatico else []
        if reintentar:
            n = len(reintentar)
            self._log(f"reintento automático de {n} descargas fallidas")
            self.emitir("aviso", mensaje=f"Reintentando {n} {'descarga que falló' if n == 1 else 'descargas que fallaron'} antes.")
            self._t_descargar(reintentar)
            datos = self.estado.copia()
        self.emitir("cursos", cursos=resumen_cursos(datos))
        self.emitir("novedades", items=pendientes(datos, [str(i) for i in ids], desde),
                    automatico=automatico, revisados=len(ids))

    def _prog_reciente(self, cur: dict) -> bool:
        """La programación ya está en archivo y se revisó hace menos de PROG_CADA_HORAS."""
        it = cur.get("items", {}).get("prog")
        if not it or it.get("estado") != "descargado" or not cur.get("prog_revisada"):
            return False
        try:
            from datetime import datetime
            horas = (datetime.now() - datetime.fromisoformat(cur["prog_revisada"])).total_seconds() / 3600
        except ValueError:
            return False
        return 0 <= horas < PROG_CADA_HORAS

    def _escanear_curso(self, cid: int, desde: str, automatico: bool = False):
        mapa = self._secciones(cid)
        cur = self.estado.curso(cid)
        try:
            self._diagnosticar_documentos(cid)
        except (SesionVencida, Cancelado):
            raise
        except Exception as e:
            if self._cancel.is_set():
                raise Cancelado()
            self._log(f"diagnóstico, curso {cid}: {type(e).__name__}")
        raiz = self._carpeta_curso(cur)
        for k, etq, carp, _lado in SECCIONES:
            self._chk()
            url = mapa.get(etq)
            if not url:
                continue
            if k == "programacion" and automatico and self._prog_reciente(cur):
                continue
            self.emitir("estado", texto=f"REVISANDO {etq.upper()}")
            t0 = time.time()
            try:
                encontrados = getattr(self, "_listar_" + k)(cid, url)
            except (SesionVencida, Cancelado):
                raise
            except Exception as e:  # una sección trabada no impide revisar las demás
                if self._cancel.is_set():  # Edge se cerró por Detener
                    raise Cancelado()
                self._log(f"curso {cid}, {etq}: {type(e).__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}")
                self.emitir("aviso", mensaje=f"{cur.get('nombre_corto') or cid}: {etq} no respondió "
                                             f"({self._texto_error(e)}). Se revisó lo demás.")
                continue
            self._log(f"curso {cid}, {etq}: {len(encontrados)} elementos en {time.time() - t0:.0f} s")
            carpeta = raiz / carp
            with self.estado.lock:
                items = cur.setdefault("items", {})
                if k == "clases":
                    encontrados = unificar_clases(items, encontrados)
                if k == "programacion" and encontrados and encontrados[0].get("firma"):
                    cur["prog_revisada"] = desde
                vistos = {it["key"] for it in encontrados}
                if encontrados:
                    # Lo que falta en el campus y no se había descargado deja de ofrecerse, pero solo tras varias
                    # revisiones seguidas: a veces el campus muestra una lista incompleta.
                    for key in [key for key, it in items.items()
                                if it.get("seccion") == k and key not in vistos
                                and it.get("estado") in ("pendiente", "sin_grabacion", "actualizado")
                                and not buscar_existente(carpeta / (it.get("sub") or ""), it.get("base") or "")]:
                        items[key]["ausencias"] = (items[key].get("ausencias") or 0) + 1
                        if items[key]["ausencias"] >= AUSENCIAS_MAX:
                            self._log(f"curso {cid}, {etq}: se quita «{items[key].get('titulo')}», ya no está en el campus")
                            del items[key]
                for orden, it in enumerate(encontrados):
                    prev = items.get(it["key"])
                    if prev is None:
                        prev = items[it["key"]] = {"seccion": k, "primera": desde,
                                                   "estado": "pendiente", "archivo": None, "firma": None}
                    prev.update(titulo=it["titulo"], base=it["base"], orden=orden, visto=desde,
                                url=it.get("url"), firma_remota=it.get("firma"),
                                original=it.get("original"), ocurrencia=it.get("ocurrencia", 0))
                    prev.pop("ausencias", None)
                    if it.get("sub"):
                        prev["sub"] = it["sub"]
                    if not it.get("disponible", True):
                        if prev["estado"] != "descargado":
                            prev["estado"] = "sin_grabacion"
                        continue
                    if prev["estado"] == "sin_grabacion":
                        prev["estado"] = "pendiente"
                    existente = buscar_existente(carpeta / (it.get("sub") or ""), it["base"])
                    if prev["estado"] in ("descargado", "actualizado") and not existente:
                        prev.update(estado="pendiente", archivo=None)
                    elif prev["estado"] == "pendiente" and existente:
                        prev.update(estado="descargado", archivo=self._rel(existente), firma=it.get("firma"))
                    elif prev["estado"] == "descargado" and it.get("firma"):
                        if cambio_real(prev.get("firma"), it["firma"]):
                            prev["estado"] = "actualizado"
                        elif not misma_clase(prev.get("firma"), it["firma"]) or prev["firma"][:2] in ("b:", "u:"):
                            prev["firma"] = it["firma"]
                cur["revisado"] = desde
                self.estado.guardar()

    def _rel(self, ruta: Path) -> str:
        try:
            return str(ruta.relative_to(Path(self.perfil["carpeta"])))
        except ValueError:
            return str(ruta)

    def _listar_programacion(self, cid: int, url: str) -> list[dict]:
        self._ir(url)
        try:
            self.page.wait_for_selector("#btnGeneraPdf", timeout=45_000)
        except PWTimeout:
            return []
        tmp = self._clic_descarga(lambda: self.page.click("#btnGeneraPdf"), 90, ".pdf")
        if not tmp:
            return [{"key": "prog", "titulo": "Programación semanal", "base": "Programación semanal"}]
        fijo = self.dir_tmp / f"prog_{cid}{tmp.suffix}"
        os.replace(tmp, fijo)
        self._prog_cache[cid] = fijo
        return [{"key": "prog", "titulo": "Programación semanal", "base": "Programación semanal",
                 "firma": firma_pdf(fijo)}]

    def _firma_remota(self, url: str) -> str:
        try:
            r = self._ctx.request.fetch(url, method="HEAD", timeout=20_000)
            if r.ok:
                h = r.headers
                v = h.get("etag") or h.get("last-modified") or h.get("content-length")
                if v:
                    return "h:" + v
        except Exception:
            pass
        return "u:" + hashlib.sha1(url.encode()).hexdigest()[:16]

    def _enlaces_carpetas(self) -> dict[str, str]:
        """Carpetas de archivos de Moodle enlazadas en la página: {id: nombre}."""
        return self._eval(r"""() => { const r = {};
            document.querySelectorAll('a[href*="/mod/folder/view.php"], a[href*="/mod/folder/download_folder.php"]').forEach(a => {
                const m = a.href.match(/[?&]id=(\d+)/); if (!m) return;
                const c = a.cloneNode(true); c.querySelectorAll('.accesshide, .sr-only, .visually-hidden').forEach(x => x.remove());
                const t = c.textContent.trim().replace(/\s+/g, ' ');
                if (!r[m[1]] || t.length > r[m[1]].length) r[m[1]] = t; });
            document.querySelectorAll('form[action*="/mod/folder/download_folder.php"]').forEach(f => {
                const i = f.querySelector('input[name=id]'); if (i && !r[i.value]) r[i.value] = f.innerText.trim().replace(/\s+/g, ' '); });
            // La página Documentación puede llevar el enlace en un atributo de la tarjeta y no en un <a>.
            for (const m of document.documentElement.innerHTML.matchAll(/\/mod\/folder\/(?:view|download_folder)\.php\?id=(\d+)/g))
                if (!(m[1] in r)) r[m[1]] = '';
            return r; }""") or {}

    def _listar_documentacion(self, cid: int, url: str) -> list[dict]:
        """Archivos de todas las carpetas de la materia, como «Documentación» de cada docente."""
        carpetas = {k: v for (c, k), v in getattr(self, "_carpetas_moodle", {}).items() if c == cid}
        self._ir(url)
        self.page.wait_for_timeout(3000)
        for k, nombre in self._enlaces_carpetas().items():
            if int(k) not in carpetas or len(nombre) > len(carpetas[int(k)]):
                carpetas[int(k)] = nombre
        if not carpetas:
            self._anotar_estructura(f"curso {cid}, Documentación sin carpetas")
        out = {}
        for cmid, nombre in carpetas.items():
            self._chk()
            self._ir(f"{self.campus}/mod/folder/view.php?id={cmid}")
            self.page.wait_for_timeout(1500)
            titulos = self._eval("""() => location.pathname.includes('/mod/folder/view.php') ?
                [...document.querySelectorAll('h1,h2,h3')].map(h => h.innerText.trim().replace(/\\s+/g, ' ')).filter(Boolean) : []""") or []
            nombre = nombre_carpeta(nombre, titulos) or f"Carpeta {cmid}"
            # Una carpeta puede mostrarse dentro de la portada: ahí solo cuentan sus propios archivos.
            hrefs = self._eval(r"""(id) => { const propia = location.pathname.includes('/mod/folder/view.php');
                const caja = propia ? document : document.querySelector('#module-' + id);
                return caja ? [...caja.querySelectorAll('a[href*="/mod_folder/content/"]')].map(a => a.href) : []; }""", cmid) or []
            for h in hrefs:
                p = pieza_documento(cmid, nombre, h)
                if p:
                    out.setdefault(p["key"], p)
            self._log(f"curso {cid}, carpeta {cmid}: {len(hrefs)} archivos")
            if not hrefs:  # no deja ver sus archivos sueltos: se ofrece la carpeta entera en un ZIP
                out[f"doc:{cmid}:zip"] = {
                    "key": f"doc:{cmid}:zip", "ext": "zip", "titulo": f"{nombre} (carpeta completa)", "base": limpiar(nombre, 90),
                    "sub": limpiar(nombre, 60), "url": f"{self.campus}/mod/folder/download_folder.php?id={cmid}"}
        piezas = separar_repetidos(list(out.values()))
        for p in piezas:
            self._chk()
            if not p["key"].endswith(":zip"):  # pedir el ZIP obligaría al campus a crearlo
                p["firma"] = self._firma_remota(p["url"])
        return piezas

    def _bajar_documentacion(self, cid, url, carpeta, keys):
        self._ir(url)
        items = self.estado.curso(cid)["items"]
        for key in keys:
            item = items[key]
            self._empezar(item)
            try:
                href = item.get("url") or ""
                if not href.startswith(self.campus + "/"):
                    raise RuntimeError("enlace no disponible")
                if "/pluginfile.php/" in href:
                    href = href.split("?")[0] + "?forcedownload=1"
                tmp = self._clic_descarga(lambda: self._eval(r"""(u) => { const a = document.createElement('a');
                    a.href = u; a.download = ''; document.body.append(a); a.click(); a.remove(); }""", href),
                    DESCARGA_INICIO, "", self._progreso(item["titulo"]))
                self._guardar(cid, key, tmp, carpeta / (item.get("sub") or ""))
            except (SesionVencida, Cancelado):
                raise
            except Exception as e:
                if self._cancel.is_set():  # Edge se cerró por Detener
                    raise Cancelado()
                self._fallo(item, e)

    def _temas_en_pagina(self) -> list[dict]:
        return self._eval(r"""() => [...document.querySelectorAll('a[title="Descargar PDF del tema"]')]
            .map(a => { const h = a.closest('header'); const t = h && h.querySelector('h1.table-title');
                        return {titulo: t ? t.innerText.trim() : '', href: a.href}; })""")

    def _listar_temario(self, cid: int, url: str) -> list[dict]:
        self._ir(url)
        try:
            self.page.wait_for_selector('a[title="Descargar PDF del tema"]', timeout=45_000)
        except PWTimeout:
            return []
        out, vistos = [], set()
        for i, t in enumerate(self._temas_en_pagina(), 1):
            key, base = base_tema(t["titulo"], i)
            if key in vistos:
                continue
            vistos.add(key)
            out.append({"key": key, "titulo": base, "base": base, "url": t["href"],
                        "firma": self._firma_remota(t["href"])})
        return out

    def _titulos_videos(self) -> list[str]:
        return self._eval(r"""() => [...document.querySelectorAll('button.video-playlist-item-container')]
            .map(b => { const h = b.querySelector('h3.video-title'); return h ? h.innerText.trim() : ''; })""")

    def _listar_audiovisuales(self, cid: int, url: str) -> list[dict]:
        try:
            self._abrir_lista(url, "button.video-playlist-item-container")
        except PWTimeout:
            return []
        self.page.wait_for_timeout(1500)
        out, veces = [], {}
        for t in self._titulos_videos():
            if t:
                n = veces[t] = veces.get(t, 0) + 1
                extra = f" ({n})" if n > 1 else ""
                out.append({"key": "av:" + t + (f"#{n}" if n > 1 else ""), "titulo": t + extra,
                            "base": limpiar(t + extra), "original": t, "ocurrencia": n - 1})
        return out

    def _sesiones_en_pagina(self) -> list[dict]:
        return self._eval(r"""() => [...document.querySelectorAll('.session-box')].map(b => ({
            textos: [...b.querySelectorAll('*')]
                .filter(e => e.children.length === 0 && e.innerText && e.innerText.trim())
                .map(e => e.innerText.trim()),
            descargas: [...b.querySelectorAll('button.dropdown-toggle')].some(x => /Descargas/.test(x.innerText))
        }))""")

    def _esperar_clases(self, maximo: float = 40):
        """La lista de clases se pinta por partes: primero códigos provisionales sin grabación y luego
        los nombres. Se espera a que haya grabaciones y a que deje de cambiar."""
        t0, antes, iguales = time.time(), None, 0
        while time.time() - t0 < maximo:
            self._chk()
            ahora_ve = self._sesiones_en_pagina()
            iguales = iguales + 1 if ahora_ve and ahora_ve == antes else 0
            antes = ahora_ve
            # Sin ninguna grabación puede ser que falte cargar: se da más tiempo antes de creerlo.
            listas = sum(s["descargas"] for s in ahora_ve)
            if iguales >= (3 if ahora_ve and listas == len(ahora_ve) else 8) and (listas or time.time() - t0 > 20):
                return
            self.page.wait_for_timeout(1500)

    def _bajar_por_partes(self, url: str, ext: str, progreso=None) -> Path | None:
        """Pide el archivo directamente con la sesión de la ventana, por partes para no llenar la memoria."""
        destino = self.dir_tmp / f"dl_{uuid.uuid4().hex}{ext}"
        hecho, total, t0 = 0, 1, time.time()
        try:
            with open(destino, "wb") as f:
                while hecho < total:
                    self._chk()
                    fin = hecho + (1024 if not hecho else TROZO) - 1
                    r = self._ctx.request.get(url, headers={"Range": f"bytes={hecho}-{fin}"}, timeout=120_000)
                    try:
                        tipo = r.headers.get("content-type", "")
                        if not hecho:
                            self._log(f"petición directa: {r.status} {tipo[:40]} {r.headers.get('content-range', '')[:60]} "
                                      f"({r.headers.get('content-length', '?')} bytes) en {ruta_segura(r.url)}")
                        if not r.ok or not any(x in tipo for x in ("video", "octet-stream")):
                            if hecho:
                                raise RuntimeError(f"el reproductor cortó la descarga (respuesta {r.status})")
                            return None
                        cuerpo = r.body()
                        rango = re.fullmatch(r"bytes (\d+)-\d+/(\d+)", r.headers.get("content-range", ""))
                        if r.status == 206 and rango and int(rango[1]) == hecho and cuerpo:
                            total = int(rango[2])
                        elif r.status == 200 and not hecho and cuerpo:  # no admite partes: llegó entero
                            total = len(cuerpo)
                        else:
                            raise RuntimeError("el reproductor entregó el video incompleto")
                    finally:
                        r.dispose()
                    f.write(cuerpo)
                    hecho += len(cuerpo)
                    if progreso:
                        progreso(hecho, hecho / max(time.time() - t0, 0.1))
            self._log(f"descarga directa lista ({hecho} bytes)")
            return destino
        finally:
            if hecho < total:
                destino.unlink(missing_ok=True)

    def _dos_veces(self, intento, url: str, selector: str, preparar=None):
        """Repite una vez, con la página recién abierta, una descarga que se cortó o cuya página falló."""
        try:
            return intento()
        except (SesionVencida, Cancelado):
            raise
        except Exception as e:
            if self._cancel.is_set():
                raise
            self._log(f"se repite tras: {type(e).__name__}: {str(e).splitlines()[0][:160] if str(e) else ''}")
        self._abrir_lista(url, selector)
        if preparar:
            preparar()
        else:
            self.page.wait_for_timeout(1500)
        return intento()

    def _abrir_lista(self, url: str, selector: str, titulo_vacia: str = ""):
        """Abre una sección y espera su lista. A veces no carga a la primera: se intenta dos veces."""
        for intento in (1, 2):
            self._ir(url)
            try:
                try:
                    self.page.wait_for_selector(selector, timeout=15_000)
                except PWTimeout:
                    if intento == 1 and self._eval("() => !document.body.innerText.trim()"):
                        self._log("la página sigue en blanco; se abre otra vez")
                        continue
                    self.page.wait_for_selector(selector, timeout=30_000)
                return
            except PWTimeout:
                if titulo_vacia and self._eval("(t) => document.body.innerText.includes(t)", titulo_vacia):
                    raise  # la página sí cargó: es que no tiene elementos
                self._anotar_estructura(f"la lista no cargó (intento {intento})")
                if intento == 2:
                    raise
                self._log("la lista no cargó; se abre otra vez")

    def _listar_clases(self, cid: int, url: str) -> list[dict]:
        try:
            self._abrir_lista(url, ".session-box", "Listado de sesiones")
        except PWTimeout:
            return []
        self._esperar_clases()
        out, vistos = [], set()
        for s in self._sesiones_en_pagina():
            base = base_clase(s["textos"])
            if base in vistos:
                continue
            vistos.add(base)
            out.append({"key": "clase:" + base, "titulo": base, "base": base, "disponible": s["descargas"]})
        return out

    # ---- descargas
    def _bytes_temporales(self) -> int:
        total = 0
        try:
            for f in self.dir_tmp.iterdir():
                if f.is_file() and not f.name.startswith(("dl_", "prog_")):
                    total += f.stat().st_size
        except OSError:
            pass
        return total

    def _esperar_descarga(self, d) -> str:
        """Download.path() de Playwright espera sin límite. Aquí se espera por partes: se corta
        si se pulsa Detener o si pasan DESCARGA_SIN_AVANCE segundos sin que lleguen datos."""
        impl = d._impl_obj
        tarea = impl._loop.create_task(impl.path())
        tam, t_avance = -1, time.time()
        try:
            while not tarea.done():
                if self._cancel.is_set():
                    raise Cancelado()
                ahora_tam = self._bytes_temporales()
                if ahora_tam != tam:
                    tam, t_avance = ahora_tam, time.time()
                elif time.time() - t_avance > DESCARGA_SIN_AVANCE:
                    self._log(f"descarga sin avance por {DESCARGA_SIN_AVANCE} s ({tam} bytes)")
                    raise RuntimeError("UNIR dejó de enviar el archivo")
                self.page.wait_for_timeout(500)  # deja correr a Playwright mientras se espera
            return str(tarea.result())
        except BaseException:
            if not tarea.done():
                tarea.cancel()
                try:
                    d.cancel()
                except Exception:
                    pass
            raise

    def _clic_descarga(self, accion, espera: int, ext_defecto: str, progreso=None, sin_red: int = 0,
                       con_pestana: int = 0) -> Path | None:
        """Hace clic y devuelve el archivo descargado (en la carpeta temporal), venga en esta pestaña o en otra.
        Con `sin_red`, deja de esperar si en esos segundos el clic no provocó ninguna petición.
        Con `con_pestana`, espera hasta esos segundos si se abrió una pestaña, y falla si no entrega nada."""
        descargas, nuevas = [], []

        def on_dl(d):
            descargas.append(d)

        def on_page(p):
            nuevas.append(p)
            p.on("download", on_dl)

        red, pedidas = [], []

        def on_resp(x):
            try:
                if "/Podcast/" in x.url:
                    self._log(f"el reproductor respondió {x.status} {x.headers.get('content-type', '')[:40]} "
                              f"({x.headers.get('content-length', '?')} bytes) en {ruta_segura(x.url)}")
                if len(red) < 40 and x.request.resource_type not in ("image", "font", "stylesheet"):
                    red.append(f"{x.status} {x.request.method} {ruta_segura(x.url)} {x.headers.get('content-type', '')[:40]}")
            except Exception:
                pass

        def on_req(x):
            """Solo cuentan las del botón: el reproductor va pidiendo el video por su cuenta."""
            try:
                if self._es_panopto(x.frame):
                    return
            except Exception:
                pass
            pedidas.append(x.url)

        page, ctx = self.page, self._ctx
        ctx.on("response", on_resp)
        ctx.on("request", on_req)
        page.on("download", on_dl)
        ctx.on("page", on_page)
        try:
            self._log("clic para descargar")
            accion()
            inicio, t_archivo = time.time(), 0.0
            while not descargas and time.time() - inicio < (max(espera, con_pestana) if nuevas else espera):
                self._chk()
                if sin_red and not pedidas and not nuevas and time.time() - inicio > sin_red:
                    self._log("el botón no hizo nada")
                    break
                if con_pestana and any("/Podcast/Download/" in p.url for p in nuevas):
                    t_archivo = t_archivo or time.time()
                    if time.time() - t_archivo > PESTANA_EN_BLANCO:
                        self._log("la pestaña llegó al archivo pero no empieza la descarga")
                        break
                page.wait_for_timeout(400)
        finally:
            page.remove_listener("download", on_dl)
            ctx.remove_listener("page", on_page)
            ctx.remove_listener("response", on_resp)
            ctx.remove_listener("request", on_req)
        self._log(f"descarga {'iniciada' if descargas else 'no iniciada'}; pestañas nuevas: {len(nuevas)}")
        if not descargas and not nuevas:
            try:  # el campus puede explicar en pantalla por qué no la entrega
                aviso = self._eval(r"""() => [...document.querySelectorAll('[role=alert], .alert, .toast, .modal.show')]
                    .map(e => e.innerText.trim().replace(/\s+/g, ' ')).filter(Boolean).join(' | ').slice(0, 200)""", segundos=10)
                self._log(f"mensaje del campus: {aviso or 'ninguno'}")
                self._log(f"red tras el clic: {len(red)} respuestas (detalle en diagnostico.txt)")
                self._anotar_estructura("descarga no iniciada; red: " + (" | ".join(red) or "nada"))
            except Exception:
                pass
        destino = None
        try:
            if descargas:
                d = descargas[0]
                ext = Path(d.suggested_filename or "").suffix or ext_defecto
                vigia = Vigia(self.dir_tmp, progreso) if progreso else None
                try:
                    origen = self._esperar_descarga(d)
                finally:
                    if vigia:
                        vigia.parar()
                fallo = self._acotar(d._impl_obj.failure(), 10)
                if fallo:
                    raise RuntimeError(f"descarga fallida: {fallo}")
                destino = self.dir_tmp / f"dl_{uuid.uuid4().hex}{ext}"
                shutil.move(str(origen), destino)
                self._log(f"descarga lista ({destino.stat().st_size} bytes)")
            else:
                for p in nuevas:
                    url = p.url or ""
                    if not url.startswith("https://"):
                        continue
                    if con_pestana:
                        destino = self._bajar_por_partes(url, ext_defecto, progreso)
                        if destino:
                            break
                        continue
                    cab = ctx.request.fetch(url, method="HEAD", timeout=30_000)
                    tipo = cab.headers.get("content-type", "")
                    if not cab.ok or not any(x in tipo for x in ("pdf", "video", "octet-stream")):
                        continue
                    largo = int(cab.headers.get("content-length") or 0)
                    if not largo or largo > VIDEO_MAX_MEMORIA:
                        raise RuntimeError("el campus no entregó el video como descarga")
                    r = ctx.request.get(url, timeout=600_000)
                    tipo = r.headers.get("content-type", "")
                    if r.ok and any(x in tipo for x in ("pdf", "video", "octet-stream")):
                        ext = ".pdf" if "pdf" in tipo else ext_defecto
                        destino = self.dir_tmp / f"dl_{uuid.uuid4().hex}{ext}"
                        destino.write_bytes(r.body())
                        break
                if con_pestana and nuevas and not destino:
                    for p in nuevas:
                        if not p.is_closed():
                            self._anotar_estructura("pestaña abierta sin descarga", p)
                    raise RuntimeError("el reproductor no entregó el video a tiempo")
        finally:
            for p in nuevas:
                self._cerrar_pagina(p)
            if nuevas:
                self._log("pestañas auxiliares cerradas")
        return destino

    def _renovar_fallos(self):
        """Una versión que corrige la descarga de videos les devuelve sus intentos automáticos."""
        datos = self.estado.datos
        if datos.get("revision_fallos") == REVISION_FALLOS:
            return
        for cur in datos.get("cursos", {}).values():
            for it in cur.get("items", {}).values():
                if it.get("seccion") == "audiovisuales" and it.get("fallos"):
                    it["fallos"] = 1
        self.estado.fijar("revision_fallos", REVISION_FALLOS)

    def _progreso(self, titulo: str):
        def cb(total, vel):
            self.emitir("descarga", fase="progreso", titulo=titulo,
                        mb=round(total / 1_048_576, 1), vel=round(vel / 1_048_576, 2))
        return cb

    def _empezar(self, item: dict):
        self._chk()
        self._cont["i"] += 1
        self.emitir("descarga", fase="inicio", titulo=item.get("titulo"),
                    i=self._cont["i"], n=self._cont["n"])

    def _guardar(self, cid: int, key: str, tmp: Path | None, carpeta: Path):
        cur = self.estado.curso(cid)
        item = cur["items"][key]
        if not tmp:
            # Agota la espera completa: pesa el doble para reintentarla sola menos veces.
            self._fallo(item, RuntimeError("el campus no empezó la descarga"), peso=2)
            return
        carpeta.mkdir(parents=True, exist_ok=True)
        final = carpeta / f"{ajustar_base(carpeta, item['base'])}{tmp.suffix}"
        parcial = final.with_name(final.name + ".part")
        shutil.move(str(tmp), parcial)       # puede ser otro disco: primero se copia completo
        for viejo in mismos_archivos(carpeta, item["base"]):
            if viejo != final:
                viejo.unlink(missing_ok=True)
        os.replace(parcial, final)
        with self.estado.lock:
            item.update(estado="descargado", archivo=self._rel(final), descargado=ahora(),
                        firma=item.get("firma_remota") or item.get("firma"))
            item.pop("fallos", None)
            self.estado.guardar()
        self._cont["ok"] += 1
        self.emitir("descarga", fase="fin", titulo=item.get("titulo"), i=self._cont["i"], n=self._cont["n"])

    def _fallo(self, item: dict, e: Exception, peso: int = 1):
        self._log(f"falló «{item.get('titulo')}» ({item.get('seccion')}): {self._texto_error(e)}")
        with self.estado.lock:
            item["fallos"] = (item.get("fallos") or 0) + peso
            self.estado.guardar()
        self._cont["fallas"].append(item.get("titulo"))
        self.emitir("descarga", fase="error", titulo=item.get("titulo"), mensaje=self._texto_error(e))

    def _t_descargar(self, pedidos: list[dict]):
        self._listo()
        por_curso: dict[str, list[str]] = {}
        total = 0
        with self.estado.lock:
            for p in pedidos:
                c = self.estado.datos["cursos"].get(str(p["cid"]), {})
                if str(p["key"]) in c.get("items", {}):
                    por_curso.setdefault(str(p["cid"]), []).append(str(p["key"]))
                    total += 1
        self._cont = {"i": 0, "n": total, "ok": 0, "fallas": []}
        try:
            for cid, keys in por_curso.items():
                cur = self.estado.curso(cid)
                mapa = None
                for k, etq, carp, _lado in SECCIONES:
                    sel = [key for key in keys if cur.get("items", {}).get(key, {}).get("seccion") == k]
                    if not sel:
                        continue
                    if mapa is None:
                        mapa = self._secciones(int(cid))
                    url = mapa.get(etq)
                    carpeta = self._carpeta_curso(cur) / carp
                    if not url:
                        for key in sel:
                            self._cont["i"] += 1
                            self._fallo(cur["items"][key], RuntimeError("la sección ya no aparece"))
                        continue
                    antes = self._cont["i"]
                    try:
                        getattr(self, "_bajar_" + k)(int(cid), url, carpeta, sel)
                    except (SesionVencida, Cancelado):
                        raise
                    except Exception as e:  # la sección no cargó: cuenta como falla lo que faltaba
                        if self._cancel.is_set():  # Edge se cerró por Detener
                            raise Cancelado()
                        hechos = self._cont["i"] - antes
                        for key in sel[hechos:]:
                            self._cont["i"] += 1
                            self._fallo(cur["items"][key], e)
        finally:
            datos = self.estado.copia()
            self.emitir("cursos", cursos=resumen_cursos(datos))
            self.emitir("descarga_fin", ok=self._cont["ok"], n=self._cont["n"], fallas=self._cont["fallas"])

    def _bajar_programacion(self, cid, url, carpeta, keys):
        item = self.estado.curso(cid)["items"][keys[0]]
        self._empezar(item)
        try:
            tmp = self._prog_cache.pop(cid, None)
            if not (tmp and tmp.exists()):
                self._ir(url)
                self.page.wait_for_selector("#btnGeneraPdf", timeout=45_000)
                tmp = self._clic_descarga(lambda: self.page.click("#btnGeneraPdf"), 90, ".pdf")
            if tmp:
                with self.estado.lock:
                    item["firma_remota"] = firma_pdf(tmp)
            self._guardar(cid, keys[0], tmp, carpeta)
        except (SesionVencida, Cancelado):
            raise
        except Exception as e:
            if self._cancel.is_set():  # Edge se cerró por Detener
                raise Cancelado()
            self._fallo(item, e)

    def _bajar_temario(self, cid, url, carpeta, keys):
        self._ir(url)  # renueva la sesión de cms.unir.net y los enlaces
        try:
            self.page.wait_for_selector('a[title="Descargar PDF del tema"]', timeout=45_000)
            actuales = {}
            for i, t in enumerate(self._temas_en_pagina(), 1):
                actuales.setdefault(base_tema(t["titulo"], i)[0], t["href"])
        except PWTimeout:
            actuales = {}
        items = self.estado.curso(cid)["items"]
        for key in keys:
            item = items[key]
            self._empezar(item)
            try:
                href = actuales.get(key) or item.get("url")
                if not href or not href.startswith("https://"):
                    raise RuntimeError("enlace no disponible")
                r = self._ctx.request.get(href, timeout=600_000)
                if not r.ok:
                    raise RuntimeError(f"HTTP {r.status}")
                cuerpo = r.body()
                if not cuerpo.lstrip()[:5].startswith(b"%PDF"):
                    raise RuntimeError("el campus no devolvió un PDF (¿sesión vencida?)")
                tmp = self.dir_tmp / f"dl_{uuid.uuid4().hex}.pdf"
                tmp.write_bytes(cuerpo)
                self._guardar(cid, key, tmp, carpeta)
            except (SesionVencida, Cancelado):
                raise
            except Exception as e:
                if self._cancel.is_set():  # Edge se cerró por Detener
                    raise Cancelado()
                self._anotar_estructura(f"falló «{item['titulo']}»")
                self._fallo(item, e)

    def _bajar_audiovisuales(self, cid, url, carpeta, keys):
        sel = "button.video-playlist-item-container"
        self._abrir_lista(url, sel)
        self.page.wait_for_timeout(1500)
        items = self.estado.curso(cid)["items"]
        for key in keys:
            item = items[key]
            self._empezar(item)
            try:
                def intento():
                    original = item.get("original") or item["titulo"]
                    posiciones = [n for n, t in enumerate(self._titulos_videos()) if t == original]
                    oc = item.get("ocurrencia") or 0
                    if oc >= len(posiciones):
                        raise RuntimeError("el video ya no aparece en la lista")
                    self.page.locator(sel).nth(posiciones[oc]).click()
                    self.page.wait_for_timeout(3000)
                    boton = self.page.locator("button", has_text="Descargar video").first
                    tmp = self._clic_descarga(boton.click, DESCARGA_INICIO, ".mp4", self._progreso(item["titulo"]), sin_red=12)
                    if not tmp:
                        tmp = self._descargar_panopto(item)
                    return tmp
                tmp = self._dos_veces(intento, url, sel)
                self._guardar(cid, key, tmp, carpeta)
            except (SesionVencida, Cancelado):
                raise
            except Exception as e:
                if self._cancel.is_set():  # Edge se cerró por Detener
                    raise Cancelado()
                self._anotar_estructura(f"falló «{item['titulo']}»")
                self._fallo(item, e)

    @staticmethod
    def _es_panopto(marco) -> bool:
        while marco is not None:
            if (urlsplit(marco.url).hostname or "").endswith(".panopto.eu"):
                return True
            marco = marco.parent_frame
        return False

    def _descargar_panopto(self, item: dict) -> Path | None:
        """El reproductor de Panopto, dentro de la página, trae su propio botón Descargar."""
        fin = time.time() + 45  # el reproductor puede tardar en pintar sus botones
        while True:
            self._chk()
            marcos = [m for m in self.page.frames if self._es_panopto(m)]
            for marco in marcos:
                boton = marco.locator("button, a, [role=button]").filter(has_text=re.compile(r"^\s*Descargar"))
                if not boton.count():
                    boton = marco.locator("[title^='Descargar'], [aria-label^='Descargar']")
                if boton.count():
                    self._log("se prueba el botón Descargar del reproductor")
                    return self._clic_descarga(lambda: boton.first.click(timeout=15_000), 45, ".mp4",
                                               self._progreso(item["titulo"]), con_pestana=DESCARGA_CON_PESTANA)
            if not marcos:
                break
            if time.time() > fin:
                raise RuntimeError("el reproductor no mostró su botón Descargar")
            self.page.wait_for_timeout(1000)
        return None

    def _bajar_clases(self, cid, url, carpeta, keys):
        self._abrir_lista(url, ".session-box")
        self._esperar_clases()
        items = self.estado.curso(cid)["items"]
        for key in keys:
            item = items[key]
            self._empezar(item)
            try:
                def intento():
                    bases = [base_clase(s["textos"]) for s in self._sesiones_en_pagina()]
                    n = bases.index(item["base"]) if item["base"] in bases else -1
                    if n < 0:  # misma fecha y hora con otro nombre, si no hay duda de cuál es
                        mismas = [i for i, b in enumerate(bases) if sesion_de(b) and sesion_de(b) == sesion_de(item["base"])]
                        if len(mismas) != 1:
                            raise RuntimeError("la sesión ya no aparece en la lista")
                        n = mismas[0]
                    caja = self.page.locator(".session-box").nth(n)
                    caja.locator("button.dropdown-toggle", has_text="Descargas").first.click()
                    opcion = caja.locator("button.dropdown-item", has_text="Descargar grabación").first
                    try:
                        tmp = self._clic_descarga(opcion.click, DESCARGA_INICIO, ".mp4", self._progreso(item["titulo"]))
                    finally:
                        try:
                            self.page.keyboard.press("Escape")
                        except Exception:
                            pass
                    return tmp
                tmp = self._dos_veces(intento, url, ".session-box", self._esperar_clases)
                self._guardar(cid, key, tmp, carpeta)
            except (SesionVencida, Cancelado):
                raise
            except Exception as e:
                if self._cancel.is_set():  # Edge se cerró por Detener
                    raise Cancelado()
                self._anotar_estructura(f"falló «{item['titulo']}»")
                self._fallo(item, e)
