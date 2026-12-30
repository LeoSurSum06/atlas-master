"""Prueba con navegador real y un campus simulado: Microsoft entra solo con una cuenta que UNIR no
conoce (la de Windows) y la app debe pedir la cuenta y entrar con la correcta.
Usa Edge (Windows) o el Chrome que indique la variable CHROME. Necesita openssl. No forma parte de
la comprobación automática."""
import os, ssl, subprocess, sys, tempfile, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
T = Path(tempfile.mkdtemp())
os.environ["APPDATA"] = str(T / "roaming"); os.environ["LOCALAPPDATA"] = str(T / "local")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import almacen, motor as M
from playwright.sync_api import sync_playwright

CAMPUS, MS = "https://campusonline.unir.net", "https://login.microsoftonline.com"
pedidos = []
siempre_mal = False
error_en_my = False
ERROR = "<h1>Error</h1><p>No tienes permiso para acceder a la plataforma, no existe ninguna cuenta asociada a tu usuario.</p>"

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def responder(self, html="", codigo=200, **cab):
        self.send_response(codigo); self.send_header("Content-Type", "text/html; charset=utf-8")
        for k, v in cab.items(): self.send_header(k.replace("_", "-"), v)
        self.end_headers(); self.wfile.write(html.encode())
    def do_GET(self):
        u = urlsplit(self.path); q = parse_qs(u.query); galleta = self.headers.get("Cookie") or ""
        if self.headers["Host"].startswith("login.microsoftonline.com"):
            if u.path == "/favicon.ico": return self.responder(codigo=404)
            pedidos.append(self.path)
            if q.get("prompt") == ["select_account"]:     # selector: la persona elige la buena
                cual = "mala" if siempre_mal else "buena"
                return self.responder(f"<script>setTimeout(() => location = '{CAMPUS}/vuelta?c={cual}', 300)</script>")
            return self.responder(codigo=302, Location=CAMPUS + "/vuelta?c=mala")  # entra sola
        if u.path == "/vuelta":
            if q["c"] == ["buena"]:
                return self.responder(codigo=302, Location="/my/", Set_Cookie="ses=buena; Path=/")
            if error_en_my:
                return self.responder(codigo=302, Location="/my/", Set_Cookie="ses=mala; Path=/")
            return self.responder(ERROR)
        if u.path == "/my/":
            if "ses=buena" in galleta: return self.responder("<script>M = {cfg: {sesskey: 'x'}}</script>Mis cursos")
            if "ses=mala" in galleta: return self.responder(ERROR)
            return self.responder(codigo=302, Location=MS + "/abc/oauth2/authorize?client_id=1&state=a%2Bb")
        self.responder(codigo=404)

subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=prueba",
                "-keyout", str(T / "k.pem"), "-out", str(T / "c.pem")], check=True, capture_output=True)
srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); tls.load_cert_chain(T / "c.pem", T / "k.pem")
srv.socket = tls.wrap_socket(srv.socket, server_side=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()

class Lanzador:
    """Abre el navegador de verdad, pero con todas las direcciones apuntando al campus simulado."""
    def __init__(s, pw): s.chromium, s._c = s, pw.chromium
    def launch_persistent_context(s, ruta, **op):
        op["args"] = op["args"] + [f"--host-resolver-rules=MAP * 127.0.0.1:{srv.server_port}", "--no-proxy-server",
                                   "--ignore-certificate-errors"]
        op["ignore_https_errors"] = True
        if os.environ.get("CHROME"):
            op.pop("channel"); op["executable_path"] = os.environ["CHROME"]; op["headless"] = True
        return s._c.launch_persistent_context(ruta, **op)

class Mt(M.Motor):
    def _bucle(s): pass
    def _t_cursos(s): eventos.append(("cursos", {}))
    def _t_revisar_en_curso(s): pass

def correr(pw, vieja=False):
    global eventos
    eventos = []; pedidos.clear()
    per = almacen.Config().crear("Prueba", str(T / "mat")); est = almacen.Estado(per["id"])
    m = Mt(per, est, lambda t, **k: eventos.append((t, k))); m._pw = Lanzador(pw)
    if vieja:
        almacen.guardar_secreto(m.archivo_sesion, [{"name": "vieja", "value": "1", "domain": ".unir.net", "path": "/"}])
    m._t_iniciar_sesion()
    guardadas = almacen.leer_secreto(m.archivo_sesion) or []
    m._cerrar_ctx(guardar=False)
    return [k["estado"] for t, k in eventos if t == "sesion"], guardadas, eventos

with sync_playwright() as pw:
    est, gal, ev = correr(pw)
    assert est == ["esperando", "ok"] and ("cursos", {}) in ev, est
    assert pedidos == ["/abc/oauth2/authorize?client_id=1&state=a%2Bb&prompt=select_account"], pedidos
    print("cinta nueva: pregunta la cuenta y entra")
    for error_en_my in (False, True):
        est, gal, ev = correr(pw, vieja=True)
        assert est == ["esperando", "esperando", "ok"], (error_en_my, est)
        assert "prompt" not in pedidos[0] and "select_account" in pedidos[-1], pedidos
        assert not any(c["name"] == "vieja" for c in gal), gal
        print("cinta atascada: descarta la cuenta rechazada, pregunta y entra (error en /my/:", error_en_my, ")")
    siempre_mal = True
    est, gal, ev = correr(pw)
    assert est == ["esperando"] * M.INTENTOS_CUENTA + ["requerida"] and not gal, (est, gal)
    print("siempre rechazada: se detiene y no guarda la sesión")
srv.shutdown()
