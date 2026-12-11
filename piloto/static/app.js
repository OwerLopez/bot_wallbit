"use strict";

const token = document.querySelector("meta[name=token]").content;
const $ = id => document.getElementById(id);
const svgNS = "http://www.w3.org/2000/svg";
const usd = new Intl.NumberFormat("es-PE", {style: "currency", currency: "USD"});
const pen = new Intl.NumberFormat("es-PE", {style: "currency", currency: "PEN"});
const numerals = new Intl.NumberFormat("es-PE", {maximumFractionDigits: 8});
const times = new Intl.DateTimeFormat("es-PE", {dateStyle: "short", timeStyle: "short", timeZone: "America/Lima"});
const chartDates = new Intl.DateTimeFormat("es-PE", {day: "numeric", month: "short", timeZone: "UTC"});
const names = {probe: "Compra de prueba", main: "Compra principal", exit: "Venta", fund: "Traspaso", manual: "Compra en Wallbit", manual_exit: "Venta externa"};
const states = {SENDING: "Enviando", ACCEPTED: "Aceptada", WAITING: "En espera", PARTIAL: "Parcial", UNKNOWN: "Por conciliar", DIVERGENT: "Con diferencias", FILLED: "Ejecutada", REJECTED: "Rechazada", CANCELLED: "Cancelada", EXPIRED: "Vencida"};
const alertStates = ["ERROR", "REVISAR", "PLAN RECHAZADO", "CONFIRMAR DE NUEVO", "VIGILANCIA INTERRUMPIDA", "VENDE AHORA"];
const rendered = new Map();
const drafts = {sim: {amount: 25, max_loss_pct: 4, allow_funding: true, text: ""}, real: {amount: 25, max_loss_pct: 4, allow_funding: false, text: ""}};
let mode = "sim", state, generation = 0, busy = false, polling = false, clockOffset = 0;
let watched = "", reviewed = "", reviewedInput = "", costTimer, costVersion = 0;
let market = [], symbol = "", range = 20, chart, marketBusy = false;
let receipt, receiptKey = "", receiptBusy = false;

function element(tag, label, className) {
  const item = document.createElement(tag);
  if (label != null) item.textContent = label;
  if (className) item.className = className;
  return item;
}
function vector(tag, attrs) {
  const item = document.createElementNS(svgNS, tag);
  for (const [key, value] of Object.entries(attrs)) item.setAttribute(key, value);
  return item;
}
function text(id, value) {
  const next = String(value ?? "");
  if ($(id).textContent !== next) $(id).textContent = next;
}
function show(id, on) { $(id).hidden = !on; }
function numeric(v) { return v != null && Number.isFinite(Number(v)); }
function money(v, currency = usd) { return numeric(v) ? currency.format(Number(v)) : "—"; }
function number(v) { return numeric(v) ? numerals.format(Number(v)) : "—"; }
function pct(v, signed = false) {
  return numeric(v) ? (signed && v > 0 ? "+" : "") + number(Math.round(Number(v) * 100) / 100) + " %" : "—";
}
function date(v) { return Number.isFinite(Date.parse(v)) ? times.format(Date.parse(v)) + " (Lima)" : "—"; }
function rows(target, pairs) {
  target.replaceChildren(...pairs.flatMap(([key, val]) => [element("dt", key), element("dd", val ?? "—")]));
}
function changed(key, data, draw) {
  const fingerprint = JSON.stringify(data);
  if (rendered.get(key) === fingerprint) return;
  rendered.set(key, fingerprint);
  draw();
}
function error(message = "", id = "action-error") {
  text(id, message);
  show(id, Boolean(message));
}
async function request(path, body, blob = false) {
  const response = await fetch(path, {
    method: body === undefined ? "GET" : "POST", cache: "no-store",
    headers: {"X-Piloto-Token": token, ...(body === undefined ? {} : {"Content-Type": "application/json"})},
    body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(105000)
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : "No se pudo completar la acción en el panel.");
  }
  return blob ? response.blob() : response.json();
}
function form() {
  return {amount: Number($("amount").value), max_loss_pct: Number($("loss").value),
    allow_funding: $("fund").checked, text: $("mandate-note").value};
}
function gate() {
  const s = state;
  const reviewing = s?.state === "PLAN LISTO" && Boolean(s.plan?.ticket);
  const left = Math.max(0, Math.ceil((Date.parse(s?.plan?.ticket?.vence) - Date.now() - clockOffset) / 1000)) || 0;
  const ready = reviewing && left > 0 && !busy && !s.running && !s.paused &&
    reviewed === s.plan.ticket.id && reviewedInput === JSON.stringify(form());
  const manual = mode === "real" && !s?.live;
  show("plan-expires", reviewing);
  if (reviewing) {
    text("plan-expires", left ? "Vence en " + Math.floor(left / 60) + ":" + String(left % 60).padStart(2, "0") : "Plan vencido");
    $("plan-expires").dataset.tone = left > 20 ? "ok" : "warn";
  }
  show("confirm-actions", reviewing);
  show("confirm-label", reviewing && mode === "real" && !manual);
  show("execute", reviewing && !manual);
  show("assist", reviewing && manual);
  $("execute").disabled = !ready || (mode === "real" && (!s.market_open || $("real-confirm").value.trim().toUpperCase() !== "INVERTIR"));
  $("assist").disabled = !ready || !s.linked;
  $("analyze").disabled = !s || busy || s.running || s.holding || Boolean(s.open?.length) || (mode === "real" && !s.account?.ok);
  $("pause").disabled = !s || busy;
  $("stop").disabled = !s || busy || !(s.running || s.armed || s.watch?.on);
  $("sell").disabled = !s || busy || !s.market_open || Boolean(s.open?.length);
  for (const id of ["mode-sim", "mode-real", "reset", "connect-submit", "disconnect"]) $(id).disabled = busy;
}
function stage(s, ops) {
  const done = ops.some(i => i.side !== "FUND" && i.result?.verified && i.state !== "DIVERGENT");
  const current = done ? "verify" : s.armed || s.open?.length ? "execute" : s.plan?.ticket ? "review" : "plan";
  for (const step of ["plan", "review", "execute", "verify"]) {
    if (step === current) $("step-" + step).setAttribute("aria-current", "step");
    else $("step-" + step).removeAttribute("aria-current");
  }
}
function drawPlan(plan) {
  const target = $("plan-details");
  if (!plan?.ticket) {
    target.replaceChildren(element("p", "El activo, el desembolso máximo y la evidencia de la decisión aparecerán aquí.", "muted"));
    return;
  }
  const t = plan.ticket;
  const d = plan.decision;
  const list = element("dl", null, "data-list");
  rows(list, [["Activo", t.simbolo], ["Orden", t.tipo === "MARKET" ? "A mercado" : t.tipo], ["Precio orientativo", money(t.precio)],
    ["Importe", money(t.total)], ["Comisión estimada", money(t.comision)], ["Desembolso previsto", money(t.desembolso)],
    ["Traspaso previo", money(t.traspaso)], ["Plan", t.id]]);
  const details = element("details", null, "field-details");
  details.open = Boolean(target.querySelector("details")?.open);
  details.append(element("summary", "Decisión y controles"));
  if (d?.razon) details.append(element("p", (d.fuente || "Decisión") + " · " + d.razon, "small"));
  if (d?.en_contra) details.append(element("p", d.en_contra, "small muted"));
  const checks = element("ul", null, "plain-list");
  for (const c of plan.verdict?.checks || []) checks.append(element("li", (c.ok ? "Aprobado · " : "Atención · ") + c.text));
  details.append(checks);
  target.replaceChildren(list, details);
}
function allOperations(s) {
  const result = new Map((s.intents || []).map(i => [i.id, i]));
  for (const i of s.open || []) if (!result.has(i.id)) result.set(i.id, i);
  return [...result.values()];
}
function drawOperations(ops) {
  const target = $("operations");
  const expanded = new Set([...target.querySelectorAll("details[open]")].map(d => d.dataset.id));
  const focus = target.contains(document.activeElement) && document.activeElement.closest("details")?.dataset.id;
  if (!ops.length) {
    target.replaceChildren(element("p", "Las operaciones aparecerán al ejecutar un plan.", "muted"));
    return;
  }
  target.replaceChildren(...ops.map(i => {
    const r = i.result || {};
    const details = element("details", null, "operation");
    details.dataset.id = i.id;
    details.open = expanded.has(i.id);
    details.append(element("summary", (names[i.kind] || i.kind) + " · " + i.symbol + " · " + (states[i.state] || i.state)));
    const list = element("dl", null, "data-list");
    rows(list, [["Fecha", date(i.created)], ["Referencia", r.uuid || "Pendiente"], ["Importe registrado", money(r.usd)],
      ["Acciones", number(r.shares)], ["Comisión", money(r.fee)]]);
    details.append(list);
    if (r.error) details.append(element("p", r.error, "small muted"));
    const evidence = element("ul", null, "plain-list");
    for (const f of r.evidence || []) {
      const line = element("li", null, "evidence-line");
      const check = element("b", f.campo + " · " + (f.ok == null ? "Sin dato" : f.ok ? "Coincide" : "Diferencia"));
      check.dataset.ok = String(f.ok);
      line.append(check, element("span", "Esperado: " + (f.esperado ?? f.aprobado ?? "—")),
        element("span", "Informado: " + (f.wallbit ?? "—"), "muted"));
      evidence.append(line);
    }
    if (evidence.children.length) details.append(evidence);
    return details;
  }));
  if (focus) [...target.children].find(d => d.dataset.id === focus)?.querySelector("summary")?.focus({preventScroll: true});
}

function overview(s) {
  const a = s.account || {};
  const ops = s.open?.length || 0;
  const positions = Object.entries(a.holdings || {}).filter(([, qty]) => Number(qty) > 0);
  const quoted = positions.flatMap(([ticker, qty]) => {
    const last = s.position?.symbol === ticker ? s.position.price : market.find(item => item.symbol === ticker)?.price;
    return Number(last) > 0 ? [Number(last) * Number(qty)] : [];
  });
  text("metric-cash", a.ok ? money(a.invest_cash) : "—");
  text("metric-cash-note", a.ok ? "Saldo de inversión" : "Cuenta sin datos");
  text("metric-checking", a.ok ? money(a.checking) : "—");
  text("metric-env", mode === "sim" ? "Dinero ficticio" : "USD · Wallbit");
  text("metric-value", a.ok && (quoted.length || !positions.length) ? money(quoted.reduce((x, y) => x + y, 0)) : "—");
  const counted = positions.length === 1 ? "1 posición" : positions.length + " posiciones";
  text("metric-value-note", !a.ok ? "Cuenta sin datos" : quoted.length < positions.length ? quoted.length + " de " + positions.length + " posiciones con precio" : counted + " · estimación");
  text("metric-orders", ops);
  text("metric-reserved", ops ? money(s.reserved) + " de nominal pendiente" : "Sin pendientes");
  const news = s.plan?.titulares || [];
  changed("news", news, () => {
    $("news-list").replaceChildren(...news.map(title => element("li", title)));
    show("desk-news", Boolean(news.length));
  });
}
function connectionBadge(s) {
  const control = $("connect-open");
  control.dataset.linked = String(Boolean(s.linked && s.account?.ok));
  text("connect-label", s.demo ? "Demostración local" : s.linked && s.account?.ok ? "Wallbit conectado" : "Conectar Wallbit");
}
function render(s) {
  if (s.mode !== mode) return;
  state = s;
  if (Date.parse(s.now)) clockOffset = Date.parse(s.now) - Date.now();
  const a = s.account || {};
  const p = s.position || {};
  const w = s.watch || {};
  text("engine-state", s.state);
  text("engine-message", s.message);
  $("engine-message").title = s.message || "";
  $("engine-status").dataset.tone = alertStates.includes(s.state) ? "error" : s.state === "INVERTIDO" ? "ok" : s.paused ? "warn" : "";
  $("amount").max = s.hard_cap || 100;
  text("market-session", mode === "sim" ? "Sesión simulada" : s.market_open ? "Bolsa abierta" : "Bolsa cerrada");
  $("market-session").closest(".sidebar-session").dataset.open = String(Boolean(s.market_open && mode === "real"));
  text("session-caption", mode === "sim" ? "Horario de la práctica" : "Ventana de Nueva York");
  $("market-session").title = mode === "real" && s.next_open ? "Próxima ventana: " + date(s.next_open) : "";
  text("account-tag", mode === "sim" ? "Dinero ficticio" : a.ok ? "Vinculada" : "Sin conexión");
  rows($("account-details"), a.ok ? [["Efectivo en inversión", money(a.invest_cash)], ["Cuenta corriente", money(a.checking)], ["Nominal pendiente", money(s.reserved)]]
    : [["Cuenta", a.error || "Consultando cuenta"]]);
  changed("holdings", a.holdings, () => $("holdings").replaceChildren(...Object.entries(a.holdings || {}).map(([ticker, qty]) => element("li", ticker + " · " + number(qty) + " acciones"))));
  show("position-box", Boolean(p.symbol));
  show("empty-position", !p.symbol);
  if (p.symbol) rows($("position-details"), [["Activo", p.symbol], ["Acciones", number(p.shares)], ["Invertido", money(p.cost)], ["Valor estimado", money(p.value)],
    ["Variación", pct(p.pnl_pct, true)], ["Umbral", pct(p.stop_pct)], ["Última lectura", date(p.price_at)]]);
  text("watch-tag", w.on ? "Activa" : s.state === "VIGILANCIA INTERRUMPIDA" ? "Interrumpida" : "Inactiva");
  $("watch-tag").dataset.tone = w.on ? "ok" : s.state === "VIGILANCIA INTERRUMPIDA" ? "error" : "warn";
  text("watch-note", s.paused ? "Las nuevas órdenes están pausadas. La vigilancia sigue si hay posición y datos."
    : w.on ? "El servicio vigila el umbral mientras esté encendido."
    : s.state === "VIGILANCIA INTERRUMPIDA" ? s.message : "La vigilancia aparece al confirmar una posición.");
  rows($("watch-details"), [["Última cotización", date(w.price_at)], ["Estado desde", date(w.since)],
    ["Bitácora", s.chain_ok ? "Integridad local comprobada" : "Requiere revisión"]]);
  text("pause", s.paused ? "Reanudar órdenes" : "Pausar órdenes");
  $("pause").setAttribute("aria-pressed", String(Boolean(s.paused)));
  show("sell", Boolean(s.holding && s.live));
  text("sell", mode === "sim" ? "Vender en simulación" : "Vender posición en Wallbit");
  show("divergences", Boolean(s.divergences?.length));
  changed("differences", s.divergences, () => $("divergences").replaceChildren(...(s.divergences || []).map(d => element("li", d.text + " · " + date(d.ts)))));
  const planId = s.plan?.ticket?.id || "";
  if (planId !== watched) {
    watched = planId;
    $("real-confirm").value = "";
    scheduleCost(0);
  }
  changed("plan", s.plan, () => drawPlan(s.plan));
  const ops = allOperations(s);
  show("orders-count", Boolean(ops.length));
  text("orders-count", ops.length);
  changed("operations", ops, () => drawOperations(ops));
  changed("activity", s.events, () => $("events").replaceChildren(...(s.events || []).map(e => {
    const li = element("li");
    const time = element("time", date(e.ts));
    if (e.ts) time.dateTime = e.ts;
    li.append(time, element("span", e.text));
    return li;
  })));
  $("csv").disabled = false;
  $("connect-open").disabled = Boolean(s.demo);
  $("mode-real").hidden = Boolean(s.demo);
  if (mode === "real" || s.demo) connectionBadge(s);
  overview(s);
  stage(s, ops);
  gate();
  updateReceipt(ops, s);
  document.dispatchEvent(new Event("proofline:state"));
}
async function refresh() {
  if (polling || busy) return;
  polling = true;
  const target = mode;
  const version = generation;
  try {
    const data = await request("/api/" + target + "/status");
    if (target === mode && version === generation && !busy) render(data);
  } catch (_) {
    if (target !== mode || version !== generation || busy) return;
    state = null;
    $("engine-status").dataset.tone = "error";
    text("engine-state", "Panel sin conexión");
    text("engine-message", "Los datos visibles pueden estar desactualizados.");
    gate();
  } finally {
    polling = false;
    if (target !== mode) refresh();
  }
}
async function act(task, field = "action-error") {
  if (busy) return;
  busy = true;
  generation++;
  error("", field);
  gate();
  try { await task(); }
  catch (exc) { error(exc.message || "No se pudo completar la acción.", field); }
  finally { busy = false; gate(); }
}
function changeMode(next) {
  if (busy || next === mode) return;
  drafts[mode] = form();
  mode = next;
  const d = drafts[next];
  $("amount").value = d.amount;
  $("loss").value = d.max_loss_pct;
  $("fund").checked = d.allow_funding;
  $("mandate-note").value = d.text;
  generation++;
  rendered.clear();
  state = receipt = null;
  receiptKey = watched = reviewed = reviewedInput = "";
  $("real-confirm").value = "";
  $("mode-banner").dataset.mode = next;
  const sim = next === "sim";
  $("mode-sim").setAttribute("aria-pressed", String(sim));
  $("mode-real").setAttribute("aria-pressed", String(!sim));
  text("mode-label", sim ? "Simulación · dinero ficticio" : "Wallbit real");
  text("mode-description", sim ? "Puedes practicar sin conectar tu cuenta." : "Los saldos corresponden a tu cuenta. Revisa los permisos antes de confirmar.");
  text("step-name", sim ? "Operar" : "Wallbit");
  text("fund-label", sim ? "Permitir traspaso de saldo ficticio a inversión" : "Permitir traspaso desde la cuenta corriente");
  text("analyze", sim ? "Simular operación ↗" : "Analizar con Wallbit ↗");
  text("execute", sim ? "Ejecutar en simulación" : "Confirmar orden real");
  text("engine-state", "Consultando entorno");
  text("engine-message", "");
  for (const id of ["account-details", "holdings", "position-details", "watch-details", "divergences", "events", "news-list"]) $(id).replaceChildren();
  for (const id of ["position-box", "orders-count", "divergences", "desk-news", "sell"]) show(id, false);
  show("empty-position", true);
  for (const id of ["metric-cash", "metric-checking", "metric-value", "metric-orders"]) text(id, "—");
  for (const id of ["metric-cash-note", "metric-env", "metric-value-note", "metric-reserved", "market-session", "watch-tag", "watch-note"]) text(id, "Por consultar");
  text("account-tag", sim ? "Simulación" : "Wallbit");
  show("sim-settings-open", sim);
  $("csv").disabled = true;
  error();
  stage({}, []);
  drawPlan(null);
  drawOperations([]);
  drawSeal();
  gate();
  document.dispatchEvent(new Event("proofline:state"));
  scheduleCost(0);
  refresh();
}
function scheduleCost(delay = 300) {
  clearTimeout(costTimer);
  const version = ++costVersion;
  costTimer = setTimeout(async () => {
    const amount = Number($("amount").value);
    if (!(amount >= 1) || !Number.isFinite(amount)) {
      rows($("cost-details"), [["Estimación", "Ingresa al menos US$1"]]);
      return;
    }
    try {
      const c = await request("/api/cost?amount=" + encodeURIComponent(amount));
      if (version !== costVersion) return;
      const rate = Number(c.pen?.rate);
      rows($("cost-details"), [["Comisión de entrada en app", money(c.fee_app)], ["Comisión de entrada API", money(c.fee_api)],
        ["Desembolso en app (USD)", money(c.out)], ["Desembolso estimado (PEN)", rate > 0 ? money(c.out * rate, pen) : "Sin cotización"],
        ["Equilibrio ida y vuelta (app)", pct(c.even_pct)]]);
      text("cost-note", rate > 0 ? "Cambio Wallbit · " + number(rate) + " PEN/USD · " + date(c.pen.at) : "Conecta Wallbit para consultar el cambio de referencia.");
    } catch (_) {
      if (version === costVersion) rows($("cost-details"), [["Estimación", "Servicio temporalmente sin datos"]]);
    }
  }, delay);
}

function logo(asset) {
  const fallback = element("span", asset.symbol.slice(0, 4), "asset-logo fallback");
  fallback.setAttribute("aria-hidden", "true");
  if (!asset.logo) return fallback;
  try {
    const url = new URL(asset.logo);
    if (url.origin !== "https://static.atomicvest.com") return fallback;
    const img = element("img", null, "asset-logo");
    img.alt = "";
    img.loading = "lazy";
    img.addEventListener("error", () => img.replaceWith(fallback), {once: true});
    img.src = url.href;
    return img;
  } catch (_) { return fallback; }
}
function closes(values) { return (Array.isArray(values) ? values : []).map(Number).filter(value => value > 0 && Number.isFinite(value)); }
function points(data, x0, x1, y0, y1) {
  const min = Math.min(...data), max = Math.max(...data);
  return data.map((v, i) => [x0 + (x1 - x0) * i / (data.length - 1), max === min ? (y0 + y1) / 2 : y1 - (y1 - y0) * (v - min) / (max - min)]);
}
function path(coords) { return coords.map(([x, y]) => x.toFixed(2) + "," + y.toFixed(2)).join(" "); }
function miniature(data) {
  if (data.length < 2) return null;
  const tone = data.at(-1) < data[0] ? " is-down" : "";
  const graph = vector("svg", {viewBox: "0 0 240 46", preserveAspectRatio: "none", class: "sparkline" + tone, "aria-hidden": "true"});
  graph.append(vector("polyline", {points: path(points(data, 3, 237, 4, 42))}));
  return graph;
}
function sessionLabel(d) {
  const timestamp = Date.parse(d);
  return Number.isFinite(timestamp) ? chartDates.format(timestamp) : "";
}
function watchlist() {
  const target = $("watchlist");
  const active = target.contains(document.activeElement) && document.activeElement.dataset.symbol;
  const data = market.length ? market : (state?.symbols || ["SPY", "QQQ", "SGOV"]).map(symbol => ({symbol}));
  target.replaceChildren(...data.map(asset => {
    const button = element("button", null, "watch-asset");
    button.type = "button";
    button.dataset.symbol = asset.symbol;
    button.setAttribute("aria-pressed", String(symbol === asset.symbol));
    const label = element("span");
    label.append(element("strong", asset.symbol), element("small", money(asset.price)));
    button.append(logo(asset), label);
    const spark = miniature(closes(asset.serie).slice(-16));
    if (spark) button.append(spark);
    return button;
  }));
  if (active) [...target.children].find(btn => btn.dataset.symbol === active)?.focus({preventScroll: true});
}
function chartPoint() {
  if (!chart) return;
  const idx = Number($("chart-slider").value) - 1;
  const [x, y] = chart.coords[idx];
  chart.line.setAttribute("x1", x);
  chart.line.setAttribute("x2", x);
  chart.marker.setAttribute("cx", x);
  chart.marker.setAttribute("cy", y);
  const dt = sessionLabel(chart.dates[idx]);
  const label = "Cierre " + (idx + 1) + " de " + chart.data.length + " · " + money(chart.data[idx]) + (dt ? " · " + dt : "");
  $("chart-slider").setAttribute("aria-valuetext", label);
  text("chart-point", label);
}
function drawChart() {
  const asset = market.find(item => item.symbol === symbol);
  const data = closes(asset?.serie).slice(-range);
  const dates = Array.isArray(asset?.serie_fechas) && asset.serie_fechas.length === asset.serie?.length && closes(asset.serie).length === asset.serie.length
    ? asset.serie_fechas.slice(-range) : [];
  const signals = asset?.signals || {};
  const momentum = signals.momento_20d_pct;
  rows($("signal-details"), [["Variación de 20 sesiones", pct(momentum, true)],
    ["Volatilidad anual", pct(signals.volatilidad_anual_pct)], ["Caída desde máximo", pct(signals.caida_desde_maximo_pct)]]);
  text("chart-asset", asset?.name && asset.name !== symbol ? symbol + " · " + asset.name : symbol || "Activo seleccionado");
  text("chart-price", money(asset?.price));
  text("chart-source", asset?.price ? "Precio: " + asset.source + " · Cierres diarios: Yahoo Finance." : "Cotización temporalmente sin datos.");
  const change = data.length > 1 ? (data.at(-1) / data[0] - 1) * 100 : null;
  show("chart-change", change !== null);
  show("chart-inspect", data.length > 1);
  for (const btn of $("chart-ranges").querySelectorAll("button")) btn.setAttribute("aria-pressed", String(Number(btn.dataset.range) === range));
  if (data.length < 2) {
    chart = null;
    $("chart").replaceChildren(element("p", "Sin suficientes cierres para graficar.", "muted"));
    rows($("chart-details"), [["Fuente", asset?.source || "Sin datos"]]);
    return;
  }
  text("chart-change", pct(change, true) + " en " + data.length + " cierres");
  $("chart-change").dataset.tone = change >= 0 ? "ok" : "error";
  const left = 8, right = 588, top = 14, bottom = 205;
  const coords = points(data, left, right, top, bottom);
  const graph = vector("svg", {viewBox: "0 0 660 228", preserveAspectRatio: "none", role: "img", "aria-label": "Cierres diarios de " + symbol});
  const defs = vector("defs", {});
  const gradient = vector("linearGradient", {id: "chart-area", x1: "0%", y1: "0%", x2: "0%", y2: "100%"});
  gradient.append(vector("stop", {offset: 0, "stop-color": "#5bd0ed", "stop-opacity": ".46"}), vector("stop", {offset: 1, "stop-color": "#20385a", "stop-opacity": ".07"}));
  defs.append(gradient);
  graph.append(defs);
  const high = Math.max(...data), low = Math.min(...data);
  for (let tick = 0; tick < 5; tick++) {
    const y = top + tick * (bottom - top) / 4;
    graph.append(vector("line", {x1: left, y1: y, x2: right, y2: y, class: "grid-line"}));
    const value = vector("text", {x: 600, y: y + 3});
    value.textContent = number(Math.round((high - (high - low) * tick / 4) * 100) / 100);
    graph.append(value);
  }
  const steps = Math.min(5, data.length - 1);
  for (let tick = 0; tick <= steps; tick++) {
    const index = Math.round(tick * (data.length - 1) / steps);
    const [x] = coords[index];
    graph.append(vector("line", {x1: x, y1: top, x2: x, y2: bottom, class: "grid-line"}));
    const label = vector("text", {x, y: 222, "text-anchor": tick === 0 ? "start" : tick === steps ? "end" : "middle"});
    label.textContent = sessionLabel(dates[index]) || String(index + 1);
    graph.append(label);
  }
  graph.append(vector("polygon", {points: left + "," + bottom + " " + path(coords) + " " + right + "," + bottom, class: "area"}),
    vector("polyline", {points: path(coords), class: "line", pathLength: 100, "data-animate": ""}));
  const line = vector("line", {y1: top, y2: bottom, class: "crosshair"});
  const marker = vector("circle", {r: 4, class: "marker"});
  graph.append(line, marker);
  $("chart").replaceChildren(graph);
  chart = {coords, data, dates, line, marker};
  const slider = $("chart-slider");
  slider.max = String(data.length);
  slider.value = String(data.length);
  chartPoint();
  rows($("chart-details"), [["Máximo del tramo", money(high)], ["Mínimo del tramo", money(low)], ["Último cierre de la serie", money(data.at(-1))],
    ["Hora de fuente secundaria", date(asset.second?.at)]]);
  graph.addEventListener("pointermove", event => {
    if (event.pointerType === "touch") return;
    const matrix = graph.getScreenCTM();
    if (!matrix) return;
    const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
    slider.value = String(Math.max(1, Math.min(data.length, 1 + Math.round((point.x - left) / (right - left) * (data.length - 1)))));
    chartPoint();
  });
}
async function loadMarket() {
  if (marketBusy) return;
  marketBusy = $("refresh-market").disabled = true;
  try {
    market = await request("/api/market");
    if (!market.some(item => item.symbol === symbol)) symbol = market[0]?.symbol || "";
    text("desk-session", market.some(item => item.price) ? "Precios de referencia" : "Precios no disponibles");
    changed("chart-prices", market, () => { watchlist(); drawChart(); });
    if (state) overview(state);
    changed("market", market, () => {
      $("market-list").replaceChildren(...market.map(asset => {
        const card = element("article", null, "panel market-card");
        const header = element("header");
        header.append(logo(asset), element("h3", asset.symbol));
        card.append(header, element("p", asset.name !== asset.symbol ? asset.name : asset.exchange || asset.symbol),
          element("strong", money(asset.price)));
        const graph = miniature(closes(asset.serie).slice(-40));
        if (graph) card.append(graph);
        card.append(element("p", asset.price ? "Precio de " + asset.source : "Precio no disponible", "small muted"));
        if (asset.about) {
          const detail = element("details", null, "field-details");
          detail.append(element("summary", "Ficha del activo"), element("p", asset.about, "about"));
          card.append(detail);
        }
        const select = element("button", "Ver en gráfico", "button quiet");
        select.type = "button";
        select.addEventListener("click", () => {
          symbol = asset.symbol;
          watchlist();
          drawChart();
          $("market-dialog").close();
        });
        card.append(select);
        return card;
      }));
      if (!market.length) $("market-list").append(element("p", "No hay instrumentos disponibles.", "muted"));
    });
  } catch (_) {
    text("desk-session", "Mercado sin conexión");
    if (!market.length) $("market-list").replaceChildren(element("p", "Mercado sin conexión. Usa Actualizar para reintentar.", "muted"));
  } finally { marketBusy = $("refresh-market").disabled = false; }
}
function drawSeal() {
  const evidence = receipt?.inversion_verificada || receipt?.simulacion_verificada;
  const digest = /^[a-f0-9]{64}$/i.test(receipt?.huella_local || "") ? receipt.huella_local : "";
  const flag = evidence && receipt.integridad_local && digest ? "verified" : receipt?.operaciones?.length ? "review" : "waiting";
  $("seal").dataset.seal = flag;
  text("seal-state", flag === "verified" ? (mode === "sim" ? "Ejecución simulada verificada · dinero ficticio" : "Ejecución verificada con datos de Wallbit")
    : flag === "review" ? "Recibo disponible · requiere revisión" : "En espera de una ejecución verificable.");
  show("seal-hash", Boolean(digest));
  text("seal-hash", digest);
  $("print-receipt").disabled = !receipt?.operaciones?.length;
  const paths = [];
  for (let j = 0; j < 11; j++) {
    const seed = digest ? parseInt(digest.slice(j * 4, j * 4 + 4), 16) : j * 1117;
    const radius = 18 + j * 4.8;
    let d = "";
    for (let k = 0; k <= 90; k++) {
      const theta = -.7 + (seed % 19) / 44 + k * (.054 + (seed % 5) / 600);
      const r = radius + Math.sin(theta * 3 + (seed % 31) / 10) * (2 + seed % 5);
      d += (k ? "L" : "M") + (100 + Math.cos(theta) * r).toFixed(2) + " " + (100 + Math.sin(theta) * r).toFixed(2);
    }
    paths.push(vector("path", {d}));
  }
  $("seal-lines").replaceChildren(...paths);
}
async function updateReceipt(ops, s) {
  const relevant = ops.filter(i => i.side !== "FUND" && i.result?.shares);
  if (!relevant.length) {
    if (receipt) { receipt = null; receiptKey = ""; drawSeal(); }
    return;
  }
  const key = JSON.stringify([mode, s.mandate?.id, s.chain_ok, relevant, s.divergences]);
  if (key === receiptKey || receiptBusy) return;
  const current = mode;
  const id = s.mandate?.id;
  receiptBusy = true;
  try {
    const data = await request("/api/" + current + "/receipt");
    if (mode === current && state?.mandate?.id === id && data.mandato?.id === id) {
      receiptKey = key;
      receipt = data;
      drawSeal();
    }
  } catch (_) { text("seal-state", "Recibo temporalmente no disponible."); }
  finally { receiptBusy = false; }
}
function printReceipt() {
  if (!receipt?.operaciones?.length) return;
  const r = receipt;
  const list = element("dl", null, "data-list");
  rows(list, [["Generado", date(r.generado)], ["Mandato", r.mandato?.id], ["Plan", r.plan_aprobado?.id], ["Integridad local", r.integridad_local ? "Comprobada" : "Requiere revisión"]]);
  const operations = r.operaciones.map(op => {
    const section = element("section");
    const data = element("dl", null, "data-list");
    rows(data, [["Estado", states[op.estado] || op.estado], ["Verificada", op.verificada ? "Sí" : "Pendiente"], ["Referencia", op.transaccion_wallbit],
      ["Importe", money(op.usd)], ["Acciones", number(op.acciones)], ["Comisión", money(op.comision_usd)],
      ["Efectivo antes y después", money(op.efectivo_antes) + " / " + money(op.efectivo_despues)], ["Fecha", date(op.fecha)]]);
    section.append(element("h2", (names[op.tipo] || op.tipo) + " · " + op.simbolo), data);
    for (const e of op.evidencia || []) section.append(element("div", e.campo + " · " + (e.ok == null ? "Sin dato" : e.ok ? "Coincide" : "Requiere revisión"), "small"));
    if (op.nota) section.append(element("p", op.nota, "small"));
    return section;
  });
  $("print-sheet").replaceChildren(element("h1", "Proofline · Recibo de operación"), element("p", r.modo, "print-mode"), list, ...operations,
    element("p", "Huella local"), element("p", r.huella_local, "hash"), element("p", r.alcance, "small"));
  window.print();
}

$("mode-sim").addEventListener("click", () => changeMode("sim"));
$("mode-real").addEventListener("click", () => changeMode("real"));
$("mandate-form").addEventListener("input", event => {
  gate();
  if (event.target.id === "amount") scheduleCost();
});
$("real-confirm").addEventListener("input", gate);
$("mandate-form").addEventListener("submit", event => {
  event.preventDefault();
  if ($("analyze").disabled) return;
  const input = form();
  act(async () => {
    const s = await request("/api/" + mode + "/analyze", input);
    reviewed = s.plan?.ticket?.id || "";
    reviewedInput = JSON.stringify(input);
    render(s);
    if (s.plan?.ticket) document.dispatchEvent(new Event("proofline:plan"));
  });
});
$("execute").addEventListener("click", () => {
  if ($("execute").disabled) return;
  act(async () => {
    const plan = state.plan.ticket.id;
    render(await request("/api/" + mode + "/arm", {plan, confirm: mode === "sim" ? "SIMULAR" : $("real-confirm").value}));
    $("real-confirm").value = "";
  });
});
$("assist").addEventListener("click", () => {
  if (!$("assist").disabled) act(async () => render(await request("/api/real/assist", form())));
});
$("pause").addEventListener("click", () => {
  if (!$("pause").disabled) act(async () => render(await request("/api/" + mode + "/pause", {on: !state.paused})));
});
$("stop").addEventListener("click", () => {
  if (!$("stop").disabled) act(async () => render(await request("/api/" + mode + "/stop", {})));
});
$("sell").addEventListener("click", () => {
  if ($("sell").disabled || !window.confirm(mode === "sim" ? "¿Cerrar la posición con dinero ficticio?" : "¿Solicitar la venta real a precio de mercado?")) return;
  act(async () => render(await request("/api/" + mode + "/sell", {})));
});
$("reset-form").addEventListener("submit", event => {
  event.preventDefault();
  if (mode !== "sim" || $("reset").disabled) return;
  if ((state?.holding || state?.open?.length) && !window.confirm("¿Reponer el saldo ficticio y reiniciar el mandato de simulación?")) return;
  act(async () => {
    receipt = null;
    receiptKey = "";
    drawSeal();
    render(await request("/api/sim/reset", {cash: Number($("sim-cash").value), scenario: $("scenario").value}));
    document.dispatchEvent(new Event("proofline:reset"));
  });
});
$("csv").addEventListener("click", () => act(async () => {
  const url = URL.createObjectURL(await request("/api/" + mode + "/operations.csv", undefined, true));
  const link = element("a");
  link.href = url;
  link.download = "proofline-" + (mode === "sim" ? "simulacion" : "wallbit") + ".csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}));
$("print-receipt").addEventListener("click", printReceipt);
$("refresh-market").addEventListener("click", loadMarket);
$("watchlist").addEventListener("click", event => {
  const button = event.target.closest("button[data-symbol]");
  if (!button) return;
  symbol = button.dataset.symbol;
  watchlist();
  drawChart();
});
$("chart-ranges").addEventListener("click", event => {
  const button = event.target.closest("button[data-range]");
  if (!button) return;
  range = Number(button.dataset.range);
  drawChart();
});
$("chart-slider").addEventListener("input", chartPoint);
const dialog = $("connection-dialog");
$("connect-open").addEventListener("click", async () => {
  error("", "connection-error");
  text("connection-state", "Consultando conexión…");
  dialog.showModal();
  try {
    const s = await request("/api/real/status");
    if (!dialog.open) return;
    connectionBadge(s);
    show("disconnect", Boolean(s.linked));
    text("connection-state", s.linked ? "Wallbit vinculado" + (s.key_source ? " · " + s.key_source : "") : "Sin conexión a Wallbit");
  } catch (exc) { if (dialog.open) error(exc.message, "connection-error"); }
});
$("connect-close").addEventListener("click", () => dialog.close());
dialog.addEventListener("close", () => { $("api-key").value = ""; });
$("connect-form").addEventListener("submit", event => {
  event.preventDefault();
  act(async () => {
    const key = $("api-key").value.trim();
    $("api-key").value = "";
    const s = await request("/api/connect", {key});
    connectionBadge(s);
    show("disconnect", true);
    text("connection-state", "Wallbit vinculado · almacén seguro");
    if (mode === "real") render(s);
    scheduleCost(0);
    loadMarket();
  }, "connection-error");
});
$("disconnect").addEventListener("click", () => act(async () => {
  const s = await request("/api/disconnect", {});
  connectionBadge(s);
  if (mode === "real") render(s);
  show("disconnect", false);
  text("connection-state", s.message || "Cuenta desconectada");
  scheduleCost(0);
  loadMarket();
}, "connection-error"));
const film = $("hero-film");
$("film-control").addEventListener("click", async () => {
  if (!film.paused) { film.pause(); return; }
  try {
    if (film.ended) film.currentTime = 0;
    await film.play();
  } catch (_) { text("film-control", "Animación no disponible"); }
});
film.addEventListener("play", () => text("film-control", "Pausar animación"));
film.addEventListener("pause", () => text("film-control", film.ended ? "Repetir animación" : "Ver animación"));
film.addEventListener("ended", () => text("film-control", "Repetir animación"));

drawSeal();
watchlist();
scheduleCost(0);
refresh();
request("/api/real/status").then(connectionBadge, () => {});
loadMarket();
setInterval(refresh, 2200);
setInterval(gate, 250);
setInterval(loadMarket, 60000);
