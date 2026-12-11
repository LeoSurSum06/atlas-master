"""Prueba con navegador real: una descarga que se queda sin datos se corta y Detener responde.
Usa Edge (Windows) o el Chrome que indique la variable CHROME. No forma parte de la comprobación automática."""
import os, sys, threading, time, tempfile
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import motor as M
from playwright.sync_api import sync_playwright

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/":
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers()
            self.wfile.write(b'<a id="b" href="/bien">b</a><a id="l" href="/lento">l</a>'
                             b'<button id="p" onclick="window.open(\'/bien\')">p</button>'); return
        self.send_response(200); self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Disposition", "attachment; filename=x.pdf")
        self.send_header("Content-Length", "200000"); self.end_headers()
        self.wfile.write(b"%PDF" + b"0" * 1000); self.wfile.flush()
        if self.path == "/bien":
            self.wfile.write(b"0" * (200000 - 1004)); return
        time.sleep(60)

srv = ThreadingHTTPServer(("127.0.0.1", 8765), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
M.DESCARGA_SIN_AVANCE = 4
T = Path(tempfile.mkdtemp())

class Mt(M.Motor):
    def __init__(s):
        s._cancel = threading.Event(); s.dir_tmp = T / "tmp"; s.dir_tmp.mkdir()
        s.archivo_sesion = T / "sesion.bin"
    def _log(s, t): print("log:", t)
    perfil = {"id": "000000000000"}

with sync_playwright() as pw:
    m = Mt()
    m._ctx = pw.chromium.launch_persistent_context(str(T / "nav"), **({"executable_path": os.environ["CHROME"]} if os.environ.get("CHROME") else {"channel": "msedge"}),
                                                    headless=True, accept_downloads=True, downloads_path=str(m.dir_tmp))
    m.page = m._ctx.new_page(); m.page.goto("http://127.0.0.1:8765/")
    f = m._clic_descarga(lambda: m.page.click("#b"), 20, ".pdf"); print("bien:", f.name, f.stat().st_size)
    t0 = time.time()
    try:
        m._clic_descarga(lambda: m.page.click("#l"), 20, ".pdf"); print("FALLO: no cortó")
    except RuntimeError as e:
        print("lento cortado:", e, round(time.time() - t0, 1), "s")
    threading.Timer(2, m._cancel.set).start(); t0 = time.time()
    try:
        m._clic_descarga(lambda: m.page.click("#l"), 20, ".pdf"); print("FALLO: no detuvo")
    except M.Cancelado:
        print("detenido en", round(time.time() - t0, 1), "s")
    m._cancel.clear()
    f = m._clic_descarga(lambda: m.page.click("#b"), 20, ".pdf"); print("sigue funcionando:", f.stat().st_size)
    f = m._clic_descarga(lambda: m.page.click("#p"), 20, ".pdf"); print("por pestaña nueva:", f.stat().st_size)
    t0 = time.time()
    try:
        m._eval("() => new Promise(() => {})", segundos=3); print("FALLO: evaluate sin límite")
    except RuntimeError as e:
        print("evaluate acotado:", e, round(time.time() - t0, 1), "s")
    print("la página sigue viva:", m._eval("() => 1 + 1"))
    print("cookies:", type(m._acotar(m._ctx._impl_obj.cookies(None), 5)).__name__)
    m._cerrar_ctx(); print("contexto cerrado:", m._ctx is None)
srv.shutdown()
