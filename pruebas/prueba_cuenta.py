"""Prueba con navegador real y un campus simulado: UNIR rechaza al usuario que inició sesión. La
ventana debe quedar abierta y, al cerrarla, el siguiente intento debe empezar de cero.
Usa Edge (Windows) o el Chrome que indique la variable CHROME. Necesita openssl. No forma parte de
la comprobación automática."""
import os, ssl, subprocess, sys, tempfile, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
T = Path(tempfile.mkdtemp())
os.environ["APPDATA"] = str(T / "roaming"); os.environ["LOCALAPPDATA"] = str(T / "local")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import almacen, motor as M
from playwright.sync_api import sync_playwright

CAMPUS, SSO = "https://campusonline.unir.net", "https://crosscutting.unir.net"
usuario = "mala"      # con qué usuario entra la persona en la página de inicio de sesión
error_en_my = False
ERROR = "<h1>Error</h1><p>No tienes permiso para acceder a la plataforma, no existe ninguna cuenta asociada a tu usuario.</p>"

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def responder(self, html="", codigo=200, **cab):
        self.send_response(codigo); self.send_header("Content-Type", "text/html; charset=utf-8")
        for k, v in cab.items(): self.send_header(k.replace("_", "-"), v)
        self.end_headers(); self.wfile.write(html.encode())
    def ir(self, a, **cab): self.responder(codigo=302, Location=a, **cab)
    def do_GET(self):
        u = urlsplit(self.path); q = parse_qs(u.query); galleta = self.headers.get("Cookie") or ""
        if self.headers["Host"].startswith("crosscutting"):
            if u.path == "/authorize":            # recuerda al usuario, como el de UNIR
                for c in ("buena", "mala"):
                    if "sso=" + c in galleta: return self.ir(CAMPUS + "/admin/oauth2callback.php?c=" + c)
                return self.ir("/login?secreto=1")
            if u.path == "/login":
                return self.responder(f"<script>setTimeout(() => location = '/entrar?c={usuario}', 300)</script>")
            if u.path == "/entrar": return self.ir("/authorize", Set_Cookie=f"sso={q['c'][0]}; Path=/; Max-Age=9999")
        elif u.path == "/admin/oauth2callback.php":
            if q["c"] == ["mala"] and not error_en_my: return self.responder(ERROR)
            return self.ir("/my/", Set_Cookie=f"ses={q['c'][0]}; Path=/")
        elif u.path == "/my/":
            if "ses=buena" in galleta: return self.responder("<script>M = {cfg: {sesskey: 'x'}}</script>Mis cursos")
            if "ses=mala" in galleta: return self.responder(ERROR)
            return self.ir(SSO + "/authorize?state=secreto")
        self.responder(codigo=404)

subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=prueba",
                "-keyout", str(T / "k.pem"), "-out", str(T / "c.pem")], check=True, capture_output=True)
srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); tls.load_cert_chain(T / "c.pem", T / "k.pem")
srv.socket = tls.wrap_socket(srv.socket, server_side=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()

eventos = []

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

abierta_tras_error = []
def correr(m):
    """Conectar. Si sale el rechazo, la persona lo lee 3 s y cierra la ventana."""
    eventos.clear(); visto = []
    original = m._cuenta_rechazada
    def mirar(p):
        r = original(p)
        if r and not visto: visto.append(time.time())
        if visto and time.time() - visto[0] > 3:
            abierta_tras_error.append(not p.is_closed()); p.close()
        return r
    m._cuenta_rechazada = mirar
    m._t_iniciar_sesion()
    m._cuenta_rechazada = original
    return [k["estado"] for t, k in eventos if t == "sesion"]

with sync_playwright() as pw:
    for error_en_my in (False, True):
        per = almacen.Config().crear(f"Prueba {error_en_my}", str(T / "mat")); est = almacen.Estado(per["id"])
        m = Mt(per, est, lambda t, **k: eventos.append((t, k))); m._pw = Lanzador(pw)
        usuario = "mala"; abierta_tras_error.clear()
        assert correr(m) == ["esperando", "esperando", "requerida"], eventos
        assert abierta_tras_error == [True] and not m.archivo_sesion.exists() and not m.dir_nav.exists()
        usuario = "buena"
        assert correr(m) == ["esperando", "ok"] and ("cursos", {}) in eventos, eventos
        assert m.archivo_sesion.exists()
        m._cerrar_ctx()
        log = (est.dir / "registro.log").read_text(encoding="utf-8")
        assert "302 crosscutting.unir.net/authorize" in log and "200 crosscutting.unir.net/login" in log, log
        assert "secreto" not in log and "?" not in log, log
        print("rechazo con la ventana abierta y segundo intento desde cero: bien (error en /my/:", error_en_my, ")")
srv.shutdown()
