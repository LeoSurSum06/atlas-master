"""Prueba con navegador real y un Moodle simulado: la Documentación de cada docente se lista y se
descarga con sus subcarpetas. Usa Edge (Windows) o el Chrome que indique la variable CHROME.
No forma parte de la comprobación automática."""
import os, sys, tempfile, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import unquote, urlsplit
T = Path(tempfile.mkdtemp())
os.environ["APPDATA"] = str(T / "roaming"); os.environ["LOCALAPPDATA"] = str(T / "local")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import almacen, motor as M
from playwright.sync_api import sync_playwright

PF = "/pluginfile.php/55/mod_folder/content/3/"
PAGINAS = {
    "/mod/folder/view.php?id=13": "<h1>Materia</h1><h2>Documentación + LUIS GIL</h2>Sin archivos a la vista",
    "/av": """<button class=video-playlist-item-container><h3 class=video-title>V1</h3></button><button onclick="
        location = '/corta.mp4'">Descargar video</button>""",
    "/clases": """<div id=l></div><script>
        const caja = (t, d) => `<div class=session-box><p>10 sep. 2026</p><p>06:00</p><p>${t}</p>${d ? '<button class=dropdown-toggle>Descargas</button>' : ''}</div>`;
        setTimeout(() => l.innerHTML = caja('CODIGO', false), 300);
        setTimeout(() => l.innerHTML = caja('Semana 1', true), 7000);</script>""",
    "/course/view.php": '<a class="nav-link" href="/course/format/proexperience/folders.php?id=1">Documentación</a><a href="/mod/lti/view.php?id=8">Temas</a>'
                        '<li id="module-12"><a href="/mod/folder/view.php?id=12">Lecturas</a>'
                        '<a href="/pluginfile.php/66/mod_folder/content/0/nota.txt?forcedownload=1">nota.txt</a></li>'
                        '<li id="module-99"><a href="/pluginfile.php/77/mod_folder/content/0/ajeno.txt">ajeno</a></li>',
    "/course/format/proexperience/folders.php": '<div data-url="/mod/folder/view.php?id=13"><h3>Recursos</h3>Grupo/s</div>'
        '<a href="/mod/folder/view.php?id=11">Documentación Ana Pérez<span class="accesshide"> Carpeta</span></a>',
    "/mod/folder/view.php?id=11": f'<a href="{PF}Gu%C3%ADa%201.pdf?forcedownload=1">a</a><a href="{PF}Gu%C3%ADa%201.docx?forcedownload=1">b</a>'
                                  f'<a href="{PF}Bloque%201/Lectura.pdf?forcedownload=1">c</a>',
}
cortes = 0
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_HEAD(self): self.do_GET()
    def do_GET(self):
        ruta = urlsplit(self.path).path
        if self.path == "/mod/folder/view.php?id=12":  # carpeta mostrada dentro de la portada
            self.send_response(302); self.send_header("Location", "/course/view.php?id=1#module-12"); self.end_headers(); return
        if ruta == "/corta.mp4":  # la primera vez se corta a mitad; la segunda llega entera
            global cortes
            cortes += 1
            self.send_response(200); self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Disposition", "attachment; filename=v.mp4"); self.send_header("Content-Length", "50000"); self.end_headers()
            self.wfile.write(b"0" * (1000 if cortes == 1 else 50000)); self.wfile.flush(); self.close_connection = True; return
        if ruta == "/partes.mp4":
            a, b = map(int, self.headers["Range"][6:].split("-"))
            cuerpo = {206: video[a:b + 1], 200: video, 403: b"no"}[estado_http]
            self.send_response(estado_http); self.send_header("Content-Type", "text/html" if estado_http == 403 else "video/mp4")
            if estado_http == 206: self.send_header("Content-Range", f"bytes {a}-{a + len(cuerpo) - 1}/{len(video)}")
            self.send_header("Content-Length", str(len(cuerpo))); self.end_headers(); self.wfile.write(cuerpo); return
        if ruta == "/tarda.txt":
            time.sleep(5)
            self.send_response(200); self.send_header("Content-Type", "video/mp4"); self.send_header("Content-Length", "2")
            self.send_header("Content-Disposition", "attachment; filename=v.mp4"); self.end_headers(); self.wfile.write(b"ok"); return
        if "download_folder" in ruta:
            cuerpo = b"PK zip"
            self.send_response(200); self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", "attachment; filename=todo.zip")
        elif "pluginfile" in ruta:
            cuerpo = ("contenido de " + unquote(ruta.rsplit("/", 1)[1])).encode()
            self.send_response(200); self.send_header("Content-Type", "application/octet-stream")
            self.send_header("ETag", '"abc"'); self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + ruta.rsplit("/", 1)[1])
        else:
            cuerpo = (PAGINAS.get(self.path) or PAGINAS.get(ruta) or "").encode()
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo))); self.end_headers()
        if self.command == "GET": self.wfile.write(cuerpo)

srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

class Mt(M.Motor):
    campus = f"http://127.0.0.1:{srv.server_port}"
    def _bucle(s): pass
    def _listo(s): pass
    def _diagnosticar_documentos(s, cid): pass
    def _listar_temario(s, cid, url): assert url.endswith("/mod/lti/launch.php?id=8"), url; return []

with sync_playwright() as pw:
    per = almacen.Config().crear("Doc", str(T / "mat")); est = almacen.Estado(per["id"])
    m = Mt(per, est, lambda t, **k: None); m.dir_tmp.mkdir(parents=True)
    m._ctx = pw.chromium.launch_persistent_context(str(T / "nav"), headless=True, accept_downloads=True,
        downloads_path=str(m.dir_tmp), **({"executable_path": os.environ["CHROME"]} if os.environ.get("CHROME") else {"channel": "msedge"}))
    m.page = m._ctx.new_page()
    cur = est.curso(1); cur.update(nombre="Materia", nombre_corto="Materia", estado="en_curso"); M.asignar_carpetas(est.datos["cursos"])
    m._escanear_curso(1, "2026-01-01T00:00:00")
    items = cur["items"]
    print(*[f"{it['titulo']} -> {it['sub']}/{it['base']}" for it in items.values()], sep="\n")
    assert len(items) == 5 and not any("ajeno" in it["titulo"] for it in items.values())
    m._t_descargar([{"cid": "1", "key": k} for k in items])
    raiz = m._carpeta_curso(cur) / "5 Documentación"
    hay = {p.relative_to(raiz).as_posix(): p.read_text(encoding="utf-8") for p in raiz.rglob("*") if p.is_file()}
    assert hay == {"Documentación Ana Pérez/Guía 1 (pdf).pdf": "contenido de Guía 1.pdf",
                   "Documentación Ana Pérez/Guía 1 (docx).docx": "contenido de Guía 1.docx",
                   "Documentación Ana Pérez/Bloque 1/Lectura.pdf": "contenido de Lectura.pdf",
                   "Documentación + LUIS GIL/Documentación + LUIS GIL.zip": "PK zip",
                   "Lecturas/nota.txt": "contenido de nota.txt"}, hay
    assert all(it["estado"] == "descargado" for it in items.values())
    m._escanear_curso(1, "2026-01-02T00:00:00")  # una segunda revisión no vuelve a ofrecer nada
    assert len(items) == 5 and all(it["estado"] == "descargado" for it in items.values()), items
    c = m._listar_clases(1, m.campus + "/clases")  # la lista tarda en mostrar los nombres definitivos
    assert [(x["base"], x["disponible"]) for x in c] == [("2026-09-10 0600 - Semana 1", True)], c
    cur["items"]["av:V1"] = {"seccion": "audiovisuales", "titulo": "V1", "base": "V1", "estado": "pendiente"}
    m._cont = {"i": 0, "n": 1, "ok": 0, "fallas": []}
    m._bajar_audiovisuales(1, m.campus + "/av", raiz.parent / "3 Recursos audiovisuales", ["av:V1"])
    assert cortes == 2 and (raiz.parent / "3 Recursos audiovisuales" / "V1.mp4").stat().st_size == 50000, (cortes, m._cont)
    # un botón que no hace nada no gasta la espera completa; uno que tarda en responder sí se espera
    m.page.set_content("<button id=n>nada</button>"); t0 = time.time()
    assert m._clic_descarga(lambda: m.page.click("#n"), 60, ".mp4", sin_red=2) is None and time.time() - t0 < 10
    # el reproductor pide el video sin parar en su marco: eso no cuenta como respuesta del botón
    m._ctx.route("https://unir.cloud.panopto.eu/**", lambda r: r.fulfill(content_type="text/html",
        body="<script>setInterval(() => fetch('/trozo'), 300)</script>"))
    m.page.set_content("<iframe src='https://unir.cloud.panopto.eu/v'></iframe><button id=n>nada</button>")
    m.page.wait_for_timeout(1500); t0 = time.time()
    assert m._clic_descarga(lambda: m.page.click("#n"), 60, ".mp4", sin_red=3) is None and time.time() - t0 < 12
    m._ir(m.campus + "/vacia")
    m.page.set_content("<button id=t onclick=\"location='/tarda.txt'\">x</button>")
    assert m._clic_descarga(lambda: m.page.click("#t"), 60, ".mp4", sin_red=2).stat().st_size == 2
    # si el botón abre una pestaña, se espera más; si no entrega nada, falla para que se repita
    m._ctx.route("**/lenta", lambda r: r.fulfill(content_type="text/html",
        body="<script>setTimeout(() => location = '/tarda.txt', 4000)</script>preparando"))
    m._ctx.route("**/muerta", lambda r: r.fulfill(content_type="text/html", body="preparando"))
    abiertas = len(m._ctx.pages)
    for ruta, entrega in (("/lenta", True), ("/muerta", False)):
        m._ir(m.campus + "/vacia")
        m.page.set_content(f"<button id=p onclick=\"window.open('{ruta}')\">x</button>")
        try:
            tmp = m._clic_descarga(lambda: m.page.click("#p"), 2, ".mp4", con_pestana=15 if entrega else 4)
            assert entrega and tmp.stat().st_size == 2
        except RuntimeError as e:
            assert not entrega and "a tiempo" in str(e), e
        assert len(m._ctx.pages) == abiertas, (ruta, [p.url for p in m._ctx.pages])
    # la pestaña llega al archivo y queda en blanco: se pide por partes con la misma sesión
    M.PESTANA_EN_BLANCO, M.TROZO = 2, 20000
    video, estado_http, real = bytes(range(256)) * 200, 206, M.Motor._bajar_por_partes
    M.Motor._bajar_por_partes = lambda s, url, *a: real(s, m.campus + "/partes.mp4", *a)
    m._ctx.route("https://unir.cloud.panopto.eu/Panopto/Podcast/Download/**", lambda r: r.fulfill(content_type="text/html", body=""))
    m._ctx.route("https://unir.cloud.panopto.eu/v2", lambda r: r.fulfill(content_type="text/html", body="""<script>
        setTimeout(() => document.body.innerHTML = `<button onclick="window.open('/Panopto/Podcast/Download/a.mp4')">Descargar</button>`, 3000)</script>"""))
    avance = []
    m._progreso = lambda t: lambda total, vel: avance.append(total)
    for estado_http in (206, 200, 403):
        m._ir(m.campus + "/vacia")
        m.page.set_content("<iframe src='https://unir.cloud.panopto.eu/v2'></iframe>")
        m.page.wait_for_timeout(1000)
        try:
            tmp = m._descargar_panopto({"titulo": "V"})  # el botón aún no está: lo espera
            assert estado_http != 403 and tmp.read_bytes() == video, estado_http
        except RuntimeError as e:
            assert estado_http == 403 and "a tiempo" in str(e), e
        assert len(m._ctx.pages) == abiertas
    assert avance[:2] == [1024, 21024] and avance[-1] == len(video), avance
    assert len(list(m.dir_tmp.glob("dl_*.mp4"))) >= 2 and all(f.stat().st_size for f in m.dir_tmp.glob("dl_*.mp4"))
    # los videos agotados recuperan sus intentos una sola vez
    v = cur["items"]["av:V1"]; m.estado.datos.pop("revision_fallos", None)
    v["fallos"] = 5; m._renovar_fallos(); assert v["fallos"] == 1
    v["fallos"] = 5; m._renovar_fallos(); assert v["fallos"] == 5
    # una lista que se queda en blanco se vuelve a abrir pronto
    veces = []
    m._ctx.route("**/blanca", lambda r: (veces.append(1), r.fulfill(content_type="text/html",
        body="" if len(veces) == 1 else "<p class=lista>ya</p>"))[1])
    t0 = time.time()
    m._abrir_lista(m.campus + "/blanca", ".lista")
    assert len(veces) == 2 and time.time() - t0 < 30, veces
    m._cerrar_ctx(guardar=False)
srv.shutdown()
print("documentación: bien")
