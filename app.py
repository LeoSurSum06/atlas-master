"""ATLAS·MÁSTER: descarga y ordena el material del campus de UNIR.

Desarrollada por Fredy Leonardo Martínez Rodríguez - 2026
"""

import json
import os
import sys
import threading
from pathlib import Path

import webview

import actualizador
import motor as M
from almacen import Config, Estado, instancia_unica
from version import VERSION

BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
UI = BASE / "ui"


class Api:
    """Métodos que la interfaz puede llamar. Lo que empieza con _ no se expone."""

    def __init__(self):
        self._config = Config()
        self._ventana = None
        self._motor = None
        self._estado = None
        self._perfil = None
        self._lock = threading.Lock()
        self._nueva = None
        self._actualizando = False

    # ---------- interno ----------
    def _emitir(self, tipo: str, **datos):
        v = self._ventana
        if not v:
            return
        try:
            v.evaluate_js("window.atlas && atlas.recibir(%s)" % json.dumps({"tipo": tipo, **datos}))
        except Exception:
            pass

    @staticmethod
    def _pub(p: dict) -> dict:
        return {"id": p["id"], "nombre": p["nombre"], "carpeta": p["carpeta"],
                "ver_navegador": bool(p.get("ver_navegador"))}

    def _cerrar_motor(self):
        with self._lock:
            if self._motor:
                self._motor.cerrar()
            self._motor = None

    def _activo(self):
        if not (self._motor and self._perfil and self._estado):
            raise RuntimeError("No hay un perfil abierto.")
        return self._motor

    # ---------- versiones ----------
    def buscar_actualizacion(self):
        """Solo en la app instalada (o con ATLAS_ACTUALIZAR=1 para probar)."""
        if not (getattr(sys, "frozen", False) or os.environ.get("ATLAS_ACTUALIZAR") == "1"):
            return {"hay": False, "version": VERSION, "motivo": "desarrollo"}
        try:
            self._nueva = actualizador.buscar(VERSION)
        except Exception:
            return {"hay": False, "version": VERSION, "motivo": "sin_conexion"}
        if not self._nueva:
            return {"hay": False, "version": VERSION}
        n = self._nueva
        return {"hay": True, "version": VERSION, "nueva": n["version"], "notas": n["notas"],
                "mb": round(n["tamano"] / 1_048_576, 1)}

    def actualizar(self):
        if not self._nueva or self._actualizando:
            return {"ok": False, "error": "No hay una versión nueva para instalar."}
        if self._motor and self._motor.ocupado:
            return {"ok": False, "error": "Espera a que termine la grabación en curso o deténla antes de actualizar."}
        self._actualizando = True
        threading.Thread(target=self._instalar_nueva, daemon=True).start()
        return {"ok": True}

    def _instalar_nueva(self):
        def progreso(hecho, total):
            self._emitir("actualizacion", fase="progreso", mb=round(hecho / 1_048_576, 1),
                         total=round(total / 1_048_576, 1))
        try:
            ruta = actualizador.descargar(self._nueva, progreso)
            self._emitir("actualizacion", fase="instalando")
            self._cerrar_motor()
            actualizador.instalar(ruta)
        except Exception as e:
            self._actualizando = False
            self._emitir("actualizacion", fase="error", mensaje=str(e)[:300])
            return
        threading.Timer(1.5, self._ventana.destroy).start()

    def pagina_version(self):
        url = (self._nueva or {}).get("pagina") or actualizador.PAGINA
        if hasattr(os, "startfile"):
            os.startfile(url)

    # ---------- perfiles ----------
    def inicio(self):
        return {"version": VERSION,
                "perfiles": [self._pub(p) for p in self._config.perfiles()],
                "ultimo": self._config.datos.get("ultimo")}

    def elegir_carpeta(self):
        tipo = getattr(getattr(webview, "FileDialog", None), "FOLDER", None)
        if tipo is None:
            tipo = webview.FOLDER_DIALOG
        r = self._ventana.create_file_dialog(tipo)
        if not r:
            return None
        return r[0] if isinstance(r, (list, tuple)) else str(r)

    def crear_perfil(self, nombre, carpeta):
        try:
            return {"ok": True, "perfil": self._pub(self._config.crear(nombre, carpeta))}
        except (ValueError, OSError) as e:
            return {"ok": False, "error": str(e)}

    def abrir_perfil(self, pid):
        p = self._config.perfil(str(pid))
        if not p:
            return {"ok": False, "error": "Ese perfil ya no existe."}
        self._cerrar_motor()
        self._perfil = p
        self._estado = Estado(p["id"])
        self._config.marcar_ultimo(p["id"])
        datos = self._estado.copia()  # antes de arrancar, para no pisar lo que el motor mande después
        with self._lock:
            self._motor = M.Motor(self._perfil, self._estado, self._emitir)
        self._motor.tarea("arranque")
        return {"ok": True, "perfil": self._pub(p), "usuario": datos.get("usuario", ""),
                "cursos": M.resumen_cursos(datos)}

    def salir_perfil(self):
        self._cerrar_motor()
        self._perfil = self._estado = None
        return self.inicio()

    def eliminar_perfil(self, pid):
        if self._perfil and self._perfil["id"] == pid:
            self.salir_perfil()
        try:
            self._config.eliminar(str(pid))
        except ValueError:
            pass
        return self.inicio()

    def cambiar_carpeta(self):
        if self._activo().ocupado:
            return {"ok": False, "error": "Espera a que termine el trabajo en curso para cambiar la carpeta."}
        ruta = self.elegir_carpeta()
        if not ruta:
            return None
        self._config.actualizar(self._perfil["id"], carpeta=ruta)
        self._perfil["carpeta"] = ruta  # el motor comparte este diccionario
        return {"ok": True, "carpeta": ruta}

    def ver_navegador(self, valor):
        self._activo()
        self._config.actualizar(self._perfil["id"], ver_navegador=bool(valor))
        self._perfil["ver_navegador"] = bool(valor)
        return bool(valor)

    # ---------- sesión ----------
    def conectar(self):
        self._activo().tarea("iniciar_sesion")

    def desconectar(self):
        self._activo().tarea("cerrar_sesion")

    # ---------- materias ----------
    def cursos(self):
        self._activo()
        return M.resumen_cursos(self._estado.copia())

    def curso(self, cid):
        self._activo()
        return M.detalle_curso(self._estado.copia(), str(cid))

    def revisar(self, ids):
        ids = [str(int(i)) for i in (ids or [])]
        if ids:
            self._activo().tarea("escanear", ids, False)

    def revisar_en_curso(self):
        m = self._activo()
        m.tarea("cursos")  # relee la lista de materias antes de revisar
        m.tarea("revisar_en_curso")

    def descargar(self, pedidos):
        limpio = []
        for p in pedidos or []:
            try:
                limpio.append({"cid": str(int(p["cid"])), "key": str(p["key"])[:300]})
            except (KeyError, TypeError, ValueError):
                continue
        if limpio:
            self._activo().tarea("descargar", limpio)

    def detener(self):
        if self._motor:
            self._motor.cancelar()

    def abrir_carpeta(self, cid=None):
        self._activo()
        raiz = Path(self._perfil["carpeta"])
        destino = raiz
        if cid:
            cur = self._estado.copia()["cursos"].get(str(cid))
            if cur:
                candidato = M.carpeta_de(raiz, cur)
                if candidato.exists():
                    destino = candidato
        raiz.mkdir(parents=True, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(str(destino))


def _avisar(texto: str):
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, texto, "ATLAS·MÁSTER", 0x40)
    else:
        print(texto)


def main():
    bloqueo = instancia_unica()
    if bloqueo is None:
        _avisar("ATLAS·MÁSTER ya está abierta. Búscala en la barra de tareas.")
        return
    api = Api()
    ventana = webview.create_window(
        "ATLAS·MÁSTER", url=str(UI / "index.html"), js_api=api,
        width=1240, height=820, min_size=(1000, 660), background_color="#15120E")
    api._ventana = ventana
    try:
        webview.start(debug=os.environ.get("ATLAS_DEBUG") == "1", private_mode=True)
    finally:
        api._cerrar_motor()
        bloqueo.close()


if __name__ == "__main__":
    main()
