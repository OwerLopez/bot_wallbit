// Las herramientas del panel lateral: calculadora, alertas, noticias, mercados, cambio y gráficos.
import {api, attempt, button, delta, emit, empty, field, fmt, h, icon, loading, logo, numInput, on, prefs, quotes, readNum, s, saveWatch, select, state, toast, track, watch} from "./core.js";
import {PriceChart, spark} from "./charts.js";
import {define, openTool} from "./ventanas.js";
import {LAND} from "./mundo.js";

const RATE = () => state.account?.cambio?.rate || quotes.get("PEN=X")?.p;

// ---------- calculadora de posición ----------
function calculator(body) {
  let sym = state.symbol, touched = false;
  const price = () => quotes.get(sym)?.p;
  const head = h("div", {class: "calc-asset"}), out = h("div"), cap = numInput(fmt.plain(state.account?.patrimonio_usd || 100)), risk = numInput("2"), buy = numInput(""), stop = numInput(""), goal = numInput("");
  const chips = (list, pick) => h("div", {class: "chips"}, list.map(([t, v]) => button(t, "chip", () => { pick(v); touched = true; run(); })));
  const fill = () => {
    const p = price();
    head.replaceChildren(logo(sym, 34), h("div", null, h("b", null, sym), h("small", null, "Activo del gráfico")), h("strong", null, fmt.price(p)));
    if (p && !touched) { buy.value = fmt.plain(p); stop.value = fmt.plain(p * .95); goal.value = fmt.plain(p * 1.1); }
    run();
  };
  const run = () => {
    const c = readNum(cap), r = readNum(risk) / 100, b = readNum(buy), st = readNum(stop), g = readNum(goal), loss = b - st;
    if (!(c > 0 && r > 0 && b > 0 && st > 0)) { out.replaceChildren(h("p", {class: "note"}, icon("info", 15), "Completa los datos para calcular.")); return; }
    if (loss <= 0) { out.replaceChildren(h("p", {class: "note bad"}, icon("info", 15), "El precio de salida debe ser menor que el de entrada.")); return; }
    const shares = Math.min(c * r / loss, c / b), used = shares * b, fee = used * .004 * 2, lose = shares * loss + fee, win = shares * (g - b) - fee, total = Math.max(lose + Math.max(win, 0), .01);
    out.replaceChildren(
      h("div", {class: "calc-hero"}, h("span", null, "Invierte"), h("strong", null, fmt.usd(used)), h("small", null, `${fmt.shares(shares)} acciones`)),
      h("div", {class: "risk-bar", role: "img", "aria-label": `Pierdes hasta ${fmt.usd(lose)} o ganas ${fmt.usd(win)}`}, h("i", {class: "lose", style: {width: lose / total * 100 + "%"}}), h("i", {class: "win-part"})),
      h("div", {class: "risk-labels"}, h("span", {class: "down"}, "Pierdes hasta ", h("b", null, fmt.usd(lose))), h("span", {class: win > 0 ? "up" : "down"}, win > 0 ? "Ganas " : "Resultado ", h("b", null, fmt.usd(win)))),
      h("dl", {class: "kv"}, h("div", null, h("dt", null, "Ganancia por dólar en riesgo"), h("dd", null, fmt.num(win / lose))), h("div", null, h("dt", null, "Comisiones, comprar y vender"), h("dd", null, fmt.usd(fee)))),
      button(`Preparar compra de ${fmt.usd(used)}`, "btn primary wide", () => { select(sym); emit("ticket", {side: "BUY", amount: Math.floor(used * 100) / 100}); }, {disabled: used < 1}),
      button("Crear alertas de salida y meta", "btn ghost wide", () => { addAlert(sym, st); if (g > 0) addAlert(sym, g); }));
  };
  for (const el of [buy, stop, goal]) el.addEventListener("input", () => { touched = true; });
  body.append(head, h("form", {class: "stack-form", onsubmit: e => e.preventDefault(), oninput: run},
    h("div", {class: "grid2"}, field("Tu capital (US$)", cap), field("Arriesgas (%)", risk)), field("Precio de entrada", buy),
    field("Precio de salida si baja", stop), chips([["−3 %", .97], ["−5 %", .95], ["−10 %", .9]], v => { stop.value = fmt.plain(readNum(buy) * v); }),
    field("Precio meta si sube", goal), chips([["+5 %", 1.05], ["+10 %", 1.1], ["+20 %", 1.2]], v => { goal.value = fmt.plain(readNum(buy) * v); })), out,
    h("p", {class: "hint"}, "Calcula, no recomienda. La venta puede ejecutarse a otro precio."));
  fill();
  const off = [on("symbol", x => { sym = x; touched = false; fill(); }), on("quotes", () => { if (!touched) fill(); })];
  return () => off.forEach(f => f());
}

// ---------- alertas ----------
export const alerts = prefs.get("alerts", []);
const saveAlerts = () => { prefs.set("alerts", alerts); track("alerts", alerts.map(a => a.s)); emit("alerts"); };
export function addAlert(sym, price) {
  if (!/^[A-Z0-9.^=-]{1,15}$/.test(sym)) { toast("Escribe un símbolo válido.", "error"); return false; }
  if (!(price > 0)) { toast("Escribe un precio mayor que cero.", "error"); return false; }
  const now = quotes.get(sym)?.p;
  alerts.push({s: sym, p: price, up: now == null ? null : price > now, id: Date.now() + Math.random()});
  if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
  saveAlerts(); toast(`Te avisaré cuando ${sym} llegue a ${fmt.usd(price)}.`, "ok");
  return true;
}
export function checkAlerts() {
  for (const a of [...alerts]) {
    const p = quotes.get(a.s)?.p;
    if (p == null) continue;
    if (a.up == null) { a.up = a.p > p; continue; }
    if (a.up ? p >= a.p : p <= a.p) {
      alerts.splice(alerts.indexOf(a), 1); saveAlerts();
      const text = `${a.s} llegó a ${fmt.usd(p)}. Tu alerta era ${fmt.usd(a.p)}.`;
      toast(text, "alert");
      if ("Notification" in window && Notification.permission === "granted") new Notification("Proofline", {body: text});
    }
  }
}
export function alertsPanel(body) {
  const sym = h("input", {value: state.symbol, maxlength: 15, autocapitalize: "characters", spellcheck: "false"}), price = numInput(""), list = h("ul", {class: "rows"}), now = h("p", {class: "hint"});
  const current = () => quotes.get(sym.value.trim().toUpperCase())?.p;
  const show = () => { const p = current(); now.textContent = p ? `Ahora cuesta ${fmt.usd(p)}.` : "Escribe el símbolo de un activo."; };
  const run = () => list.replaceChildren(...(alerts.length ? alerts.map(a => {
    const p = quotes.get(a.s)?.p, gap = p ? (a.p / p - 1) * 100 : null;
    return h("li", null, logo(a.s, 30), h("div", {class: "two"}, h("b", null, `${a.s} ${a.up ? "sube" : "baja"} a ${fmt.usd(a.p)}`), h("small", null, gap == null ? "Esperando precio" : `Falta ${fmt.pct(Math.abs(gap), false)}`)), button(icon("close", 14), "win-btn", () => { alerts.splice(alerts.indexOf(a), 1); saveAlerts(); }, {"aria-label": `Quitar alerta de ${a.s}`}));
  }) : [empty("Aún no tienes alertas", "Elige un precio y te avisamos cuando llegue.")]));
  const pct = k => { const p = current(); if (p) price.value = fmt.plain(p * k); };
  pct(1.02);
  body.append(h("form", {class: "stack-form", onsubmit: e => { e.preventDefault(); addAlert(sym.value.trim().toUpperCase(), readNum(price)); }},
    h("div", {class: "grid2"}, field("Activo", sym), field("Avisar al llegar a (US$)", price)),
    h("div", {class: "chips"}, [["−5 %", .95], ["−2 %", .98], ["+2 %", 1.02], ["+5 %", 1.05]].map(([t, k]) => button(t, "chip", () => pct(k)))), now,
    h("button", {class: "btn primary wide"}, "Crear alerta")), h("h3", {class: "list-title"}, "Tus alertas"), list, h("p", {class: "hint"}, "Funcionan mientras Proofline esté abierto."));
  sym.addEventListener("input", show);
  const off = [on("alerts", run), on("quotes", () => { run(); show(); }), on("symbol", x => { sym.value = x; pct(1.02); show(); })];
  run(); show();
  return () => off.forEach(f => f());
}

// ---------- noticias ----------
export function newsList(rows) {
  if (!rows.length) return empty("Sin noticias recientes");
  return h("ul", {class: "news"}, rows.map(n => h("li", null, h("a", {href: n.u, target: "_blank", rel: "noopener noreferrer"},
    n.img && h("img", {src: n.img, alt: "", loading: "lazy", width: 56, height: 56}), h("div", null, h("strong", null, n.t), h("small", null, `${n.f}, ${fmt.ago(n.at)}`))))));
}
function news(body) {
  let tab = "";
  const tabs = h("div", {class: "seg wide"}), box = h("div");
  const load = () => {
    const own = tab && state.symbol;
    tabs.replaceChildren(...[["", "Todo el mercado"], ["own", state.symbol]].map(([k, t]) => button(t, "", () => { tab = k; load(); }, {"aria-pressed": String(tab === k)})));
    box.replaceChildren(loading(5));
    attempt(async () => { const rows = await api("/api/t/noticias" + (own ? "?s=" + encodeURIComponent(own) : "")); box.replaceChildren(newsList(rows)); }, box);
  };
  body.append(tabs, box); load();
  return on("symbol", load);
}

// ---------- mercados del mundo ----------
const CITIES = [["Nueva York", "America/New_York", -74, 40.7, 570, 960, -8, -10, "end"], ["São Paulo", "America/Sao_Paulo", -46.6, -23.5, 600, 1020, 10, 4], ["Londres", "Europe/London", 0, 51.5, 480, 990, -9, -7, "end"], ["Fráncfort", "Europe/Berlin", 8.7, 50.1, 540, 1050, 10, 4], ["Hong Kong", "Asia/Hong_Kong", 114, 22.3, 570, 960, -10, 18, "end"], ["Tokio", "Asia/Tokyo", 139.7, 35.7, 540, 930, 10, 2], ["Sídney", "Australia/Sydney", 151, -33.9, 600, 960, -10, 18, "end"]];
const clockText = m => m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`;
function world(body) {
  const map = h("div", {class: "world"}), list = h("ul", {class: "world-list"});
  body.append(map, list, h("p", {class: "hint"}, "Horario habitual de cada bolsa. No incluye feriados ni pausas."));
  const run = () => {
    const now = new Date(), utc = now.getUTCHours() + now.getUTCMinutes() / 60, day = Math.floor((now - new Date(Date.UTC(now.getUTCFullYear(), 0, 0))) / 864e5);
    const dec = -23.44 * Math.cos(2 * Math.PI * (day + 10) / 365) * Math.PI / 180, sun = (12 - utc) * 15;
    let night = "";  // línea que separa el día de la noche
    for (let x = 0; x <= 720; x += 8) { const lat = Math.atan(-Math.cos((x / 2 - 180 - sun) * Math.PI / 180) / Math.tan(dec)) * 180 / Math.PI; night += `${x ? "L" : "M"}${x} ${((80 - lat) * 2).toFixed(1)}`; }
    night += dec < 0 ? "L720 -40L0 -40Z" : "L720 320L0 320Z";
    const svg = s("svg", {viewBox: "0 0 720 270", role: "img", "aria-label": "Mapa con las bolsas abiertas"}, s("path", {d: LAND, class: "land"}), s("path", {d: night, class: "night"}));
    const rows = CITIES.map(([name, tz, lon, lat, a, b, dx, dy, anchor]) => {
      const f = Object.fromEntries(new Intl.DateTimeFormat("en-GB", {timeZone: tz, hour: "2-digit", minute: "2-digit", weekday: "short", hour12: false}).formatToParts(now).map(p => [p.type, p.value]));
      const m = +f.hour * 60 + +f.minute, weekend = ["Sat", "Sun"].includes(f.weekday), open = !weekend && m >= a && m < b;
      svg.append(s("g", {class: "city" + (open ? " live" : ""), transform: `translate(${(lon + 180) * 2} ${(80 - lat) * 2})`}, s("circle", {r: 13, class: "halo"}), s("circle", {r: 5}), s("text", {x: dx, y: dy, "text-anchor": anchor || "start"}, name)));
      const last = f.weekday === "Fri" && m >= b, note = open ? `Cierra en ${clockText(b - m)}` : weekend || last ? "Abre el lunes" : `Abre en ${clockText(m < a ? a - m : 1440 - m + a)}`;
      return {name, time: `${f.hour}:${f.minute}`, open, note};
    }).sort((x, y) => y.open - x.open);
    list.replaceChildren(...rows.map(r => h("li", {class: r.open ? "live" : ""}, h("i"), h("div", {class: "two"}, h("b", null, r.name), h("small", null, r.note)), h("time", null, r.time), h("span", {class: "state " + (r.open ? "ok" : "")}, r.open ? "Abierta" : "Cerrada"))));
    map.replaceChildren(svg);
  };
  run();
  const t = setInterval(run, 30000);
  return () => clearInterval(t);
}

// ---------- dólares y soles ----------
function exchange(body) {
  const usd = numInput("100"), pen = numInput(""), note = h("p", {class: "hint"}), rateBox = h("div", {class: "fx-rate"});
  let last = usd;
  const run = from => {
    last = from || last;
    const r = RATE();
    if (!r) { rateBox.replaceChildren(h("span", null, "Buscando el tipo de cambio…")); return; }
    if (last === pen) usd.value = fmt.plain(readNum(pen) / r || 0); else pen.value = fmt.plain(readNum(usd) * r || 0);
    rateBox.replaceChildren(h("span", null, "1 dólar"), h("strong", null, "S/ " + fmt.num(r)));
    note.textContent = state.account?.cambio ? `Tasa de referencia de Wallbit${state.account.cambio.at ? ", " + fmt.stamp(state.account.cambio.at) : ""}. El cambio final puede variar.` : "Tasa de mercado según Yahoo Finance. El cambio final puede variar.";
  };
  usd.addEventListener("input", () => run(usd)); pen.addEventListener("input", () => run(pen));
  body.append(rateBox, h("div", {class: "fx"}, h("label", null, h("span", null, "Dólares"), h("em", null, "US$"), usd), h("label", null, h("span", null, "Soles"), h("em", null, "S/"), pen)),
    h("div", {class: "chips"}, [10, 50, 100, 500, 1000].map(n => button("$" + fmt.num(n), "chip", () => { usd.value = String(n); run(usd); }))), note);
  run(usd);
  return on("quotes", () => { if (document.activeElement !== usd && document.activeElement !== pen) run(); });
}

// ---------- gráfico flotante ----------
export function miniChart(box, sym, opts = {}) {
  const head = h("div", {class: "mini-head"}), area = h("div", {class: "mini-chart"});
  box.append(head, area);
  const chart = new PriceChart(area, {mini: true, candles: opts.candles});
  let dead = false;
  const load = async first => {
    try {
      const d = await api(`/api/t/velas?s=${encodeURIComponent(sym)}&r=${opts.range || "1D"}`);
      if (dead) return;
      chart.set(d, !first);
      const from = d.desde ? d.velas.find(v => v[0] >= d.desde) : d.velas[0], c = (opts.range || "1D") === "1D" ? d.c : (d.p / from[1] - 1) * 100;
      head.replaceChildren(logo(sym, 26), h("div", {class: "two"}, h("b", null, sym), h("small", null, d.nombre)), h("div", {class: "two end"}, h("b", null, fmt.price(d.p)), delta(c)), ...(opts.extra || []), button(icon("right", 15), "win-btn", () => select(sym), {"aria-label": `Abrir ${sym} en la terminal`, "data-tip": "Abrir"}));
    } catch (e) { if (!dead && first) head.replaceChildren(logo(sym, 26), h("div", {class: "two"}, h("b", null, sym), h("small", null, e.message)), ...(opts.extra || []), button(icon("refresh", 15), "win-btn", () => load(true), {"aria-label": "Reintentar", "data-tip": "Reintentar"})); }
  };
  head.append(logo(sym, 26), h("b", null, sym));
  load(true);
  const t = setInterval(() => !document.hidden && load(), 30000), off = on("online", () => load(true));
  return () => { dead = true; clearInterval(t); off(); chart.destroy(); };
}
export function floatChart(sym = state.symbol) {
  const id = "grafico:" + sym;
  define(id, {title: "Gráfico de " + sym, icon: "terminal", w: 380, h: 280, once: true, build: body => { body.classList.add("flush"); return miniChart(body, sym); }});
  prefs.set("flota:" + id, {w: 380, h: 280});
  openTool(id);
}

// ---------- lista de seguimiento ----------
export function toggleWatch(sym) { const i = watch.indexOf(sym); if (i >= 0) watch.splice(i, 1); else watch.unshift(sym); saveWatch(); toast(i >= 0 ? `${sym} salió de tu lista.` : `${sym} está en tu lista.`, "ok"); }
function watchTool(body) {
  const run = () => body.replaceChildren(h("ul", {class: "rows"}, watch.map(x => { const q = quotes.get(x); return h("li", null, h("button", {type: "button", class: "row-btn", onclick: () => select(x)}, logo(x, 30), h("b", null, x), q?.serie && spark(q.serie, 70, 26, q.c >= 0), h("span", {class: "right"}, h("b", null, fmt.price(q?.p)), q && delta(q.c)))); })));
  run();
  const off = [on("quotes", run), on("watch", run)];
  return () => off.forEach(f => f());
}

export const TOOLS = ["calculadora", "alertas", "noticias", "mundo", "cambio", "seguimiento"];
define("calculadora", {title: "Calculadora de posición", icon: "calc", w: 360, h: 640, build: calculator});
define("alertas", {title: "Alertas de precio", icon: "bell", w: 360, h: 460, build: alertsPanel});
define("noticias", {title: "Noticias", icon: "news", w: 380, h: 520, build: news});
define("mundo", {title: "Bolsas del mundo", icon: "globe", w: 420, h: 560, build: world});
define("cambio", {title: "Dólares y soles", icon: "exchange", w: 340, h: 365, build: exchange});
define("seguimiento", {title: "Tu lista", icon: "star", w: 340, h: 480, build: watchTool});
track("alerts", alerts.map(a => a.s));
