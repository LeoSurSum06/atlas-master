/* ATLAS·MÁSTER — interfaz. Todo texto que viene del campus se inserta con textContent. */
"use strict";

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

function el(tag, props = {}, ...hijos) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k === "style") n.style.cssText = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k in n && typeof v !== "string") n[k] = v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const h of hijos.flat()) if (h != null) n.append(h.nodeType ? h : document.createTextNode(String(h)));
  return n;
}

const SECC = [
  ["programacion", "PS", "Programación semanal", "A"],
  ["temario", "TE", "Temario", "A"],
  ["documentacion", "DO", "Documentación", "A"],
  ["audiovisuales", "AV", "Recursos audiovisuales", "B"],
  ["clases", "CL", "Clases", "B"],
];
const ESTADOS = { en_curso: "En curso", por_cursar: "Por cursar", cursada: "Cursadas", sin_clasificar: "Sin clasificar" };
const TAGS = { descargado: "EN ARCHIVO", pendiente: "PENDIENTE", actualizado: "ACTUALIZADO", sin_grabacion: "SIN GRABACIÓN" };

const S = {
  perfil: null, cursos: [], filtro: "en_curso", curso: null, detalle: null,
  ocupado: false, sesion: "?", novedades: [], selDetalle: new Set(), selModal: new Set(),
  borrar: null, selCursos: new Set(), visor: null, enInicio: true,
};

const api = () => window.pywebview.api;

/* ---------- utilidades de interfaz ---------- */
function vfd(texto) { $("#vfd").textContent = String(texto || "").toUpperCase(); }
function contador(n) { $("#contador").textContent = String(n).padStart(3, "0"); }
function alerta(texto, suave = false) {
  $("#alertaTexto").textContent = texto;
  $("#alerta").classList.toggle("suave", suave);
  $("#alerta").hidden = false;
}
function fecha(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  return d.toLocaleDateString("es-CO", { day: "2-digit", month: "short", year: "numeric" });
}
function haceCuanto(iso) {
  if (!iso) return "Nunca revisada";
  const d = new Date(iso);
  return "Revisada el " + d.toLocaleDateString("es-CO", { day: "2-digit", month: "short" }) +
    " a las " + d.toLocaleTimeString("es-CO", { hour: "2-digit", minute: "2-digit" });
}
function pantalla(id) {
  $("#pPerfiles").hidden = id !== "perfiles";
  $("#pPrincipal").hidden = id !== "principal";
  $("#cintaActual").hidden = id !== "principal";
}
function ocupado(v) {
  S.ocupado = v;
  document.body.classList.toggle("ocupado", v);
  $("#bDetener").disabled = !v;
  for (const b of ["#bRevisarTodo", "#bRevisarCurso", "#bGrabarSel", "#bConectar", "#bDesconectar", "#bOtraCinta", "#bGrabarNov", "#bCambiarCarpeta"]) {
    const n = $(b); if (n) n.disabled = v;
  }
  $("#bGrabarMaterias").disabled = v || !S.selCursos.size;
  if (!v) pedirSalida(false);
  if (!v) { aguja(0); $("#pletinaLinea").textContent = "EN ESPERA"; $("#pletinaDetalle").textContent = ""; actualizarSel(); }
}
function aguja(mbps) {
  const frac = Math.min(Math.max(mbps / 8, 0), 1);
  $("#aguja").setAttribute("transform", `rotate(${-62 + frac * 124} 60 60)`);
}

/* ---------- perfiles ---------- */
async function mostrarPerfiles(datos) {
  pantalla("perfiles");
  vfd("ELIGE TU CINTA");
  const lista = $("#listaPerfiles");
  lista.replaceChildren();
  for (const p of datos.perfiles) {
    const quitar = el("button", {
      class: "quitar", type: "button", text: S.borrar === p.id ? "¿Seguro? Clic otra vez" : "Quitar",
      onclick: async (e) => {
        e.stopPropagation();
        if (S.borrar !== p.id) { S.borrar = p.id; return mostrarPerfiles(datos); }
        S.borrar = null;
        mostrarPerfiles(await api().eliminar_perfil(p.id));
      },
    });
    lista.append(el("div", { class: "casete", role: "button", tabindex: "0",
        onclick: () => abrirPerfil(p.id),
        onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); abrirPerfil(p.id); } } },
      el("div", { class: "etiqueta-c" }, el("strong", { text: p.nombre }), el("span", { text: p.carpeta, title: p.carpeta })),
      el("div", { class: "ojos", "aria-hidden": "true" }, carreteSvg(), carreteSvg()),
      quitar));
  }
  $("#formPerfil").hidden = false;
}
function carreteSvg() {
  const ns = "http://www.w3.org/2000/svg";
  const s = document.createElementNS(ns, "svg"), u = document.createElementNS(ns, "use");
  u.setAttribute("href", "#carrete"); s.append(u); return s;
}
let carpetaElegida = null;
async function elegirCarpeta() {
  const r = await api().elegir_carpeta();
  if (r) { carpetaElegida = r; $("#fCarpeta").textContent = r; $("#fCarpeta").title = r; }
}
async function crearPerfil(e) {
  e.preventDefault();
  $("#fError").textContent = "";
  const r = await api().crear_perfil($("#fNombre").value, carpetaElegida);
  if (!r.ok) { $("#fError").textContent = r.error; return; }
  $("#fNombre").value = ""; carpetaElegida = null; $("#fCarpeta").textContent = "Sin elegir";
  abrirPerfil(r.perfil.id);
}
/* Vuelve a la pantalla de cintas. Si la app está trabajando pide un segundo clic, porque salir detiene el trabajo. */
let esperaSalida = null;
function pedirSalida(v) {
  clearTimeout(esperaSalida);
  esperaSalida = v ? setTimeout(() => pedirSalida(false), 5000) : null;
  $("#bInicioTexto").textContent = v ? "¿Detener y salir?" : "Regresar a inicio";
}
async function regresarInicio() {
  if (S.ocupado && !esperaSalida) { pedirSalida(true); return; }
  pedirSalida(false);
  S.enInicio = true;  // desde aquí se ignoran los avisos del motor que se está cerrando
  $("#bInicio").disabled = true;
  $("#ajustes").hidden = true;
  $("#bAjustes").setAttribute("aria-expanded", "false");
  vfd("VOLVIENDO AL INICIO…");
  try {
    const datos = await api().salir_perfil();
    S.perfil = null; S.cursos = []; S.curso = null; S.detalle = null; S.sesion = "?"; S.filtro = "en_curso";
    S.selCursos.clear(); S.selDetalle.clear();
    ocupado(false);
    contador(0);
    mostrarPerfiles(datos);
  } catch (e) {
    S.enInicio = false;
    alerta("No se pudo volver al inicio. Inténtalo otra vez.");
  } finally {
    $("#bInicio").disabled = false;
  }
}
async function abrirPerfil(id) {
  S.enInicio = false;
  // Se limpia antes de llamar: los avisos del motor pueden llegar antes de que vuelva la respuesta.
  $("#panelSesion").hidden = true;
  $("#alerta").hidden = true;
  $("#usuario").textContent = "";
  contador(0);
  const r = await api().abrir_perfil(id);
  if (!r.ok) { S.enInicio = true; alerta(r.error); return; }
  S.perfil = r.perfil; S.cursos = r.cursos || []; S.curso = null;
  $("#nombrePerfil").textContent = r.perfil.nombre;
  if (r.usuario && !$("#usuario").textContent) $("#usuario").textContent = r.usuario;
  $("#aCarpeta").textContent = r.perfil.carpeta; $("#aCarpeta").title = r.perfil.carpeta;
  $("#aVer").checked = !!r.perfil.ver_navegador;
  pantalla("principal");
  verLista();
}

/* ---------- lista de materias ---------- */
function avance(c) {
  let t = 0, d = 0;
  for (const s of Object.values(c.secciones)) { t += s.total; d += s.descargados; }
  return { t, d };
}
function leds(s) {
  const box = el("span", { class: "leds" });
  const on = s.total ? Math.round((s.descargados / s.total) * 8) : 0;
  for (let i = 0; i < 8; i++) box.append(el("i", { class: i < on ? (i >= 6 ? "on pico" : "on") : "" }));
  return box;
}
function verLista() {
  S.curso = null;
  $("#vDetalle").hidden = true;
  $("#vLista").hidden = false;
  pintarLista();
}
function pintarLista() {
  const cuenta = { en_curso: 0, por_cursar: 0, cursada: 0, sin_clasificar: 0 };
  for (const c of S.cursos) cuenta[c.estado] = (cuenta[c.estado] || 0) + 1;
  for (const [k, n] of Object.entries(cuenta)) {
    const b = $(`[data-n="${k}"]`); if (b) b.textContent = n;
  }
  $('[data-filtro="sin_clasificar"]').hidden = !cuenta.sin_clasificar;
  for (const b of $$("[data-filtro]")) b.setAttribute("aria-pressed", String(b.dataset.filtro === S.filtro));

  const cont = $("#listaCursos");
  cont.replaceChildren();
  const ids = new Set(S.cursos.map((c) => c.id));
  for (const id of [...S.selCursos]) if (!ids.has(id)) S.selCursos.delete(id);
  const lista = S.cursos.filter((c) => c.estado === S.filtro);
  $("#barraSel").hidden = !lista.length;
  pintarSelCursos(lista);
  if (!lista.length) {
    cont.append(el("p", { class: "vacio", text: S.cursos.length
      ? `No hay materias en «${ESTADOS[S.filtro]}».`
      : S.sesion === "ok"
        ? "No se encontraron materias en tu cuenta. Pulsa «Revisar en curso» para leer el campus otra vez."
        : "Todavía no hay materias. Cuando conectes tu cuenta aparecerán aquí." }));
    return;
  }
  const grupos = new Map();
  for (const c of lista) {
    const g = c.categoria || "Materias";
    if (!grupos.has(g)) grupos.set(g, []);
    grupos.get(g).push(c);
  }
  let i = 0;
  for (const [g, cursos] of grupos) {
    const sec = el("section", { class: "grupo" }, el("h2", { text: g }));
    cursos.forEach((c, n) => {
      const { t, d } = avance(c);
      const pend = Object.values(c.secciones).reduce((a, s) => a + s.pendientes, 0);
      const meta = [
        c.inicio ? [fecha(c.inicio), fecha(c.fin)].filter(Boolean).join(" – ") : "",
        c.revisado ? (t ? `${d} de ${t} piezas en archivo` : "Sin material encontrado") : "",
      ].filter(Boolean).join(" · ");
      const medidores = c.revisado
        ? el("div", { class: "medidores" }, SECC.map(([k, ab, nom]) => {
            const s = c.secciones[k];
            return el("span", { class: "med", title: `${nom}: ${s.descargados} de ${s.total}` },
              el("small", {}, el("span", { text: ab }), el("span", { text: `${s.descargados}/${s.total}` })), leds(s));
          }))
        : el("span", { class: "sin-revisar", text: "SIN REVISAR" });
      sec.append(el("div", { class: "fila-materia" },
        el("input", { type: "checkbox", checked: S.selCursos.has(c.id), "aria-label": `Marcar ${c.nombre}`,
          onchange: (e) => { e.target.checked ? S.selCursos.add(c.id) : S.selCursos.delete(c.id); pintarSelCursos(lista); } }),
        el("button", { class: "materia", style: `--i:${i++}`, onclick: () => abrirCurso(c.id) },
          el("span", { class: "num", text: String(n + 1).padStart(2, "0") }),
          el("span", {},
            el("span", { class: "nom" }, c.nombre, pend ? el("span", { class: "chip-nuevo", text: `${pend} POR GRABAR` }) : null),
            el("span", { class: "meta", style: "display:block", text: meta })),
          medidores)));
    });
    cont.append(sec);
  }
}

function pintarSelCursos(lista) {
  const n = S.selCursos.size;
  const aqui = lista.filter((c) => S.selCursos.has(c.id)).length;
  $("#selTodas").checked = !!lista.length && aqui === lista.length;
  $("#selTodas").indeterminate = aqui > 0 && aqui < lista.length;
  $("#nSelCursos").textContent = n;
  $("#bGrabarMaterias").disabled = S.ocupado || !n;
  const otras = n - aqui;
  $("#selCuenta").textContent = !n ? "Marca materias para revisarlas y grabar todo su material."
    : `${n} ${n === 1 ? "materia marcada" : "materias marcadas"}${otras ? ` (${otras} en otras secciones)` : ""}. Antes de grabar verás la lista para confirmar.`;
}
function grabarMaterias() {
  const ids = [...S.selCursos];
  if (!ids.length) return;
  S.selCursos.clear();
  pintarLista();
  api().revisar(ids);
}

/* ---------- detalle ---------- */
async function abrirCurso(id) {
  S.curso = id;
  S.selDetalle.clear();
  const d = await api().curso(id);
  if (!d) return;
  S.detalle = d;
  for (const s of d.secciones) for (const it of s.items)
    if (it.estado === "pendiente" || it.estado === "actualizado") S.selDetalle.add(it.key);
  $("#vLista").hidden = true;
  $("#vDetalle").hidden = false;
  pintarDetalle();
  $("#bVolver").focus();
}
async function refrescarDetalle() {
  if (!S.curso) return;
  const d = await api().curso(S.curso);
  if (!d) return;
  S.detalle = d;
  const vigentes = new Set();
  for (const s of d.secciones) for (const it of s.items)
    if (it.estado === "pendiente" || it.estado === "actualizado") vigentes.add(it.key);
  for (const k of [...S.selDetalle]) if (!vigentes.has(k)) S.selDetalle.delete(k);
  pintarDetalle();
}
function pintarDetalle() {
  const d = S.detalle;
  $("#dCategoria").textContent = (d.categoria || "").toUpperCase();
  $("#dNombre").textContent = d.nombre;
  $("#dRevisado").textContent = haceCuanto(d.revisado);
  const lados = { A: $("#dLadoA"), B: $("#dLadoB") };
  lados.A.replaceChildren(); lados.B.replaceChildren();
  for (const s of d.secciones) {
    const cu = d.cuentas[s.clave];
    const caja = lados[s.lado];
    const esVideo = s.clave === "audiovisuales" || s.clave === "clases";
    const hayGrabados = s.items.some((it) => it.estado === "descargado" || it.estado === "actualizado");
    caja.append(el("p", { class: "seccion-t" }, el("span", { text: s.nombre }),
      esVideo && hayGrabados ? el("button", { class: "ver reproducir", text: "▶ REPRODUCIR LISTA",
        onclick: () => abrirLista(d.id, s.clave) }) : null,
      el("span", { text: `${cu.descargados}/${cu.total}` })));
    if (!s.items.length) {
      caja.append(el("p", { class: "vacio-sec", text: d.revisado ? "Nada en esta sección." : "Revisa la materia para ver su contenido." }));
      continue;
    }
    const ol = el("ol", { class: "pistas" });
    s.items.forEach((it, n) => {
      const marcable = it.estado === "pendiente" || it.estado === "actualizado";
      const id = "p_" + s.clave + "_" + n;
      const chk = marcable ? el("input", { type: "checkbox", id, checked: S.selDetalle.has(it.key),
        onchange: (e) => { e.target.checked ? S.selDetalle.add(it.key) : S.selDetalle.delete(it.key); actualizarSel(); } }) : el("span");
      ol.append(el("li", { class: "pista" },
        chk,
        el("span", { class: "n", text: String(n + 1).padStart(2, "0") }),
        el("label", { class: "t", for: marcable ? id : null }, it.titulo,
          it.reproducido ? el("span", { class: "visto", text: " ✓", title: "Ya lo viste" }) : null),
        el("span", { class: "tag " + it.estado + (it.fallos && it.estado !== "descargado" ? " fallo" : ""),
          text: it.fallos && it.estado !== "descargado" ? `FALLÓ ${it.fallos}×` : (TAGS[it.estado] || it.estado),
          title: it.fallos && it.estado !== "descargado"
            ? (it.fallos < 5 ? "Se reintenta sola en la próxima revisión automática" : "Ya no se reintenta sola: grábala a mano") : null }),
        it.estado === "descargado" || it.estado === "actualizado"
          ? el("button", { class: "ver", text: esVideo ? "▶ VER" : "ABRIR", "aria-label": `Abrir ${it.titulo}`,
              onclick: () => esVideo ? abrirLista(d.id, s.clave, it.key) : verPieza(d.id, it.key) })
          : marcable ? el("button", { class: "ver", text: "● GRABAR", "aria-label": `Grabar solo ${it.titulo}`,
              title: "Graba solo esta pieza. Si la app está trabajando, espera su turno.",
              onclick: (e) => { e.currentTarget.textContent = "EN COLA"; e.currentTarget.disabled = true;
                grabar(new Set([d.id + "|" + it.key])); } })
          : el("span")));
    });
    caja.append(ol);
  }
  actualizarSel();
}
function actualizarSel() {
  $("#nSel").textContent = S.selDetalle.size;
  $("#bGrabarSel").disabled = S.ocupado || !S.selDetalle.size;
  $("#mN").textContent = S.selModal.size;
  $("#bGrabarNov").disabled = S.ocupado || !S.selModal.size;
}

/* ---------- novedades ---------- */
function mostrarNovedades(items, automatico) {
  S.novedades = items;
  S.selModal = new Set(items.map((x) => x.cid + "|" + x.key));
  const recientes = items.filter((x) => x.nuevo || x.estado === "actualizado").length;
  contador(recientes);
  if (!items.length) {
    vfd(automatico ? "TODO AL DÍA" : "SIN MATERIAL NUEVO");
    if (!automatico) alerta("No hay material nuevo en lo que revisaste.", true);
    return;
  }
  // Al abrir la app solo interrumpe si apareció algo; lo pendiente de antes espera en cada materia.
  if (automatico && !recientes) { vfd(`${items.length} POR GRABAR`); return; }
  const nuevos = items.filter((x) => x.nuevo).length;
  const act = items.filter((x) => x.estado === "actualizado").length;
  $("#mTitulo").textContent = `${items.length} ${items.length === 1 ? "pieza" : "piezas"} por grabar`;
  $("#mNota").textContent = [
    nuevos ? `${nuevos} ${nuevos === 1 ? "nueva" : "nuevas"} desde la última revisión` : "",
    act ? `${act} ${act === 1 ? "actualizada" : "actualizadas"} por UNIR (se reemplaza${act === 1 ? "" : "n"})` : "",
    "Los videos pesan; desmarca lo que no quieras ahora.",
  ].filter(Boolean).join(" · ");
  const lista = $("#mLista");
  lista.replaceChildren();
  let curso = null, sec = null;
  for (const it of items) {
    if (it.curso !== curso) {
      curso = it.curso; sec = null;
      const n = items.filter((x) => x.curso === curso).length;
      lista.append(el("h3", { text: `${curso} · ${n} ${n === 1 ? "pieza" : "piezas"}` }));
    }
    if (it.seccion !== sec) {
      sec = it.seccion;
      lista.append(el("h4", { text: (SECC.find((s) => s[0] === sec) || [, , sec])[2] }));
    }
    const k = it.cid + "|" + it.key;
    lista.append(el("label", { class: "m-item" },
      el("input", { type: "checkbox", checked: true,
        onchange: (e) => { e.target.checked ? S.selModal.add(k) : S.selModal.delete(k); $("#mTodo").checked = S.selModal.size === items.length; actualizarSel(); } }),
      el("span", { text: it.titulo }),
      it.estado === "actualizado" ? el("span", { class: "tag actualizado", text: "ACTUALIZADO" })
        : it.nuevo ? el("span", { class: "tag nuevo", text: "NUEVO" }) : el("span")));
  }
  $("#mTodo").checked = true;
  actualizarSel();
  $("#modal").hidden = false;
  $("#bGrabarNov").focus();
  vfd(`${items.length} PIEZAS POR GRABAR`);
}
function cerrarModal() { $("#modal").hidden = true; }
function grabar(claves) {
  const pedidos = [...claves].map((k) => { const i = k.indexOf("|"); return { cid: k.slice(0, i), key: k.slice(i + 1) }; });
  if (!pedidos.length) return;
  api().descargar(pedidos);
}

/* ---------- visor y reproductor ---------- */
async function verPieza(cid, key) {
  const r = await api().ver(cid, key);
  if (!r.ok) { alerta(r.error); return; }
  if (r.externo) return;  // se abrió con su programa de Windows
  abrirVisor({ cid, titulo: r.pieza.titulo, piezas: [r.pieza], sola: true }, 0);
}
async function abrirLista(cid, seccion, key) {
  const r = await api().lista(cid, seccion);
  if (!r.ok) { alerta(r.error); return; }
  const i = Math.max(0, r.piezas.findIndex((p) => p.key === key));
  abrirVisor({ cid, titulo: r.titulo, piezas: r.piezas, sola: false }, i);
}
function abrirVisor(v, i) {
  S.visor = { ...v, i: -1, ultimo: 0 };
  $("#visorEtq").textContent = v.sola ? "VISOR" : `REPRODUCTOR · ${v.titulo}`.toUpperCase();
  $(".visor-cuerpo").classList.toggle("sola", v.sola);
  const ol = $("#visorLista");
  ol.replaceChildren(...v.piezas.map((p, n) => el("li", {},
    el("button", { onclick: () => ponerPieza(n) },
      el("span", { class: "n", text: String(n + 1).padStart(2, "0") }),
      el("span", { text: p.titulo }),
      el("span", { class: "marca", text: p.visto ? "VISTO" : "" })))));
  $("#vVisor").hidden = false;
  ponerPieza(i);
}
function guardarAvance(final) {
  const v = S.visor; if (!v || v.i < 0) return;
  const vid = $("#visorPantalla video"); if (!vid || !vid.duration) return;
  const p = v.piezas[v.i];
  const pos = final ? vid.duration : vid.currentTime;
  p.pos = final ? 0 : pos;
  if (final || pos >= vid.duration * 0.9) {
    p.visto = true;
    const m = $$("#visorLista .marca")[v.i]; if (m) m.textContent = "VISTO";
  }
  api().progreso(v.cid, p.key, pos, vid.duration);
}
function ponerPieza(i) {
  const v = S.visor;
  if (!v || i < 0 || i >= v.piezas.length) return;
  guardarAvance(false);
  v.i = i;
  const p = v.piezas[i];
  $("#visorTitulo").textContent = p.titulo;
  $$("#visorLista button").forEach((b, n) => b.setAttribute("aria-current", String(n === i)));
  const b = $$("#visorLista button")[i]; if (b) b.scrollIntoView({ block: "nearest" });
  $("#bVisorAnt").disabled = i === 0;
  $("#bVisorSig").disabled = i === v.piezas.length - 1;
  $("#bVisorAnt").hidden = $("#bVisorSig").hidden = v.sola;
  const pant = $("#visorPantalla");
  if (p.tipo === "pdf") {
    pant.replaceChildren(el("iframe", { src: p.url, title: p.titulo }));
    return;
  }
  const vid = el("video", { src: p.url, controls: true, autoplay: true, preload: "metadata" });
  vid.addEventListener("loadedmetadata", () => {
    if (p.pos > 5 && p.pos < vid.duration - 10) vid.currentTime = p.pos;
  });
  vid.addEventListener("timeupdate", () => {
    if (Date.now() - v.ultimo > 15000) { v.ultimo = Date.now(); guardarAvance(false); }
  });
  vid.addEventListener("pause", () => guardarAvance(false));
  vid.addEventListener("ended", () => { guardarAvance(true); if (v.i < v.piezas.length - 1) ponerPieza(v.i + 1); });
  vid.addEventListener("error", () => {
    pant.replaceChildren(el("p", { class: "vacio", text: "No se pudo reproducir este archivo. Si lo moviste o borraste, revisa la materia para grabarlo otra vez." }));
  });
  pant.replaceChildren(vid);
}
function cerrarVisor() {
  guardarAvance(false);
  $("#visorPantalla").replaceChildren();
  $("#vVisor").hidden = true;
  S.visor = null;
  refrescarDetalle();
}

/* ---------- versión nueva y manual ---------- */
let versionVista = null;
async function buscarVersion(manual) {
  const r = await api().buscar_actualizacion();
  $("#aVersion").textContent = r.version || "";
  if (r.hay) {
    if (manual || versionVista !== r.nueva) mostrarVersion(r);
    $("#aVersionEstado").textContent = `Disponible la ${r.nueva}.`;
  } else if (manual) {
    $("#aVersionEstado").textContent = r.motivo === "sin_conexion" ? "No se pudo consultar GitHub. Revisa tu conexión."
      : r.motivo === "desarrollo" ? "Las actualizaciones solo funcionan en la app instalada." : "Tienes la última versión.";
  }
}
function mostrarVersion(r) {
  versionVista = r.nueva;
  $("#vTitulo").textContent = `ATLAS·MÁSTER ${r.nueva}`;
  $("#vNota").textContent = `Tienes la ${r.version}. La descarga pesa ${r.mb} MB. Al actualizar, la app se cierra y vuelve a abrirse con tus cintas y tu material intactos.`;
  $("#vNotas").textContent = r.notas || "";
  $("#vEstado").textContent = ""; $("#vEstado").classList.remove("mal");
  $("#bActualizar").disabled = false; $("#bVersionLuego").disabled = false;
  $("#vVersion").hidden = false;
  $("#bActualizar").focus();
}
async function actualizar() {
  const r = await api().actualizar();
  if (!r.ok) { $("#vEstado").textContent = r.error; $("#vEstado").classList.add("mal"); return; }
  $("#bActualizar").disabled = true; $("#bVersionLuego").disabled = true;
  $("#vEstado").textContent = "Descargando…";
}
function abrirManual() {
  const f = $("#fManual");
  if (!f.getAttribute("src")) f.setAttribute("src", "manual.html");
  $("#vManual").hidden = false;
  $("#bCerrarManual").focus();
}

/* ---------- eventos que manda Python ---------- */
const recibir = {
  actualizacion: (e) => {
    const est = $("#vEstado");
    est.classList.toggle("mal", e.fase === "error");
    if (e.fase === "progreso") est.textContent = e.total ? `Descargando ${e.mb.toFixed(1)} de ${e.total.toFixed(1)} MB` : `Descargando ${e.mb.toFixed(1)} MB`;
    else if (e.fase === "instalando") est.textContent = "Instalando. La app se cerrará y volverá a abrirse en unos segundos.";
    else if (e.fase === "error") { est.textContent = e.mensaje; $("#bActualizar").disabled = false; $("#bVersionLuego").disabled = false; }
  },
  ocupado: (e) => ocupado(e.valor),
  estado: (e) => vfd(e.texto),
  aviso: (e) => { alerta(e.mensaje, true); },
  error: (e) => { alerta(e.mensaje); vfd("ERROR"); },
  sesion: (e) => {
    S.sesion = e.estado;
    const panel = $("#panelSesion");
    if (e.estado === "ok") {
      panel.hidden = true;
      $("#usuario").textContent = e.usuario || "";
      vfd("CONECTADO");
    } else {
      panel.hidden = false;
      $("#sesionTexto").textContent = e.mensaje ||
        "Se abrirá una ventana de Microsoft Edge. Inicia sesión allí con tu correo de UNIR. ATLAS·MÁSTER no ve ni guarda tu contraseña.";
      $("#bConectar").hidden = e.estado === "esperando";
      vfd(e.estado === "esperando" ? "ESPERANDO INICIO DE SESIÓN" : "SIN CONEXIÓN");
    }
  },
  cursos: (e) => {
    S.cursos = e.cursos;
    if (S.curso) refrescarDetalle(); else pintarLista();
  },
  revision: (e) => {
    vfd(`REVISANDO ${e.paso}/${e.total}`);
    $("#pletinaLinea").textContent = `REVISANDO ${e.paso} DE ${e.total}`;
    $("#pletinaDetalle").textContent = e.nombre;
  },
  novedades: (e) => mostrarNovedades(e.items, e.automatico),
  descarga: (e) => {
    if (e.fase === "inicio") {
      $("#pletinaLinea").textContent = `GRABANDO ${e.i} DE ${e.n}`;
      $("#pletinaDetalle").textContent = e.titulo;
      vfd(`GRABANDO ${e.i}/${e.n}`);
      aguja(0);
    } else if (e.fase === "progreso") {
      $("#pletinaLinea").textContent = `GRABANDO · ${e.mb.toFixed(1)} MB · ${e.vel.toFixed(1)} MB/S`;
      aguja(e.vel);
    } else if (e.fase === "error") {
      alerta(`No se pudo grabar «${e.titulo}»${e.mensaje ? ": " + e.mensaje : ""}`);
    }
  },
  descarga_fin: (e) => {
    vfd(`GRABADAS ${e.ok} DE ${e.n}`);
    contador(0);
    if (e.fallas && e.fallas.length) alerta(`Quedaron ${e.fallas.length} sin grabar. Puedes intentarlo otra vez desde la materia.`);
    else if (e.n) alerta(`Listo: ${e.ok} ${e.ok === 1 ? "pieza grabada" : "piezas grabadas"} en tu carpeta.`, true);
    refrescarDetalle();
  },
};
window.atlas = { recibir: (e) => {
  const f = recibir[e && e.tipo];
  if (f && (!S.enInicio || e.tipo === "actualizacion")) f(e);
} };

/* ---------- arranque ---------- */
function conectarBotones() {
  $("#bElegir").addEventListener("click", elegirCarpeta);
  $("#formPerfil").addEventListener("submit", crearPerfil);
  for (const b of $$("[data-filtro]")) b.addEventListener("click", () => { S.filtro = b.dataset.filtro; verLista(); });
  $("#bRevisarTodo").addEventListener("click", () => api().revisar_en_curso());
  $("#bCarpeta").addEventListener("click", () => api().abrir_carpeta(null));
  $("#bAjustes").addEventListener("click", () => {
    const a = $("#ajustes"); a.hidden = !a.hidden; $("#bAjustes").setAttribute("aria-expanded", String(!a.hidden));
  });
  $("#bCerrarAlerta").addEventListener("click", () => { $("#alerta").hidden = true; });
  $("#bConectar").addEventListener("click", () => api().conectar());
  $("#bVolver").addEventListener("click", verLista);
  $("#bRevisarCurso").addEventListener("click", () => api().revisar([S.curso]));
  $("#bGrabarSel").addEventListener("click", () => grabar(new Set([...S.selDetalle].map((k) => S.curso + "|" + k))));
  $("#bCarpetaCurso").addEventListener("click", () => api().abrir_carpeta(S.curso));
  $("#bDetener").addEventListener("click", () => { api().detener(); vfd("DETENIENDO…"); });
  $("#bGrabarMaterias").addEventListener("click", grabarMaterias);
  $("#selTodas").addEventListener("change", (e) => {
    for (const c of S.cursos.filter((c) => c.estado === S.filtro)) e.target.checked ? S.selCursos.add(c.id) : S.selCursos.delete(c.id);
    pintarLista();
  });
  $("#bCerrarVisor").addEventListener("click", cerrarVisor);
  $("#bVisorAnt").addEventListener("click", () => ponerPieza(S.visor.i - 1));
  $("#bVisorSig").addEventListener("click", () => ponerPieza(S.visor.i + 1));
  $("#bAhoraNo").addEventListener("click", cerrarModal);
  $("#bGrabarNov").addEventListener("click", () => { cerrarModal(); grabar(S.selModal); });
  $("#mTodo").addEventListener("change", (e) => {
    S.selModal = e.target.checked ? new Set(S.novedades.map((x) => x.cid + "|" + x.key)) : new Set();
    for (const c of $$("#mLista input")) c.checked = e.target.checked;
    actualizarSel();
  });
  $("#bCambiarCarpeta").addEventListener("click", async () => {
    const r = await api().cambiar_carpeta();
    if (!r) return;
    if (!r.ok) { alerta(r.error); return; }
    $("#aCarpeta").textContent = r.carpeta; $("#aCarpeta").title = r.carpeta; S.perfil.carpeta = r.carpeta;
  });
  $("#aVer").addEventListener("change", (e) => api().ver_navegador(e.target.checked));
  $("#bDesconectar").addEventListener("click", () => api().desconectar());
  $("#bOtraCinta").addEventListener("click", regresarInicio);
  $("#bInicio").addEventListener("click", regresarInicio);
  for (const b of $$("[data-manual]")) b.addEventListener("click", abrirManual);
  $("#bCerrarManual").addEventListener("click", () => { $("#vManual").hidden = true; });
  $("#bActualizar").addEventListener("click", actualizar);
  $("#bVersionLuego").addEventListener("click", () => { $("#vVersion").hidden = true; });
  $("#bVerPagina").addEventListener("click", () => api().pagina_version());
  $("#bBuscarVersion").addEventListener("click", () => { $("#aVersionEstado").textContent = "Consultando…"; buscarVersion(true); });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!$("#vVisor").hidden) cerrarVisor();
    else if (!$("#vManual").hidden) $("#vManual").hidden = true;
    else if (!$("#vVersion").hidden) { if (!$("#bVersionLuego").disabled) $("#vVersion").hidden = true; }
    else if (!$("#modal").hidden) cerrarModal();
    else if (!$("#ajustes").hidden) $("#ajustes").hidden = true;
  });
}

async function arrancar() {
  conectarBotones();
  const datos = await api().inicio();
  $("#aVersion").textContent = datos.version || "";
  setTimeout(() => buscarVersion(false).catch(() => {}), 1500);
  // Con una sola cinta entra directo; con varias, pregunta quién la usa.
  if (datos.perfiles.length === 1) abrirPerfil(datos.perfiles[0].id);
  else mostrarPerfiles(datos);
}

if (window.pywebview && window.pywebview.api) arrancar();
else window.addEventListener("pywebviewready", arrancar, { once: true });
