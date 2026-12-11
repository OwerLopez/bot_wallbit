// Vista principal: seguimiento, gráfico, orden y actividad.
import {$, h, api, attempt, button, delta, emit, empty, fmt, icon, loadAccount, numInput, readNum, loading, logo, on, poll, prefs, quotes, select, state, toast, tone, tradable, watch, WEB, FIXED} from "./core.js";
import {PriceChart, INDICATORS, spark, gauge, columns, legend, C} from "./charts.js";
import {alertsPanel, alerts, floatChart, newsList, toggleWatch} from "./herramientas.js";
import {modal, openTool} from "./ventanas.js";

const RANGES = ["1D", "5D", "1M", "6M", "1A", "5A", "MAX"];
let chart, range = prefs.get("range", "1D"), listTab = "seguimiento", dockTab = "posiciones", candles, movers, version = 0;
let side = "BUY", dockClean = null;
export const orders = prefs.get("orders", []);  // compras que estás haciendo en la app y que Proofline debe comprobar
const saveOrders = () => { prefs.set("orders", orders.slice(0, 30)); dock(); };

export function mount(root) {
  root.replaceChildren(
    h("aside", {class: "panel side-left", id: "side-left", "aria-label": "Lista de activos"},
      h("div", {class: "tabs", role: "tablist", id: "list-tabs"}, [["seguimiento", "Tu lista"], ["suben", "Suben"], ["bajan", "Bajan"], ["activas", "Activas"]].map(([k, t]) => h("button", {type: "button", role: "tab", data: {k}, onclick: () => { listTab = k; list(true); }}, t))),
      h("div", {class: "list", id: "list"}),
      h("button", {type: "button", class: "list-add", onclick: () => emit("palette", "")}, icon("plus", 16), "Agregar un activo")),
    h("section", {class: "center"},
      h("div", {class: "panel chart-card", id: "chart-card"},
        h("header", {class: "chart-head", id: "chart-head"}),
        h("div", {class: "chart-tools"},
          h("div", {class: "seg", id: "ranges", role: "group", "aria-label": "Periodo"}, RANGES.map(r => h("button", {type: "button", data: {r}, onclick: () => { range = r; prefs.set("range", r); load(); }}, r))),
          h("div", {class: "seg", id: "types", role: "group", "aria-label": "Tipo de gráfico"}, [["velas", "Velas"], ["area", "Área"], ["barras", "Barras"]].map(([k, t]) => h("button", {type: "button", data: {k}, onclick: () => { chart.type = k; prefs.set("type", k); if (chart.data) chart.draw(); chips(); }}, t))),
          h("details", {class: "menu", id: "ind-menu"}, h("summary", {class: "btn ghost small"}, "Indicadores"), h("div", {class: "menu-body"}, Object.entries(INDICATORS).map(([k, t]) => h("label", null, h("input", {type: "checkbox", data: {k}, onchange: e => { e.target.checked ? chart.ind.add(k) : chart.ind.delete(k); prefs.set("ind", [...chart.ind]); if (chart.data) chart.draw(); }}), t)))),
          h("details", {class: "menu", id: "versus-menu"}, h("summary", {class: "btn ghost small", id: "versus-label"}, "Comparar"), h("form", {class: "menu-body pad", onsubmit: e => { e.preventDefault(); versus($("versus").value.trim().toUpperCase()); }}, h("input", {id: "versus", placeholder: "Símbolo, por ejemplo QQQ", maxlength: 15, "aria-label": "Símbolo para comparar", autocomplete: "off"}), h("button", {class: "btn primary small"}, "Comparar"), button("Quitar", "btn ghost small", () => versus("")))),
          h("span", {class: "spacer"}),
          button(icon("level"), "icon-btn", addLevel, {id: "level", "aria-label": "Marcar un nivel de precio", "data-tip": "Marcar nivel"}),
          button(icon("trash"), "icon-btn", clearLevels, {id: "level-clear", "aria-label": "Borrar los niveles marcados", "data-tip": "Borrar niveles", hidden: true}),
          button(icon("bell"), "icon-btn", () => openTool("alertas"), {"aria-label": "Crear alerta de precio", "data-tip": "Crear alerta"}),
          button(icon("camera"), "icon-btn", shot, {"aria-label": "Descargar imagen del gráfico", "data-tip": "Descargar imagen"}),
          button(icon("pop"), "icon-btn desk", () => floatChart(), {"aria-label": "Abrir en ventana flotante", "data-tip": "Desprender"}),
          button(icon("full"), "icon-btn", full, {"aria-label": "Pantalla completa", "data-tip": "Pantalla completa"})),
        h("div", {class: "chart-legend", id: "chart-legend"}),
        h("div", {class: "chart-box", id: "chart-box"})),
      h("div", {class: "panel dock"},
        h("div", {class: "tabs", role: "tablist", id: "dock-tabs"}, [["posiciones", "Posiciones"], ["ordenes", "Órdenes"], ["movimientos", "Movimientos"], ["noticias", "Noticias"], ["empresa", "Empresa"], ["alertas", "Alertas"]].map(([k, t]) => h("button", {type: "button", role: "tab", data: {k}, onclick: () => { dockTab = k; dock(); }}, t))),
        h("div", {class: "dock-body", id: "dock-body"}))),
    h("aside", {class: "side-right", id: "side-right", "aria-label": "Orden y análisis"},
      h("section", {class: "panel ticket", id: "ticket"}), h("section", {class: "panel", id: "pulse"}), h("section", {class: "panel", id: "facts"})),
    h("button", {type: "button", class: "edge left", id: "edge-left", "aria-label": "Mostrar u ocultar la lista", onclick: () => fold("left")}, icon("left", 14)),
    h("button", {type: "button", class: "edge right", id: "edge-right", "aria-label": "Mostrar u ocultar la orden", onclick: () => fold("right")}, icon("right", 14)));
  for (const k of ["left", "right"]) root.classList.toggle("no-" + k, prefs.get("fold:" + k, false));
  chart = new PriceChart($("chart-box"), {onHover: hover});
  chart.type = prefs.get("type", "velas");
  chart.ind = new Set(prefs.get("ind", ["vol", "sma20"]));
  for (const c of $("ind-menu").querySelectorAll("input")) c.checked = chart.ind.has(c.dataset.k);
  document.addEventListener("click", e => { for (const id of ["ind-menu", "versus-menu"]) { const m = $(id); if (m?.open && !m.contains(e.target)) m.open = false; } });
  ticket(); list(true); load(); dock(); pulse();
  on("symbol", () => { ticket(); load(); pulse(); list(); dock(); });
  on("watch", () => list(true)); on("quotes", paintQuotes); on("account", () => { ticket(); dock(); });
  on("alerts", () => { if (chart.data) chart.setLines(levels()); });
  on("ticket", t => { side = t.side; ticket(fmt.plain(t.amount)); $("amount")?.focus(); });
  on("online", () => { load(); list(true); dock(); pulse(); });
  setInterval(() => { if (!document.hidden && state.view === "terminal" && state.session?.abierta) load(true); }, 15000);
  setInterval(verifyOrders, 45000);
}
function fold(k) { const on = $("view-terminal").classList.toggle("no-" + k); prefs.set("fold:" + k, on); }
function full() { const c = $("chart-card"); if (document.fullscreenElement) document.exitFullscreen(); else c.requestFullscreen?.(); }
function shot() {
  if (!chart.data) return;
  const a = h("a", {href: chart.shot().toDataURL("image/png"), download: `${state.symbol}-${range}.png`}); a.click();
}
const marks = () => prefs.get("niveles", {})[state.symbol] || [];
const setMarks = list => { prefs.set("niveles", {...prefs.get("niveles", {}), [state.symbol]: list}); chart.setLines(levels()); $("level-clear").hidden = !list.length; };
const levels = () => [...alerts.filter(a => a.s === state.symbol).map(a => ({price: a.p, title: "Alerta"})), ...marks().map(p => ({price: p, title: "Nivel"}))];
function addLevel() {
  const b = $("level");
  if (b.getAttribute("aria-pressed") === "true") { chart.cancelPick(); return; }
  b.setAttribute("aria-pressed", "true"); toast("Haz clic en el gráfico para marcar un precio.");
  chart.onPick(p => { b.setAttribute("aria-pressed", "false"); if (p > 0) setMarks([...marks(), Math.round(p * 100) / 100].slice(-8)); });
}
function clearLevels() { setMarks([]); }
// Superpone otro activo; los dos pasan a medirse en porcentaje.
let versusSym = "";
async function loadVersus() {
  if (!versusSym || versusSym === state.symbol) chart.versus = null;
  else try { chart.versus = await api(`/api/t/velas?s=${encodeURIComponent(versusSym)}&r=${range}`); } catch { chart.versus = null; toast(`No hay precios de ${versusSym}.`, "error"); versusSym = ""; }
  $("versus-label").textContent = versusSym ? `Frente a ${versusSym}` : "Comparar";
}
async function versus(sym) { versusSym = sym; $("versus-menu").open = false; await loadVersus(); if (chart.data) chart.set(chart.data); }
export function setRange(i) { if (RANGES[i]) { range = RANGES[i]; prefs.set("range", range); load(); } }
export function setSide(k) { side = k; ticket(); $("amount")?.focus(); }

// ---------- lista ----------
async function list(reset) {
  for (const b of $("list-tabs").children) b.setAttribute("aria-selected", String(b.dataset.k === listTab));
  const box = $("list");
  if (listTab === "seguimiento") { box.replaceChildren(...watch.map(x => row(x, quotes.get(x)))); if (!watch.length) box.append(empty("Tu lista está vacía", "Agrega un activo para seguir su precio.")); return; }
  if (reset && !movers) box.replaceChildren(loading(8));
  await attempt(async () => {
    if (!movers || Date.now() - movers.t > 45000) movers = {...await api("/api/t/movimientos"), t: Date.now()};
    if (listTab !== "seguimiento") box.replaceChildren(...movers[listTab].slice(0, 25).map(m => row(m.s, {p: m.p, c: m.c}, m.n)));
  }, box);
}
function row(sym, q, name) {
  const mine = listTab === "seguimiento";
  return h("div", {class: "asset" + (sym === state.symbol ? " on" : ""), data: {sym}},
    h("button", {type: "button", class: "asset-main", onclick: () => select(sym)}, logo(sym, 30),
      h("span", {class: "asset-name"}, h("b", null, sym), h("small", null, name || FIXED[sym] || names[sym] || "")),
      h("span", {class: "asset-spark"}, q?.serie ? spark(q.serie, 62, 26, q.c >= 0) : null),
      h("span", {class: "asset-price"}, h("b", {class: "px"}, fmt.price(q?.p)), q ? delta(q.c) : h("small", null, "…"))),
    button(icon(mine ? "close" : "plus", 13), "asset-x", () => toggleWatch(sym), {"aria-label": mine ? `Quitar ${sym} de tu lista` : `Agregar ${sym} a tu lista`}));
}
const names = {AAPL: "Apple", MSFT: "Microsoft", NVDA: "NVIDIA", AMZN: "Amazon", GOOGL: "Alphabet", META: "Meta", TSLA: "Tesla", VKTX: "Viking Therapeutics"};
function paintQuotes(changed) {
  if (listTab === "seguimiento" && $("list")) list();
  for (const [sym, d] of changed) for (const el of document.querySelectorAll(`.asset[data-sym="${CSS.escape(sym)}"] .px`)) { el.classList.remove("flash-up", "flash-down"); void el.offsetWidth; el.classList.add(d > 0 ? "flash-up" : "flash-down"); }
  if (dockTab === "posiciones") dock();
}

// ---------- gráfico ----------
async function load(quiet) {
  const sym = state.symbol, r = range, v = ++version;
  chips();
  if (!quiet) $("chart-card").classList.add("busy");
  try {
    const d = await api(`/api/t/velas?s=${encodeURIComponent(sym)}&r=${r}`);
    if (v !== version) return;
    candles = d; names[sym] = d.nombre;
    chart.lines = levels(); await loadVersus(); if (v !== version) return;
    chart.set(d, quiet); $("level-clear").hidden = !marks().length;
    head(); hover(null); facts();
    const q = quotes.get(sym);
    document.body.dataset.tone = tone(r === "1D" ? d.c : q?.c ?? d.c);
    estimate();
  } catch (e) {
    if (v === version && !quiet) $("chart-head").replaceChildren(h("div", null, h("strong", null, sym), h("p", {class: "mute"}, e.message), button("Reintentar", "btn ghost small", () => load())));
  } finally { if (v === version) $("chart-card").classList.remove("busy"); }
}
function chips() {
  for (const b of $("ranges").children) b.setAttribute("aria-pressed", String(b.dataset.r === range));
  for (const b of $("types").children) b.setAttribute("aria-pressed", String(b.dataset.k === chart.type));
}
function head() {
  const d = candles, inList = watch.includes(d.s);
  const visible = d.desde ? d.velas.filter(v => v[0] >= d.desde) : d.velas, change = range === "1D" ? d.c : (d.p / visible[0][1] - 1) * 100, abs = range === "1D" && d.prev ? d.p - d.prev : d.p - visible[0][1];
  $("chart-head").replaceChildren(logo(d.s, 44),
    h("div", {class: "who"}, h("h1", null, d.s, button(inList ? "En tu lista" : "Seguir", "chip-btn" + (inList ? " on" : ""), () => { toggleWatch(d.s); head(); })), h("p", null, `${d.nombre}${d.bolsa ? ", " + d.bolsa : ""}`)),
    h("div", {class: "price-now"}, h("strong", null, fmt.price(d.p), h("small", null, d.moneda || "")), h("span", {class: "delta " + tone(change)}, `${abs >= 0 ? "+" : "−"}${fmt.price(Math.abs(abs))}  `, delta(change))),
    h("dl", {class: "head-stats"}, [["Máx. del día", fmt.price(d.max_dia)], ["Mín. del día", fmt.price(d.min_dia)], ["Volumen", fmt.big(d.volumen)]].map(([a, b]) => h("div", null, h("dt", null, a), h("dd", null, b)))));
}
function hover(v, i) {
  const d = chart.data, box = $("chart-legend");
  if (!d) return;
  const x = v || d.velas.at(-1), prev = d.velas[(i ?? d.velas.length - 1) - 1]?.[4], c = prev ? (x[4] / prev - 1) * 100 : null;
  box.replaceChildren(h("span", null, chart.intraday ? fmt.stamp(x[0] * 1000) : fmt.date(x[0] * 1000)), ...[["A", x[1]], ["Máx", x[2]], ["Mín", x[3]], ["C", x[4]]].map(([k, y]) => h("span", null, k + " ", h("b", null, fmt.price(y)))), h("span", null, "Vol ", h("b", null, fmt.big(x[5]))), c != null && delta(c));
}

// ---------- orden ----------
const free = () => state.account ? (state.account.inversion_usd || 0) + (state.account.corriente_usd || 0) : null;
const held = () => state.account?.posiciones.find(p => p.s === state.symbol);
function ticket(amount) {
  const box = $("ticket"), sym = state.symbol, keep = amount ?? $("amount")?.value ?? "";
  if (!tradable(sym)) { box.replaceChildren(empty(`${FIXED[sym] || sym} es un indicador`, "Elige una acción o un ETF para preparar una orden.")); return; }
  const have = side === "BUY" ? free() : held()?.valor ?? (state.account ? 0 : null);
  const input = numInput(keep, {id: "amount", placeholder: "0.00", oninput: estimate, "aria-label": "Monto en dólares"});
  const pick = f => { input.value = fmt.plain(Math.floor(Math.max(0, have / (side === "BUY" && f === 1 ? 1.005 : 1)) * f * 100) / 100); estimate(); };
  box.replaceChildren(
    h("div", {class: "sides", role: "group", "aria-label": "Tipo de orden"}, [["BUY", "Comprar"], ["SELL", "Vender"]].map(([k, t]) => h("button", {type: "button", class: k.toLowerCase(), "aria-pressed": String(side === k), onclick: () => { side = k; ticket(); }}, t))),
    h("label", {class: "amount"}, h("span", null, "Monto"), h("div", null, h("em", null, "US$"), input)),
    h("div", {class: "quick"}, have == null ? [5, 10, 25, 50].map(n => button("$" + n, "", () => { input.value = n; estimate(); })) : [[.1, "10 %"], [.25, "25 %"], [.5, "50 %"], [1, "Máx."]].map(([f, t]) => button(t, "", () => pick(f), {disabled: !(have > 0)}))),
    h("dl", {class: "kv", id: "estimate"}),
    state.account ? button(`Revisar ${side === "BUY" ? "compra" : "venta"}`, "btn wide " + (side === "BUY" ? "buy" : "sell"), review, {id: "review"}) : state.linked ? h("p", {class: "note"}, icon("info", 15), state.accountError) : button("Conectar Wallbit para operar", "btn wide primary", () => emit("connect")),
    button([icon("shield", 16), "Ver el riesgo antes"], "btn wide ghost", () => emit("risk")));
  estimate();
}
function estimate() {
  const box = $("estimate"); if (!box) return;
  const a = readNum($("amount")) || 0, p = quotes.get(state.symbol)?.p || candles?.p, fee = Math.ceil(a * .4) / 100, pen = state.account?.cambio?.rate || quotes.get("PEN=X")?.p, f = free();
  const line = (k, v) => h("div", null, h("dt", null, k), h("dd", null, v));
  box.replaceChildren(
    side === "BUY" ? line("Disponible", f == null ? "—" : fmt.usd(f)) : line("Tienes", held() ? `${fmt.shares(held().acciones)} acciones` : state.account ? "0 acciones" : "—"),
    line("Acciones estimadas", a && p ? "≈ " + fmt.shares(a / p) : "—"), line("Comisión en la app (0.40 %)", a ? fmt.usd(fee) : "—"),
    line(side === "BUY" ? "Pagas en total" : "Recibes", a ? h("b", null, fmt.usd(side === "BUY" ? a + fee : a - fee), pen && h("small", null, ` ${fmt.pen((side === "BUY" ? a + fee : a - fee) * pen)}`)) : "—"));
}
async function review() {
  const amount = readNum($("amount"));
  if (!(amount >= 1)) { toast("Escribe un monto desde US$ 1.", "error"); $("amount").focus(); return; }
  const b = $("review"); b.disabled = true; b.textContent = "Comprobando con Wallbit…";
  await attempt(async () => {
    const t = await api("/api/w/orden", {symbol: state.symbol, side, amount});
    const real = WEB ? null : await api("/api/real/status").catch(() => null);
    confirmWindow(t, real);
  });
  ticket(amount);
}
function confirmWindow(t, real) {
  const buy = t.lado === "BUY";
  modal(`${buy ? "Comprar" : "Vender"} ${t.s}`, (body, w) => {
    const kv = (k, v) => h("div", null, h("dt", null, k), h("dd", null, v));
    const watchIt = () => { orders.unshift({id: crypto.randomUUID(), s: t.s, side: t.lado, usd: t.total, at: new Date().toISOString(), estado: "esperando"}); saveOrders(); dockTab = "ordenes"; dock(); w.close(); toast(`Haz la operación en Wallbit. Proofline la buscará en tu historial y la comprobará.`, "ok"); };
    const direct = real?.live && buy;  // clave con permiso de operar, solo en la edición local
    const word = h("input", {placeholder: "INVERTIR", autocomplete: "off", "aria-label": "Escribe INVERTIR para confirmar"});
    body.append(h("div", {class: "order-top"}, logo(t.s, 40), h("div", null, h("strong", null, fmt.usd(t.total)), h("span", null, `≈ ${fmt.shares(t.acciones)} acciones a ${fmt.usd(t.precio)}`))),
      h("ul", {class: "checks"}, t.controles.map(c => h("li", {class: c.ok ? "ok" : "bad"}, icon(c.ok ? "check" : "cross", 15), c.text))),
      h("dl", {class: "kv"}, kv("Precio oficial de Wallbit", fmt.usd(t.precio)), kv("Comisión en la app", fmt.usd(t.comision)), t.traspaso > 0 && kv("Pasa antes a inversión", fmt.usd(t.traspaso)), kv(buy ? "Pagas en total" : "Recibes", h("b", null, fmt.usd(t.desembolso)))),
      !t.abierta && h("p", {class: "note"}, icon("info", 15), `La bolsa está cerrada. Abre ${fmt.stamp(t.abre)}.`),
      t.ok ? direct ? h("form", {class: "confirm", onsubmit: e => { e.preventDefault(); send(t, word.value, w); }}, h("label", {class: "field"}, h("span", null, "Esto usa dinero real. Después Proofline vigila tu inversión y puede venderla si pierdes más de 5 %. Escribe INVERTIR para enviar."), word), h("button", {class: "btn wide buy", disabled: !t.abierta}, `Enviar orden de ${fmt.usd(t.total)}`))
        : h("div", {class: "confirm"}, h("p", {class: "mute"}, "Tu clave es de solo lectura: la operación la confirmas tú en la app de Wallbit y Proofline comprueba que salió bien."), h("a", {class: "btn wide primary", href: "https://wallbit.io/store", target: "_blank", rel: "noopener noreferrer"}, "Abrir Wallbit"), button("Comprobar mi operación", "btn wide ghost", watchIt))
        : h("p", {class: "note bad"}, icon("shield", 15), "Esta orden no pasó los controles. Cambia el monto o el activo."));
  });
}
async function send(t, word, w) {
  if (word.trim().toUpperCase() !== "INVERTIR") { toast("Escribe INVERTIR para confirmar.", "error"); return; }
  await attempt(async () => {
    const plan = await api("/api/real/analyze", {amount: t.desembolso, max_loss_pct: 5, allow_funding: true, symbol: t.s});
    if (plan.state !== "PLAN LISTO") throw new Error(plan.message);
    const r = await api("/api/real/arm", {plan: plan.plan.ticket.id, confirm: word});
    toast(r.message, "ok"); w.close(); dockTab = "ordenes"; dock();
  });
}
let skips = 0;
// Busca en el historial real de Wallbit la operación que dijiste que harías.
async function verifyOrders() {
  const waiting = orders.filter(o => o.estado === "esperando");
  const recent = waiting.some(o => Date.now() - new Date(o.at) < 18e5);
  if (!waiting.length || document.hidden || !state.account || (!recent && ++skips % 7)) return;
  let rows; try { rows = await api("/api/w/operaciones"); } catch { return; }
  for (const o of waiting) {
    const used = new Set(orders.map(x => x.tx)), found = rows.find(r => r.simbolo === o.s && r.lado === o.side && new Date(r.at) >= new Date(o.at) && r.estado === "COMPLETED" && !used.has(r.id) && Math.abs(r.usd - o.usd) <= Math.max(.1, o.usd * .15));
    if (found) { Object.assign(o, {estado: "comprobada", tx: found.id, real: found.usd, acciones: found.acciones, precio: found.precio}); toast(`Comprobado: ${o.side === "BUY" ? "compraste" : "vendiste"} ${fmt.usd(found.usd)} de ${o.s}.`, "ok"); loadAccount(true); }
    else if (Date.now() - new Date(o.at) > 864e5) o.estado = "sin encontrar";
  }
  saveOrders();
}

// ---------- tendencia y datos ----------
async function pulse() {
  const sym = state.symbol, box = $("pulse");
  box.replaceChildren(loading(3));
  await attempt(async () => {
    const d = await api("/api/t/pulso?s=" + encodeURIComponent(sym));
    if (sym !== state.symbol) return;
    box.replaceChildren(h("h2", null, "Tendencia técnica"), gauge(d.puntaje, d.etiqueta),
      h("ul", {class: "votes"}, d.indicadores.map(i => h("li", null, h("span", null, i.nombre), h("b", {class: i.voto > 0 ? "up" : i.voto < 0 ? "down" : ""}, i.voto > 0 ? "▲ " : i.voto < 0 ? "▼ " : "• ", i.valor)))),
      h("p", {class: "hint"}, "Describe el pasado reciente del precio. No es una recomendación."));
  }, box);
}
function facts() {
  const d = candles, span = d.max_52 - d.min_52, pos = span ? Math.max(0, Math.min(100, (d.p - d.min_52) / span * 100)) : 0;
  $("facts").replaceChildren(h("h2", null, "Rango de 52 semanas"), h("div", {class: "range52"}, h("div", null, h("i", {style: {left: pos + "%"}})), h("p", null, h("span", null, fmt.price(d.min_52)), h("span", null, fmt.price(d.max_52)))),
    h("p", {class: "hint"}, `Precio de Yahoo Finance, ${fmt.stamp(d.at)}. Puede tener 15 minutos de retraso.`));
}

// ---------- actividad ----------
export function dock() {
  const box = $("dock-body"); if (!box) return;
  for (const b of $("dock-tabs").children) b.setAttribute("aria-selected", String(b.dataset.k === dockTab));
  if (dockClean && dockTab !== "alertas") { dockClean(); dockClean = null; }
  if (!["alertas", "noticias", "empresa"].includes(dockTab)) box.dataset.for = "";
  const need = () => box.replaceChildren(state.linked ? empty("Wallbit no responde por ahora", state.accountError) : empty("Conecta tu cuenta de Wallbit", "Verás aquí tus datos reales.", button("Conectar", "btn primary small", () => emit("connect"))));
  if (dockTab === "posiciones") return state.account ? box.replaceChildren(positions()) : need();
  if (dockTab === "movimientos") return state.account ? box.replaceChildren(movesTable(state.account.movimientos)) : need();
  if (dockTab === "ordenes") return box.replaceChildren(ordersTable());
  if (dockTab === "alertas") { if (box.dataset.for === "alertas") return; box.dataset.for = "alertas"; box.replaceChildren(); dockClean = alertsPanel(box); return; }
  const sym = state.symbol;
  if (box.dataset.for === dockTab + sym && box.children.length) return;
  box.dataset.for = dockTab + sym; box.replaceChildren(loading(4));
  if (dockTab === "noticias") return attempt(async () => { const n = await api("/api/t/noticias?s=" + encodeURIComponent(sym)); if (dockTab === "noticias" && sym === state.symbol) box.replaceChildren(newsList(n)); }, box);
  attempt(async () => {
    let d; try { d = await api("/api/t/empresa?s=" + encodeURIComponent(sym)); } catch { d = null; }
    if (dockTab === "empresa" && sym === state.symbol) box.replaceChildren(companyCard(d, sym));
  }, box);
}
export function companyCard(d, sym) {
  if (!d || !d.informes.length) return empty(d ? "Sin informes propios" : "Los informes oficiales no están disponibles aquí", d ? "Es normal en ETF y en empresas de fuera de EE. UU." : "La SEC no responde a servidores en la nube. Ábrelos en su sitio.",
    h("a", {class: "btn ghost small", target: "_blank", rel: "noopener noreferrer", href: `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${encodeURIComponent(sym)}`}, "Ver en la SEC"));
  const years = [...new Set([...Object.keys(d.anual.ingresos), ...Object.keys(d.anual.utilidad)])].sort().slice(-6);
  return h("div", {class: "company"}, years.length > 0 && h("div", null, h("h3", null, "Ingresos y utilidad por año"), columns(years.map(y => ({name: y, values: [d.anual.ingresos[y], d.anual.utilidad[y]]})), [C.series[0], C.series[2]]), legend([{name: "Ingresos", color: C.series[0]}, {name: "Utilidad", color: C.series[2]}, ...(years.some(y => d.anual.utilidad[y] < 0) ? [{name: "Pérdida", color: C.down}] : [])])),
    h("div", null, h("h3", null, "Informes ante la SEC"), h("ul", {class: "rows"}, d.informes.slice(0, 8).map(f => h("li", null, h("b", null, f.tipo), h("span", {class: "mute"}, fmt.date(f.fecha)), h("a", {href: f.u, target: "_blank", rel: "noopener noreferrer"}, "Abrir"))))));
}
export function positions() {
  const a = state.account, rows = a.posiciones;
  if (!rows.length) return empty("Todavía no tienes inversiones", `Tienes ${fmt.usd(free())} para empezar. Tus posiciones aparecerán aquí con su ganancia.`);
  return h("div", {class: "table-wrap"}, h("table", null, h("thead", null, h("tr", null, ["Activo", "Acciones", "Precio", "Costo", "Valor", "Ganancia"].map(t => h("th", {scope: "col"}, t)))),
    h("tbody", null, rows.map(p => h("tr", {onclick: () => select(p.s)}, h("td", null, h("span", {class: "cell-asset"}, logo(p.s, 24, p.logo), h("b", null, p.s))), h("td", null, fmt.shares(p.acciones)), h("td", null, fmt.usd(p.p)), h("td", null, fmt.usd(p.costo)), h("td", null, fmt.usd(p.valor)), h("td", {class: tone(p.ganancia || 0)}, p.ganancia == null ? "—" : `${fmt.usd(p.ganancia)} (${fmt.pct(p.ganancia_pct)})`))))));
}
const KIND = {ADJUSTMENT_IN: "Abono", ADJUSTMENT_OUT: "Cargo", TRADE: "Operación", DEPOSIT: "Depósito", WITHDRAWAL: "Retiro", DEPOSIT_INVESTMENT: "Paso a inversión", WITHDRAWAL_INVESTMENT: "Retiro de inversión", CARD_SPENT: "Compra con tarjeta", WALLET_DEPOSIT: "Depósito cripto"};
const STATE = {COMPLETED: "Completado", PENDING: "Pendiente", REJECTED: "Rechazado", FAILED: "Fallido", CANCELLED: "Cancelado"};
export function movesTable(rows) {
  if (!rows.length) return empty("Sin movimientos todavía");
  return h("div", {class: "table-wrap"}, h("table", null, h("thead", null, h("tr", null, ["Fecha", "Movimiento", "Detalle", "Monto", "Estado"].map(t => h("th", {scope: "col"}, t)))),
    h("tbody", null, rows.map(m => h("tr", null, h("td", null, fmt.stamp(m.at)), h("td", null, KIND[m.tipo] || String(m.tipo || "").replaceAll("_", " ").toLowerCase()), h("td", null, m.simbolo ? `${m.lado === "BUY" ? "Compra" : "Venta"} de ${m.simbolo}` : m.de === m.a ? m.a : `${m.de || ""} a ${m.a || ""}`), h("td", null, h("b", null, fmt.price(m.entra ?? m.sale)), " ", m.a || m.de), h("td", null, h("span", {class: "state " + (m.estado === "COMPLETED" ? "ok" : "")}, STATE[m.estado] || m.estado)))))));
}
function ordersTable() {
  if (!orders.length) return empty("Sin órdenes en curso", "Al revisar una compra y pulsar «Comprobar mi operación», Proofline la sigue hasta encontrarla en tu historial real.");
  const L = {esperando: ["Buscándola en Wallbit", ""], comprobada: ["Comprobada", "ok"], "sin encontrar": ["No apareció", "bad"]};
  return h("ul", {class: "rows"}, orders.map(o => h("li", null, logo(o.s, 26), h("span", null, h("b", null, `${o.side === "BUY" ? "Compra" : "Venta"} de ${o.s}`), ` ${fmt.usd(o.real ?? o.usd)}${o.acciones ? `, ${fmt.shares(o.acciones)} acciones` : ""}`, h("small", {class: "mute"}, ` ${fmt.stamp(o.at)}`)), h("span", {class: "state " + L[o.estado][1]}, L[o.estado][0]), button(icon("close", 13), "win-btn", () => { orders.splice(orders.indexOf(o), 1); saveOrders(); }, {"aria-label": "Quitar de la lista"}))));
}
export function show() { requestAnimationFrame(() => chart?.place()); poll(); }
