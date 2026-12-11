// Espacio de trabajo: cada herramienta vive en el panel lateral o en una ventana flotante.
// Por defecto se acopla y el contenido se reacomoda; si se desprende, busca un hueco libre.
import {$, button, h, icon, prefs} from "./core.js";

const defs = new Map(), live = new Map();
let docked = null, top = 60, quiet = false;
const wide = () => innerWidth > 980;
const MIN_W = 280, MIN_H = 180, GAP = 10;

export const define = (id, def) => defs.set(id, def);

// ---------- abrir y cerrar ----------
export function openTool(id) {
  const t = live.get(id);
  if (t) { if (t.el) { t.el.hidden = false; raise(t); t.el.focus({preventScroll: true}); } return t; }
  const def = defs.get(id);
  if (!def) return null;
  const next = {id, def, body: h("div", {class: "tool-body"}), el: null, clean: null};
  live.set(id, next);
  const spot = prefs.get("flota:" + id, null);
  spot && wide() ? float(next, spot) : dock(next);
  next.clean = def.build(next.body, {close: () => closeTool(id)}) || null;
  return next;
}
export function closeTool(id) {
  const t = live.get(id);
  if (!t) return;
  t.clean?.(); t.el?.remove(); t.body.remove(); live.delete(id);
  if (docked === t) { docked = null; $("tool-panel").hidden = true; }
  sync();
  if (defs.get(id)?.once) defs.delete(id);
}
export function toggleTool(id) {
  const t = live.get(id);
  if (!t) return openTool(id);
  if (docked === t) return closeTool(id);
  if (t.el.hidden || Number(t.el.style.zIndex) !== top) return openTool(id);
  minimize(t);
}

// ---------- panel lateral ----------
function dock(t) {
  if (docked && docked !== t) closeTool(docked.id);
  if (t.el) { t.el.remove(); t.el = null; }
  prefs.set("flota:" + t.id, null);
  docked = t;
  const p = $("tool-panel");
  p.setAttribute("aria-label", t.def.title);
  p.replaceChildren(h("header", {class: "tool-head"}, icon(t.def.icon, 18), h("h2", null, t.def.title),
    button(icon("pop", 16), "win-btn desk", () => float(t), {"aria-label": "Desprender en una ventana", "data-tip": "Desprender"}),
    button(icon("close", 16), "win-btn", () => closeTool(t.id), {"aria-label": "Cerrar " + t.def.title, "data-tip": "Cerrar"})), t.body);
  p.hidden = false;
  refit();
  sync();
}

// ---------- ventanas ----------
function bounds() {
  const m = $("main").getBoundingClientRect();
  return {l: m.left + GAP, t: Math.max(m.top, 0) + GAP, r: Math.min(m.right, innerWidth) - GAP, b: Math.min(m.bottom, innerHeight) - GAP};
}
const floats = () => [...live.values()].filter(t => t.el);
const shown = () => floats().filter(t => !t.el.hidden);
function put(t, x, y, w, hgt) {
  const b = bounds(), W = Math.max(MIN_W, Math.min(w, b.r - b.l)), H = Math.max(MIN_H, Math.min(hgt, b.b - b.t));
  t.at = {w: W, h: H, x: Math.max(b.l, Math.min(x, b.r - W)), y: Math.max(b.t, Math.min(y, b.b - H))};
  Object.assign(t.el.style, {left: t.at.x + "px", top: t.at.y + "px", width: W + "px", height: H + "px"});
}
// Primer hueco donde la ventana no tape a otra; si no lo hay, el que menos tapa.
function freeSpot(w, hgt, self) {
  const b = bounds(), others = shown().filter(t => t !== self && t.at).map(t => t.at);
  let best = {x: b.r - w, y: b.t}, least = Infinity;
  for (let y = b.t; y <= Math.max(b.t, b.b - hgt); y += 20) for (let x = b.r - w; x >= b.l; x -= 20) {
    const over = others.reduce((a, o) => a + Math.max(0, Math.min(x + w, o.x + o.w) - Math.max(x, o.x)) * Math.max(0, Math.min(y + hgt, o.y + o.h) - Math.max(y, o.y)), 0);
    if (over < least) { least = over; best = {x, y}; if (!over) return best; }
  }
  return best;
}
const clash = (a, b) => Math.min(a.x + a.w, b.x + b.w) > Math.max(a.x, b.x) && Math.min(a.y + a.h, b.y + b.h) > Math.max(a.y, b.y);
// Si dos ventanas se tapan, se reparten el espacio.
function tidy() { const l = shown(); if (l.some((t, i) => l.slice(i + 1).some(o => clash(t.at, o.at)))) tile(); }
// El panel lateral achica el área de trabajo: las ventanas se corren para no taparlo.
function refit() { const old = shown(), was = old.map(t => ({...t.at})); for (const t of old) put(t, t.at.x, t.at.y, t.at.w, t.at.h); if (old.some((t, i) => old.slice(i + 1).some((o, j) => clash(t.at, o.at) && !clash(was[i], was[i + 1 + j])))) tile(); }
function float(t, spot) {
  if (docked === t) { docked = null; $("tool-panel").hidden = true; }
  const head = h("header", {class: "tool-head", tabindex: 0, role: "group", "aria-label": `Mover ${t.def.title}. Usa las flechas.`}, icon(t.def.icon, 17), h("h2", null, t.def.title),
    button(icon("dock", 16), "win-btn", () => dock(t), {"aria-label": "Acoplar al panel lateral", "data-tip": "Acoplar"}),
    button(icon("min", 16), "win-btn", () => minimize(t), {"aria-label": "Minimizar", "data-tip": "Minimizar"}),
    button(icon("close", 16), "win-btn", () => closeTool(t.id), {"aria-label": "Cerrar " + t.def.title, "data-tip": "Cerrar"}));
  const grips = ["e", "s", "se"].map(k => h("span", {class: "grip " + k, "aria-hidden": "true", onpointerdown: e => resize(e, t, k)}));
  t.el = h("section", {class: "win", role: "dialog", "aria-label": t.def.title, tabindex: -1}, head, t.body, grips);
  $("windows").append(t.el);
  const w = spot?.w || t.def.w || 360, hgt = spot?.h || t.def.h || 420, p = spot && Number.isFinite(spot.x) ? spot : freeSpot(w, hgt, t);
  put(t, p.x, p.y, w, hgt);
  if (!spot || !Number.isFinite(spot.x)) queueMicrotask(tidy);
  head.addEventListener("pointerdown", e => drag(e, t));
  head.addEventListener("dblclick", e => { if (!e.target.closest("button")) maximize(t); });
  head.addEventListener("keydown", e => {
    const d = {ArrowLeft: [-20, 0], ArrowRight: [20, 0], ArrowUp: [0, -20], ArrowDown: [0, 20]}[e.key];
    if (d && e.target === head) { e.preventDefault(); e.stopPropagation(); put(t, t.at.x + d[0], t.at.y + d[1], t.at.w, t.at.h); save(t); }
  });
  t.el.addEventListener("pointerdown", () => raise(t));
  t.el.addEventListener("focusin", () => raise(t));
  t.el.addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); closeTool(t.id); } });
  t.el.hidden = Boolean(spot?.min);
  raise(t); save(t);
}
function raise(t) {
  if (Number(t.el.style.zIndex) !== top || top === 60) t.el.style.zIndex = ++top;
  for (const x of floats()) x.el.classList.toggle("front", x === t);
  sync();
}
function minimize(t) { t.el.hidden = true; save(t); sync(); }
function maximize(t) {
  const b = bounds(), full = t.at.w >= b.r - b.l - 4;
  if (full && t.before) put(t, t.before.x, t.before.y, t.before.w, t.before.h);
  else { t.before = {...t.at}; put(t, b.l, b.t, b.r - b.l, b.b - b.t); }
  save(t);
}
const save = t => { if (t.el && !t.def.once) prefs.set("flota:" + t.id, {...t.at, min: t.el.hidden}); sync(); };

// ---------- arrastrar, imantar y cambiar tamaño ----------
function zone(x, y) {
  const b = bounds(), w = b.r - b.l, hh = b.b - b.t, left = x < b.l + 26, right = x > b.r - 26, up = y < b.t + 8, low = y > b.b - 26, g = GAP / 2;
  if (left || right) { const X = left ? b.l : b.l + w / 2 + g, W = w / 2 - g; return up ? [X, b.t, W, hh / 2 - g] : low ? [X, b.t + hh / 2 + g, W, hh / 2 - g] : [X, b.t, W, hh]; }
  return up ? [b.l, b.t, w, hh] : null;
}
function magnet(t, x, y) {  // se alinea con los bordes de otras ventanas
  for (const o of shown()) {
    if (o === t) continue;
    const a = o.at;
    for (const v of [a.x, a.x + a.w + GAP, a.x - t.at.w - GAP]) if (Math.abs(v - x) < 12) x = v;
    for (const v of [a.y, a.y + a.h + GAP, a.y - t.at.h - GAP]) if (Math.abs(v - y) < 12) y = v;
  }
  return [x, y];
}
function drag(e, t) {
  if (e.target.closest("button") || e.button) return;
  const head = e.currentTarget, dx = e.clientX - t.at.x, dy = e.clientY - t.at.y, ghost = $("snap");
  let target = null, moved = false;
  head.setPointerCapture(e.pointerId);
  const move = m => {
    if (!moved && Math.hypot(m.clientX - e.clientX, m.clientY - e.clientY) < 4) return;
    moved = true; t.el.classList.add("moving");
    const [x, y] = magnet(t, m.clientX - dx, m.clientY - dy);
    put(t, x, y, t.at.w, t.at.h);
    target = zone(m.clientX, m.clientY);
    ghost.hidden = !target;
    if (target) Object.assign(ghost.style, {left: target[0] + "px", top: target[1] + "px", width: target[2] + "px", height: target[3] + "px"});
  };
  const end = () => {
    head.removeEventListener("pointermove", move); head.removeEventListener("pointerup", end); head.removeEventListener("pointercancel", end);
    t.el.classList.remove("moving"); ghost.hidden = true;
    if (target) { t.before = {...t.at}; put(t, ...target); }
    if (moved) save(t);
  };
  head.addEventListener("pointermove", move); head.addEventListener("pointerup", end); head.addEventListener("pointercancel", end);
}
function resize(e, t, k) {
  e.preventDefault(); e.stopPropagation(); raise(t);
  const grip = e.currentTarget, a = {...t.at}, b = bounds();
  grip.setPointerCapture(e.pointerId);
  const move = m => put(t, a.x, a.y, k.includes("e") ? Math.min(a.w + m.clientX - e.clientX, b.r - a.x) : a.w, k.includes("s") ? Math.min(a.h + m.clientY - e.clientY, b.b - a.y) : a.h);
  const end = () => { grip.removeEventListener("pointermove", move); grip.removeEventListener("pointerup", end); save(t); };
  grip.addEventListener("pointermove", move); grip.addEventListener("pointerup", end);
}

// ---------- ordenar ----------
export function tile() {
  const list = floats();
  if (!list.length) return;
  const b = bounds(), n = list.length, cols = n <= Math.floor((b.r - b.l) / 360) ? n : n <= 4 ? 2 : 3, rows = Math.ceil(n / cols), H = (b.b - b.t - GAP * (rows - 1)) / rows;
  list.forEach((t, i) => {
    const row = Math.floor(i / cols), inRow = row === rows - 1 ? n - row * cols : cols, W = (b.r - b.l - GAP * (inRow - 1)) / inRow;
    t.el.hidden = false; put(t, b.l + (i % cols) * (W + GAP), b.t + row * (H + GAP), W, H); save(t);
  });
}
export function closeAll() { for (const t of floats()) { prefs.set("flota:" + t.id, null); closeTool(t.id); } }

// ---------- barra de herramientas y tareas ----------
export function toolbar(box, ids) {
  box.replaceChildren(...ids.map(id => button(icon(defs.get(id).icon, 20), "tool-btn", () => toggleTool(id), {"data-tool": id, "data-tip": defs.get(id).title, "aria-label": defs.get(id).title, "aria-pressed": "false"})));
}
function sync() {
  if (quiet) return;
  for (const b of document.querySelectorAll("[data-tool]")) b.setAttribute("aria-pressed", String(live.has(b.dataset.tool)));
  const list = floats();
  $("tasks").replaceChildren(...list.map(t => button([icon(t.def.icon, 13), t.def.title], "task" + (t.el.hidden ? "" : " on"), () => { if (t.el.hidden) { t.el.hidden = false; raise(t); save(t); } else if (Number(t.el.style.zIndex) === top) minimize(t); else raise(t); }, {"aria-pressed": String(!t.el.hidden)})),
    ...(list.length > 1 ? [button([icon("grid", 13), "Ordenar"], "task act", tile), button("Cerrar todas", "task act", closeAll)] : []));
  prefs.set("abiertas", {dock: docked && !docked.def.once ? docked.id : null, flota: list.filter(t => !t.def.once).map(t => t.id)});
}
export function restore() {
  const old = prefs.get("abiertas", null);
  if (!old || !wide()) return;
  quiet = true;
  for (const id of old.flota || []) if (defs.has(id)) openTool(id);
  if (old.dock && defs.has(old.dock)) openTool(old.dock);
  quiet = false; sync();
}
let timer;
addEventListener("resize", () => { clearTimeout(timer); timer = setTimeout(() => { for (const t of floats()) wide() ? put(t, t.at.x, t.at.y, t.at.w, t.at.h) : dock(t); }, 120); });

// ---------- cuadro de diálogo ----------
// Para decisiones que no deben perderse de vista, como revisar una orden.
export function modal(title, build) {
  const body = h("div", {class: "modal-body"}), dlg = h("dialog", {class: "modal", "aria-label": title},
    h("header", null, h("h2", null, title), button(icon("close", 16), "win-btn", () => dlg.close(), {"aria-label": "Cerrar"})), body);
  dlg.addEventListener("close", () => dlg.remove());
  dlg.addEventListener("click", e => { if (e.target === dlg) dlg.close(); });
  document.body.append(dlg);
  build(body, {close: () => dlg.close()});
  dlg.showModal();
}
