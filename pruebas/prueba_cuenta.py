"""Prueba con navegador real y varios campus simulados: la app debe encontrar en cuál está la cuenta
y recordarlo. Si no está en ninguno, la ventana queda abierta y el siguiente intento empieza de cero.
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
CASA = {"ia": "campusonline.unir.net", "edu": "campusvirtual.educacion.unir.net", "otra": "aulas.salud.unir.net"}
pedidos = []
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
        host = self.headers["Host"].split(":")[0]
        if u.path != "/favicon.ico": pedidos.append(host + u.path)
        if host.startswith("crosscutting"):
            if u.path == "/authorize":            # recuerda al usuario, como el de UNIR
                for c in ("mala", *CASA):
                    if "sso=" + c in galleta: return self.ir(f"https://{q['a'][0]}/admin/oauth2callback.php?c={c}")
                return self.ir(f"/login?secreto=1&a={q['a'][0]}")
            if u.path == "/login":
                return self.responder(f"<script>setTimeout(() => location = '/entrar?c={usuario}&a={q['a'][0]}', 300)</script>")
            if u.path == "/entrar":
                return self.ir(f"/authorize?a={q['a'][0]}", Set_Cookie=f"sso={q['c'][0]}; Path=/; Max-Age=9999")
        elif host == "campusvirtual.unir.net":    # portal: el botón abre el campus propio en otra pestaña
            aulas = CASA.get(usuario)
            return self.responder(f"<a id=a target=_blank href='https://{aulas}/my/'>Acceder a mis aulas</a>"
                                  "<script>setTimeout(() => document.getElementById('a').click(), 300)</script>"
                                  if aulas else ERROR)
        elif u.path == "/admin/oauth2callback.php":
            if CASA.get(q["c"][0]) != host and not error_en_my: return self.responder(ERROR)
            return self.ir("/my/", Set_Cookie=f"ses={q['c'][0]}; Path=/")
        elif u.path == "/my/":
            for c in ("mala", *CASA):
                if "ses=" + c in galleta:
                    return self.responder("<script>M = {cfg: {sesskey: 'x'}}</script>Mis cursos"
                                          if CASA.get(c) == host else ERROR)
            return self.ir(f"{SSO}/authorize?state=secreto&a={host}")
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
                                   "--ignore-certificate-errors", "--disable-popup-blocking"]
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
        if r and "campusvirtual.unir.net" in p.url and not visto: visto.append(time.time())
        if visto and time.time() - visto[0] > 3:
            abierta_tras_error.append(not p.is_closed()); p.close()
        return r
    m._cuenta_rechazada = mirar
    m._t_iniciar_sesion()
    m._cuenta_rechazada = original
    return [k["estado"] for t, k in eventos if t == "sesion"]

def nueva(pw, nombre):
    per = almacen.Config().crear(nombre, str(T / "mat")); est = almacen.Estado(per["id"])
    m = Mt(per, est, lambda t, **k: eventos.append((t, k))); m._pw = Lanzador(pw)
    return m

with sync_playwright() as pw:
    # cuenta del campus de siempre: entra directo y no se toca ningún otro
    usuario = "ia"; m = nueva(pw, "ia"); pedidos.clear()
    assert correr(m) == ["esperando", "ok"], eventos
    assert m.campus == CAMPUS and "campus" not in m.estado.datos
    assert not any("campusvirtual" in x for x in pedidos), pedidos
    m._cerrar_ctx(); print("campus de siempre: igual que antes")

    for error_en_my in (False, True):
        # cuenta de educación: pasa sola al otro campus, sin volver a escribir los datos, y lo recuerda
        usuario = "edu"; m = nueva(pw, "edu"); pedidos.clear()
        assert correr(m) == ["esperando", "esperando", "ok"] and ("cursos", {}) in eventos, eventos
        assert m.campus == "https://campusvirtual.educacion.unir.net", m.campus
        assert pedidos.count("crosscutting.unir.net/login") == 1, pedidos
        m._cerrar_ctx(); pedidos.clear(); eventos.clear()
        m2 = Mt(m.perfil, almacen.Estado(m.perfil["id"]), m.emitir); m2._pw = m._pw
        assert m2._verificar() and not any(x.startswith("campusonline") for x in pedidos), pedidos
        m2._cerrar_ctx(); print("campus de educación: lo encuentra y lo recuerda (error en /my/:", error_en_my, ")")
    error_en_my = False

    # campus que la app no conoce: se llega por el portal, en otra pestaña
    usuario = "otra"; m = nueva(pw, "otra")
    assert correr(m)[-1] == "ok" and m.campus == "https://aulas.salud.unir.net", (eventos, m.campus)
    m._cerrar_ctx(); print("campus desconocido: lo encuentra por el portal")

    # usuario sin cuenta en ninguno: la ventana queda abierta y el intento siguiente empieza de cero
    usuario = "mala"; m = nueva(pw, "mala"); abierta_tras_error.clear()
    assert correr(m)[-1] == "requerida", eventos
    assert abierta_tras_error[-1:] == [True] and not m.archivo_sesion.exists() and not m.dir_nav.exists()
    usuario = "ia"
    assert correr(m) == ["esperando", "ok"], eventos
    m._cerrar_ctx()
    log = (m.estado.dir / "registro.log").read_text(encoding="utf-8")
    assert "200 crosscutting.unir.net/login" in log and "secreto" not in log and "?" not in log, log
    print("sin cuenta: ventana abierta y segundo intento desde cero")
srv.shutdown()
