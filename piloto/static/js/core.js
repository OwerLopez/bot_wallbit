// Base común: elementos, formatos, red, preferencias y precios en vivo.
const meta = name => document.querySelector(`meta[name="${name}"]`)?.content || "";
export const EDITION = meta("edicion");
export const WEB = EDITION === "web";
export const $ = id => document.getElementById(id);

// ---------- elementos ----------
const NS = "http://www.w3.org/2000/svg";
function fill(node, props, kids) {
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") node.setAttribute("class", v);
    else if (k === "style") for (const [p, x] of Object.entries(v)) node.style.setProperty(p, x);
    else if (k === "data") Object.assign(node.dataset, v);
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "value" || k === "checked" || k === "disabled" || k === "hidden") node[k] = v;
    else node.setAttribute(k, v === true ? "" : v);
  }
  node.append(...kids.flat(3).filter(x => x != null && x !== false));
  return node;
}
export const h = (tag, props, ...kids) => fill(document.createElement(tag), props, kids);
export const s = (tag, props, ...kids) => fill(document.createElementNS(NS, tag), props, kids);

const ICONS = {
  dock: "M4 4h16v16H4zM14 4v16", grid: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z", exchange: "M4 8h14l-4-4M20 16H6l4 4", star: "M12 3.500l2.600 5.400 5.900.8-4.300 4.100 1 5.900-5.200-2.800-5.200 2.800 1-5.900L3.500 9.700l5.900-.8z", level: "M3 6h18M3 18h18M3 12h3M10.500 12h3M18 12h3", help: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.500 9.500a2.500 2.500 0 1 1 3.500 2.300c-.7.3-1 .8-1 1.700M12 17h.010", trash: "M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13",
  terminal: "M4 18V9m5 9V5m6 13v-7m5 7V7M2.500 21h19", market: "M3 3h8v11H3zM13 3h8v6h-8zM13 11h8v10h-8zM3 16h8v5H3z",
  portfolio: "M12 3a9 9 0 1 0 9 9h-9zM15 2.600A9 9 0 0 1 21.400 9H15z", agent: "M12 2l2.400 6.600L21 11l-6.600 2.400L12 20l-2.400-6.600L3 11l6.600-2.400zM19 17v5M16.500 19.500h5",
  lab: "M9 3h6M10 3v6l-5.500 9.500A1.700 1.700 0 0 0 6 21h12a1.700 1.700 0 0 0 1.500-2.500L14 9V3M7 15h10", calendar: "M4 6h16v15H4zM4 10h16M8 3v5M16 3v5",
  account: "M12 12a4.500 4.500 0 1 0 0-9 4.500 4.500 0 0 0 0 9zM3.500 21a8.500 8.500 0 0 1 17 0", tools: "M4 7h10M18 7h2M4 12h2M10 12h10M4 17h8M16 17h4M14 5v4M6 10v4M12 15v4",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4", close: "M6 6l12 12M18 6L6 18", min: "M5 12h14", plus: "M12 5v14M5 12h14", bell: "M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 21h4",
  full: "M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5", camera: "M4 7h4l2-3h4l2 3h4v13H4zM12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8z", left: "M15 5l-7 7 7 7", right: "M9 5l7 7-7 7",
  calc: "M5 3h14v18H5zM8 7h8M8 12h.010M12 12h.010M16 12h.010M8 16h.010M12 16h.010M16 16h.010", globe: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3 12h18M12 3c5 5.500 5 12.500 0 18M12 3c-5 5.500-5 12.500 0 18",
  news: "M4 4h13v16H6a2 2 0 0 1-2-2zM17 9h3v9a2 2 0 0 1-3 1.700M7 8h7M7 12h7M7 16h4", check: "M4 12.500l5 5L20 6.500", cross: "M6 6l12 12M18 6L6 18", info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 8h.010",
  pop: "M8 4H4v16h16v-4M13 4h7v7M20 4l-9 9", shield: "M12 3l8 3v6c0 5-3.500 8-8 9-4.500-1-8-4-8-9V6z", lock: "M6 11h12v10H6zM8.500 11V8a3.500 3.500 0 0 1 7 0v3", refresh: "M20 11a8 8 0 1 0-2 6M20 5v6h-6",
};
export const icon = (name, size = 18) => s("svg", {viewBox: "0 0 24 24", width: size, height: size, class: "ico", "aria-hidden": "true"}, s("path", {d: ICONS[name]}));
export const button = (label, cls, onclick, extra) => h("button", {type: "button", class: cls, onclick, ...extra}, label);

// ---------- formatos ----------
const nf = (o, l = "es-PE") => new Intl.NumberFormat(l, o);
const F = {usd: nf({style: "currency", currency: "USD"}), pen: nf({style: "currency", currency: "PEN"}), num: nf({maximumFractionDigits: 2}), two: nf({minimumFractionDigits: 2, maximumFractionDigits: 2}),
  four: nf({maximumFractionDigits: 6}), compact: nf({notation: "compact", maximumFractionDigits: 2})};
const ok = v => v != null && v !== "" && Number.isFinite(Number(v));
export const fmt = {
  usd: v => ok(v) ? F.usd.format(v).replace("USD", "US$").replace(/\s/g, " ") : "—", pen: v => ok(v) ? F.pen.format(v) : "—", num: v => ok(v) ? F.num.format(v) : "—",
  price: v => ok(v) ? (Math.abs(v) < 1 ? F.four : F.two).format(v) : "—", shares: v => ok(v) ? F.four.format(v) : "—", big: v => ok(v) ? F.compact.format(v) : "—",
  pct: (v, sign = true) => ok(v) ? (sign && v > 0 ? "+" : v < 0 ? "−" : "") + F.two.format(Math.abs(v)) + " %" : "—",
  plain: v => ok(v) ? (Math.round(v * 100) % 100 ? v.toFixed(2) : String(Math.round(v))) : "",
  time: v => v ? new Intl.DateTimeFormat("es-PE", {hour: "2-digit", minute: "2-digit", hour12: false}).format(new Date(v)) : "—",
  date: v => v ? new Intl.DateTimeFormat("es-PE", {day: "numeric", month: "short", year: "numeric"}).format(new Date(v)) : "—",
  stamp: v => v ? new Intl.DateTimeFormat("es-PE", {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false}).format(new Date(v)) : "—",
  day: v => new Intl.DateTimeFormat("es-PE", {weekday: "short", day: "numeric", month: "short"}).format(new Date(v)),
  ago: v => { const m = Math.round((Date.now() - new Date(v)) / 60000); return m < 1 ? "ahora" : m < 60 ? `hace ${m} min` : m < 1440 ? `hace ${Math.round(m / 60)} h` : `hace ${Math.round(m / 1440)} d`; },
};
export const tone = v => v > 0 ? "up" : v < 0 ? "down" : "flat";
export const delta = (v, cls = "") => h("span", {class: `delta ${tone(v)} ${cls}`}, h("i", {"aria-hidden": "true"}, v > 0 ? "▲" : v < 0 ? "▼" : "•"), fmt.pct(v));
export const FIXED = {"^VIX": "VIX", "^TNX": "Bono 10 años", "^IRX": "Letra 3 meses", "^FVX": "Bono 5 años", "^TYX": "Bono 30 años", "GC=F": "Oro", "CL=F": "Petróleo", "BTC-USD": "Bitcoin", "ETH-USD": "Ethereum", "PEN=X": "USD/PEN", "EURUSD=X": "EUR/USD", SPY: "S&P 500", QQQ: "Nasdaq 100", DIA: "Dow Jones", IWM: "Russell 2000"};
export const tradable = sym => !/[\^=]|-USD$/.test(sym);

export function logo(sym, size = 28, url) {
  const box = h("span", {class: "logo", style: {width: size + "px", height: size + "px", "font-size": Math.max(8, size * .32) + "px", "--hue": [...sym].reduce((a, c) => a + c.charCodeAt(0) * 37, 0) % 360}, "aria-hidden": "true"}, sym.replace(/[\^=].*|-USD/g, "").slice(0, 4) || sym.slice(1, 4));
  if (!tradable(sym)) return box;
  const img = h("img", {alt: "", width: size, height: size});
  img.addEventListener("load", () => { box.textContent = ""; box.append(img); box.classList.add("has-img"); });
  img.src = url?.startsWith("https://static.atomicvest.com/") ? url : `https://static.atomicvest.com/${encodeURIComponent(sym)}.svg`;
  return box;
}

// ---------- preferencias y eventos ----------
export const prefs = {
  get(k, d) { try { const v = localStorage.getItem("pl:" + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("pl:" + k, JSON.stringify(v)); } catch { /* sin almacenamiento: dura la sesión */ } },
};
const bus = new EventTarget();
export const on = (name, fn) => { const f = e => fn(e.detail); bus.addEventListener(name, f); return () => bus.removeEventListener(name, f); };
export const emit = (name, detail) => bus.dispatchEvent(new CustomEvent(name, {detail}));

// ---------- red ----------
export const key = {  // solo edición web: vive en esta pestaña y se borra al cerrarla
  get: () => { try { return sessionStorage.getItem("pl:key") || ""; } catch { return ""; } },
  set: v => v ? sessionStorage.setItem("pl:key", v) : sessionStorage.removeItem("pl:key"),
};
export const link = {latency: null, ok: true};
// Lo que se pidió hace poco no se vuelve a pedir: cuida el límite de consultas de Wallbit.
const FRESH = [["/api/w/activos", 600e3], ["/api/w/expediente", 180e3], ["/api/w/movimientos", 60e3], ["/api/t/perspectiva", 600e3], ["/api/t/radar", 600e3]];
const memory = new Map(), flying = new Map();
export const pause = {until: 0, left: () => Math.max(0, Math.ceil((pause.until - Date.now()) / 1000))};
export const forget = () => memory.clear();
export function api(path, body) {
  if (body !== undefined) return request(path, body);
  const ttl = FRESH.find(([p]) => path.startsWith(p))?.[1], hit = memory.get(path);
  if (ttl && hit && Date.now() - hit.at < ttl) return Promise.resolve(hit.data);
  if (flying.has(path)) return flying.get(path);
  const job = request(path).then(data => { if (ttl) { if (memory.size > 80) memory.clear(); memory.set(path, {at: Date.now(), data}); } return data; }).finally(() => flying.delete(path));
  flying.set(path, job);
  return job;
}
async function request(path, body) {
  if (path.startsWith("/api/w/") && path !== "/api/w/consumo" && pause.left()) throw Object.assign(new Error(`Wallbit pidió una pausa. Vuelve en ${Math.ceil(pause.left() / 60)} min.`), {status: 429});
  const headers = {};
  if (!WEB) headers["X-Piloto-Token"] = meta("token");
  else if (path.startsWith("/api/w/") && key.get()) headers["X-Wallbit-Key"] = key.get();
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const t = performance.now();
  let r;
  try {
    r = await fetch(path, {method: body === undefined ? "GET" : "POST", headers, cache: WEB && path.startsWith("/api/t/") ? "default" : "no-store",
      body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(60000)});
  } catch (e) {
    if (e.name === "TimeoutError") throw new Error("La respuesta tardó demasiado.");
    link.ok = false; emit("link");
    throw Object.assign(new Error("Se recupera sola en cuanto vuelva la conexión."), {offline: true});
  }
  link.ok = true; link.latency = Math.round(performance.now() - t); emit("link");
  const data = await r.json().catch(() => ({}));
  if (r.status === 429 && path.startsWith("/api/w/")) pause.until = Date.now() + (Number(r.headers.get("retry-after")) || 60) * 1000;
  if (!r.ok) throw Object.assign(new Error(typeof data.detail === "string" ? data.detail : "No se pudo completar la acción."), {status: r.status});
  return data;
}

// ---------- avisos ----------
export function toast(text, kind = "info") {
  const el = h("div", {class: `toast ${kind}`, role: kind === "error" ? "alert" : "status"}, icon(kind === "ok" ? "check" : kind === "error" ? "cross" : kind === "alert" ? "bell" : "info"), h("span", null, text));
  $("toasts").append(el);
  setTimeout(() => { el.classList.add("out"); setTimeout(() => el.remove(), 300); }, kind === "info" ? 3500 : 7000);
}
export async function attempt(job, box) {
  failed.delete(box);
  try { return await job(); } catch (e) {
    if (!box) { if (!e.offline) toast(e.message, "error"); return; }
    const again = () => { box.replaceChildren(loading()); return attempt(job, box); };
    failed.set(box, again);
    box.replaceChildren(empty(e.offline ? "Sin conexión" : "No se pudo cargar", e.message, button("Reintentar", "btn ghost small", again)));
  }
}
const failed = new Map();
export function retryFailed() { for (const [box, again] of [...failed]) { failed.delete(box); if (box.isConnected) again(); } }

// ---------- campos numéricos ----------
// Texto con teclado decimal: acepta 5.50 y 5,50 y se ve igual en cualquier idioma del navegador.
export const numInput = (value, attrs) => h("input", {type: "text", inputmode: "decimal", autocomplete: "off", value, ...attrs});
export function readNum(el) {
  let t = el.value.replace(/[\s$]/g, "");
  if (t.includes(",") && t.includes(".")) t = t.lastIndexOf(",") > t.lastIndexOf(".") ? t.replaceAll(".", "").replace(",", ".") : t.replaceAll(",", "");
  else t = /^\d{1,3}(,\d{3})+$/.test(t) ? t.replaceAll(",", "") : t.replace(",", ".");
  return /^\d*\.?\d+$|^\d+\.$/.test(t) ? Number(t) : NaN;
}
export const field = (label, input) => h("label", {class: "field"}, h("span", null, label), input);
export const loading = (n = 4) => h("div", {class: "skeleton", "aria-label": "Cargando"}, ...Array.from({length: n}, () => h("i")));
export const empty = (title, text, action) => h("div", {class: "empty"}, h("strong", null, title), text && h("p", null, text), action);

// ---------- estado ----------
export const state = {symbol: prefs.get("symbol", "SPY"), account: null, accountError: "", linked: false, session: null, view: "terminal"};
export const watch = prefs.get("watch", ["SPY", "QQQ", "NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA", "VKTX"]);
export function saveWatch() { prefs.set("watch", watch); emit("watch"); poll(true); }
export function select(sym, go = true) {
  state.symbol = sym; prefs.set("symbol", sym);
  emit("symbol", sym);
  if (go) emit("view", "terminal");
}

// ---------- precios en vivo ----------
export const quotes = new Map();
const wanted = new Map();
export const track = (owner, list) => { wanted.set(owner, list); };
let polling = false;
export async function poll(now) {
  if (polling || (document.hidden && !now)) return;
  polling = true;
  try {
    const all = [...new Set([...watch, state.symbol, ...[...wanted.values()].flat()])].slice(0, 60);
    const changed = [];
    for (const q of await api("/api/t/precios?s=" + encodeURIComponent(all.join(",")))) {
      const old = quotes.get(q.s);
      if (old && old.p !== q.p) changed.push([q.s, q.p - old.p]);
      quotes.set(q.s, q);
    }
    emit("quotes", changed);
  } catch { /* el indicador de conexión ya lo muestra */ } finally { polling = false; }
}
export function startPolling() {
  poll(true);
  const loop = () => setTimeout(async () => { await poll(); loop(); }, state.session?.abierta ? 12000 : 45000);
  loop();
  document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
}

// ---------- cuenta ----------
let reading = false, lastRead = 0;
// Al recargar la página se usa lo leído hace menos de dos minutos. Vive en esta pestaña y se borra al cerrarla.
const snap = {
  get() { try { const x = JSON.parse(sessionStorage.getItem("pl:cuenta")); return x && Date.now() - new Date(x.at) < 120e3 ? x : null; } catch { return null; } },
  set(v) { try { v ? sessionStorage.setItem("pl:cuenta", JSON.stringify(v)) : sessionStorage.removeItem("pl:cuenta"); } catch { /* sin almacenamiento */ } },
};
export function dropAccount() { state.account = null; state.linked = false; state.accountError = ""; lastRead = 0; pause.until = 0; snap.set(null); forget(); }
export async function loadAccount(quiet) {
  if (!state.account && snap.get()) { state.account = snap.get(); state.linked = true; emit("account"); return; }
  const wait = Math.ceil((15e3 - (Date.now() - lastRead)) / 1000);
  if (wait > 0 && state.account) { if (!quiet) toast(`Tus datos ya están al día. Podrás actualizar en ${wait} s.`); return; }
  if (WEB && !key.get()) { state.account = null; state.accountError = ""; emit("account"); return; }
  if (reading) return;
  reading = true;
  try {
    const old = state.account, next = await api("/api/w/cuenta?completa=" + !old);
    if (old) {  // la actualización corta no repite lo que casi nunca cambia
      for (const k of ["tarjetas", "billeteras", "comision_api_pct", "cambio"]) next[k] = old[k];
      next.servicios = [...next.servicios, ...old.servicios.filter(o => !next.servicios.some(n => n.nombre === o.nombre))];
    }
    state.account = next; state.accountError = ""; state.linked = true; lastRead = Date.now(); snap.set(next);
  } catch (e) {
    state.linked = e.status !== 401;
    if (!state.linked) { state.account = null; if (WEB) key.set(""); }
    state.accountError = e.message; if (!quiet) toast(e.message, "error");
  } finally { reading = false; }
  emit("account");
}
