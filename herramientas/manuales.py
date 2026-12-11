"""Convierte los manuales de docs/ en el manual de la app (ui/manual.html) y, con --pdf, en PDF.

Uso:
    python herramientas/manuales.py               solo ui/manual.html
    python herramientas/manuales.py --pdf salida  además los PDF en la carpeta salida
"""

import argparse
import html
import os
import re
import sys
from pathlib import Path

import markdown

RAIZ = Path(__file__).resolve().parent.parent
UI = RAIZ / "ui"
DOCS = [("uso", "manual-de-uso.md", "ATLAS-MASTER-Manual-de-uso.pdf"),
        ("instalacion", "manual-de-instalacion.md", "ATLAS-MASTER-Manual-de-instalacion.pdf")]

ESTILO = """
@font-face { font-family: "Michroma"; src: url("fuentes/michroma-latin-400-normal.woff2") format("woff2"); }
@font-face { font-family: "Special Elite"; src: url("fuentes/special-elite-latin-400-normal.woff2") format("woff2"); }
@font-face { font-family: "Plex Mono"; src: url("fuentes/ibm-plex-mono-latin-400-normal.woff2") format("woff2"); font-weight: 400; }
@font-face { font-family: "Plex Mono"; src: url("fuentes/ibm-plex-mono-latin-700-normal.woff2") format("woff2"); font-weight: 700; }
:root { --tinta: #1b1712; --papel: #fffaf0; --crema: #efe4c8; --marron: #7a4a2a; --rojo: #e8452c; --gris: #6b604f; }
* { box-sizing: border-box; }
html { background: var(--papel); color: var(--tinta); font: 400 15px/1.6 "Plex Mono", Consolas, monospace; }
body { margin: 0; padding: 28px 40px 48px; max-width: 52rem; }
.cabeza { display: flex; gap: 14px; align-items: center; padding-bottom: 14px; border-bottom: 3px solid var(--tinta); }
.cabeza img { width: 46px; height: 46px; border: 2px solid var(--tinta); border-radius: 8px; }
.cabeza b { display: block; font: 400 1.1rem/1 "Michroma", sans-serif; letter-spacing: .06em; }
.cabeza span { font: 400 .62rem/1 "Michroma", sans-serif; letter-spacing: .2em; color: var(--gris); }
nav { display: flex; gap: 10px; margin: 16px 0 0; }
nav a { padding: 6px 12px; border: 2px solid var(--tinta); box-shadow: 3px 3px 0 var(--tinta); color: var(--tinta);
        text-decoration: none; font: 400 .7rem/1 "Michroma", sans-serif; letter-spacing: .08em; background: var(--crema); }
nav a:hover { background: #fff; }
h1 { margin: 28px 0 8px; font: 400 1.9rem/1.2 "Special Elite", "Courier New", monospace; }
h2 { margin: 30px 0 8px; padding-top: 10px; border-top: 1px solid #cdbf9c; font: 400 .85rem/1.3 "Michroma", sans-serif;
     letter-spacing: .08em; text-transform: uppercase; color: var(--marron); }
h3 { margin: 20px 0 6px; font: 400 1.15rem "Special Elite", "Courier New", monospace; }
p, li { max-width: 46rem; }
ol, ul { padding-left: 2.2rem; }
li { margin: .25rem 0; }
table { width: 100%; border-collapse: collapse; margin: 12px 0; border: 2px solid var(--tinta); font-size: .85rem; }
th { background: var(--tinta); color: var(--crema); text-align: left; font: 400 .65rem/1.3 "Michroma", sans-serif; letter-spacing: .08em; }
th, td { padding: 6px 9px; border-bottom: 1px solid #cdbf9c; vertical-align: top; }
tr:nth-child(even) td { background: #f6eedb; }
a { color: var(--marron); }
code { font-family: inherit; background: var(--crema); padding: 0 .25rem; }
.doc + .doc { margin-top: 48px; padding-top: 8px; border-top: 3px double var(--tinta); }
.credito { margin-top: 36px; font: 400 .6rem/1 "Michroma", sans-serif; letter-spacing: .12em; color: var(--gris); text-align: center; }
@page { size: A4; margin: 16mm 15mm; }
@media print {
  html { font-size: 11pt; background: #fff; }
  body { padding: 0; max-width: none; }
  nav { display: none; }
  tr, li { break-inside: avoid; }
  h2, h3 { break-after: avoid; }
}
"""

CABEZA = """<div class="cabeza"><img src="logo.svg" alt=""><div><b>ATLAS·MÁSTER</b><span>ARCHIVO DE CLASES · CAMPUS UNIR · VERSIÓN {version}</span></div></div>"""


def version() -> str:
    m = re.search(r'VERSION\s*=\s*"([^"]+)"', (RAIZ / "version.py").read_text(encoding="utf-8"))
    return m.group(1) if m else ""


def convertir(nombre: str) -> str:
    texto = (RAIZ / "docs" / nombre).read_text(encoding="utf-8")
    texto = re.sub(r"\n\s*Desarrollada por .*?\s*$", "\n", texto)  # el crédito va al pie, una sola vez
    return markdown.markdown(texto, extensions=["tables"], output_format="html")


def sin_enlaces(cuerpo: str) -> str:
    """Dentro de la app un enlace abriría la página en el visor; se deja el texto con la dirección."""
    return re.sub(r'<a href="(https://[^"]+)">(.*?)</a>',
                  lambda m: f'{m.group(2)} (<span class="url">{html.escape(m.group(1).removeprefix("https://"))}</span>)',
                  cuerpo)


def pagina(titulo: str, cuerpo: str, nav: str = "") -> str:
    return (f'<!DOCTYPE html>\n<html lang="es"><head><meta charset="utf-8"><title>{html.escape(titulo)}</title>'
            f"<style>{ESTILO}</style></head><body>{CABEZA.format(version=html.escape(version()))}{nav}{cuerpo}"
            f'<p class="credito">Desarrollada por Fredy Leonardo Martínez Rodríguez - 2026</p></body></html>\n')


def manual_app() -> Path:
    partes = [f'<section class="doc" id="{clave}">{sin_enlaces(convertir(md))}</section>' for clave, md, _ in DOCS]
    nav = '<nav><a href="#uso">Manual de uso</a><a href="#instalacion">Instalación</a></nav>'
    destino = UI / "manual.html"
    destino.write_text(pagina("Manual de ATLAS·MÁSTER", "".join(partes), nav), encoding="utf-8")
    return destino


def pdfs(carpeta: Path) -> list[Path]:
    from playwright.sync_api import sync_playwright
    carpeta.mkdir(parents=True, exist_ok=True)
    hechos, temporales = [], []
    with sync_playwright() as pw:
        if os.name == "nt":
            nav = pw.chromium.launch(channel="msedge")
        else:
            nav = pw.chromium.launch(executable_path=os.environ.get("CHROME") or None)
        try:
            for clave, md, pdf in DOCS:
                tmp = UI / f"_pdf_{clave}.html"  # dentro de ui/ para que carguen logo y fuentes
                temporales.append(tmp)
                tmp.write_text(pagina(pdf[:-4], f'<section class="doc">{convertir(md)}</section>'), encoding="utf-8")
                hoja = nav.new_page()
                hoja.goto(tmp.as_uri(), wait_until="networkidle")
                hoja.evaluate("document.fonts.ready")
                destino = carpeta / pdf
                hoja.pdf(path=str(destino), format="A4", print_background=True, prefer_css_page_size=True)
                hoja.close()
                hechos.append(destino)
        finally:
            nav.close()
            for t in temporales:
                t.unlink(missing_ok=True)
    return hechos


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pdf", metavar="CARPETA", help="genera también los PDF en esta carpeta")
    args = ap.parse_args()
    print("Manual de la app:", manual_app())
    if args.pdf:
        for p in pdfs(Path(args.pdf)):
            print("PDF:", p)


if __name__ == "__main__":
    sys.exit(main())
