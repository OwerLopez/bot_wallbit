// Mercado, cartera, agente, laboratorio, calendario y cuenta.
import {$, h, s, api, attempt, button, delta, dropAccount, emit, empty, fmt, icon, key, link, loadAccount, loading, logo, numInput, on, pause, prefs, quotes, readNum, watch, select, state, toast, tone, track, WEB, FIXED} from "./core.js";
import {bars, C, columns, donut, gauge, hideTip, legend, lines, matrix, showTip, treemap} from "./charts.js";
import {miniChart, newsList, toggleWatch} from "./herramientas.js";
import {companyCard, movesTable, positions} from "./terminal.js";
import {modal} from "./ventanas.js";

const head = (title, text, ...actions) => h("header", {class: "view-head"}, h("div", null, h("h1", null, title), text && h("p", null, text)), h("div", {class: "actions"}, actions));
const panel = (title, ...kids) => h("section", {class: "panel"}, title && h("h2", null, title), kids);
const ETF = {Tecnología: "XLK", Comunicaciones: "XLC", Consumo: "XLY", Finanzas: "XLF", Salud: "XLV", Industria: "XLI", Básicos: "XLP", Energía: "XLE", Materiales: "XLB", "Servicios públicos": "XLU", Inmobiliario: "XLRE"};
const needAccount = () => state.linked ? empty("Wallbit no responde por ahora", state.accountError) : empty("Conecta tu cuenta de Wallbit", "Tus saldos, inversiones y movimientos aparecerán aquí.", button("Conectar Wallbit", "btn primary", () => emit("connect")));

// ==================== MERCADO ====================
let uni, sortBy = "m", desc = true, sector = "", text = "", cap = 0, dir = "", catPage = 1, catQ = "", catCat = "", catReady = false, limit = 12;
export const market = {
  mount(root) {
    root.append(head("Mercado", "Las mayores empresas de EE. UU. por sector. El tamaño es su valor; el color, cuánto cambió hoy.", h("span", {class: "mute", id: "map-at"})),
      h("section", {class: "panel brief", id: "brief"}, loading(2)),
      h("section", {class: "panel map-panel"}, h("div", {class: "treemap", id: "treemap"}, loading(5)), h("div", {class: "map-scale", "aria-hidden": "true"}, h("span", null, "−4 %"), h("i"), h("span", null, "+4 %"))),
      h("div", {class: "cols-2"}, panel("Sectores hoy", h("div", {id: "sectors"}, loading())), panel("Más movidas", h("div", {class: "movers", id: "movers"}, loading()))),
      h("section", {class: "panel"}, h("div", {class: "panel-top"}, h("h2", null, "Buscador de acciones"), h("span", {class: "mute", id: "scr-count"})),
        h("div", {class: "filters"},
          h("input", {type: "search", placeholder: "Nombre o símbolo", "aria-label": "Buscar", oninput: e => { text = e.target.value.toLowerCase(); limit = 12; table(); }}),
          h("select", {id: "f-sector", "aria-label": "Sector", onchange: e => { sector = e.target.value; limit = 12; table(); }}, h("option", {value: ""}, "Todos los sectores"), Object.keys(ETF).map(x => h("option", null, x))),
          h("select", {"aria-label": "Tamaño", onchange: e => { cap = +e.target.value; limit = 12; table(); }}, [["0", "Cualquier tamaño"], ["1e12", "Más de 1 billón"], ["2e11", "Más de 200 mil millones"], ["5e10", "Más de 50 mil millones"]].map(([v, t]) => h("option", {value: v}, t))),
          h("select", {"aria-label": "Movimiento", onchange: e => { dir = e.target.value; limit = 12; table(); }}, [["", "Suben y bajan"], ["up", "Solo suben"], ["down", "Solo bajan"], ["high", "Cerca de su máximo"], ["low", "Cerca de su mínimo"]].map(([v, t]) => h("option", {value: v}, t)))),
        h("div", {id: "screener"}, loading(6))),
      h("section", {class: "panel"}, h("div", {class: "panel-top"}, h("h2", null, "Catálogo oficial de Wallbit"), h("span", {class: "mute", id: "cat-count"})),
        h("form", {class: "filters", onsubmit: e => { e.preventDefault(); catQ = $("cat-q").value; catPage = 1; catalog(); }}, h("input", {type: "search", id: "cat-q", placeholder: "Busca entre todos los activos que puedes comprar", "aria-label": "Buscar en Wallbit"}),
          h("select", {"aria-label": "Categoría", onchange: e => { catCat = e.target.value; catPage = 1; catalog(); }}, h("option", {value: ""}, "Todo"), h("option", {value: "ETF"}, "ETF")), h("button", {class: "btn ghost"}, "Buscar")),
        h("div", {id: "catalog"}, loading(4))));
    new ResizeObserver(() => drawMap()).observe($("treemap"));
    on("account", () => state.view === "mercado" && !catReady && catalog()); on("quotes", () => { if (state.view === "mercado") { sectors(); brief(); } });
    setInterval(() => state.view === "mercado" && !document.hidden && this.load(), 60000);
  },
  show() { track("sectores", Object.values(ETF)); this.load(); if (!catReady) catalog(); },
  hide() { track("sectores", []); hideTip(); },
  async load() {
    attempt(async () => { uni = await api("/api/t/mapa"); $("map-at").textContent = "Actualizado " + fmt.time(uni.at); drawMap(); table(); sectors(); brief(); }, uni ? null : $("treemap"));
    attempt(async () => { const m = await api("/api/t/movimientos"); $("movers").replaceChildren(...[["Suben", m.suben], ["Bajan", m.bajan], ["Más negociadas", m.activas]].map(([t, l]) => h("div", null, h("h3", null, t), h("ul", null, l.slice(0, 7).map(x => h("li", null, h("button", {type: "button", onclick: () => select(x.s)}, logo(x.s, 24), h("b", null, x.s), h("span", null, fmt.price(x.p)), delta(x.c)))))))); }, $("movers"));
  },
};
function drawMap() { if (uni && state.view === "mercado") treemap($("treemap"), uni.empresas.filter(r => !["GOOG", "BRK-A"].includes(r.s)), select); }
function sectors() {
  const rows = Object.entries(ETF).map(([name, sym]) => ({name, value: quotes.get(sym)?.c})).filter(x => x.value != null).sort((a, b) => b.value - a.value);
  if (rows.length) $("sectors").replaceChildren(bars(rows), h("p", {class: "hint"}, "Según el ETF de cada sector."));
}
// Resumen escrito solo con los precios que se ven en pantalla.
function brief() {
  if (!uni) return;
  const list = uni.empresas, up = list.filter(r => r.c > 0).length, down = list.filter(r => r.c < 0).length, q = x => quotes.get(x)?.c, verb = c => c > 0 ? `sube ${fmt.pct(c, false)}` : c < 0 ? `baja ${fmt.pct(Math.abs(c), false)}` : "no cambia";
  const sec = Object.entries(ETF).map(([n, x]) => [n, q(x)]).filter(x => x[1] != null).sort((a, b) => b[1] - a[1]), vix = quotes.get("^VIX")?.p, parts = [];
  if (q("SPY") != null) parts.push(`El S&P 500 ${verb(q("SPY"))}${q("QQQ") != null ? ` y el Nasdaq 100 ${verb(q("QQQ"))}` : ""}.`);
  if (sec.length) parts.push(`El sector que mejor va es ${sec[0][0]} (${fmt.pct(sec[0][1])}) y el peor, ${sec.at(-1)[0]} (${fmt.pct(sec.at(-1)[1])}).`);
  if (vix) parts.push(`El VIX está en ${fmt.num(vix)}: ${vix >= 30 ? "mucho nerviosismo" : vix >= 20 ? "más nerviosismo de lo normal" : "mercado tranquilo"}.`);
  $("brief").replaceChildren(h("div", null, h("h2", null, "Resumen de hoy"), h("p", null, parts.join(" ") || "Cargando los índices…")),
    h("div", {class: "breadth", role: "img", "aria-label": `${up} empresas suben y ${down} bajan`}, h("div", null, h("b", {class: "up"}, `${up} suben`), h("b", {class: "down"}, `${down} bajan`)), h("span", null, h("i", {style: {width: up / Math.max(1, up + down) * 100 + "%"}}))));
}
const COLS = [["s", "Empresa"], ["p", "Precio"], ["c", "Hoy"], ["m", "Valor"], ["pe", "P/U"], ["div", "Dividendo"], ["v", "Volumen"], ["a", "1 año"], ["", ""]];
function table() {
  if (!uni) return;
  const near = (r, k) => k === "high" ? r.p >= r.max * .95 : r.p <= r.min * 1.05;
  let rows = uni.empresas.filter(r => (!sector || r.sector === sector) && r.m >= cap && (!text || (r.s + " " + r.n).toLowerCase().includes(text)) && (!dir || (dir === "up" ? r.c > 0 : dir === "down" ? r.c < 0 : near(r, dir))));
  rows = rows.sort((a, b) => { const x = a[sortBy], y = b[sortBy]; return x == null ? 1 : y == null ? -1 : (typeof x === "string" ? x.localeCompare(y) : x - y) * (desc ? -1 : 1); });
  $("scr-count").textContent = `${rows.length} empresas`;
  $("screener").replaceChildren(rows.length ? h("div", {class: "table-wrap"}, h("table", null, h("thead", null, h("tr", null, COLS.map(([k, t]) => h("th", {scope: "col", "aria-sort": sortBy === k ? (desc ? "descending" : "ascending") : null}, k ? button(t + (sortBy === k ? desc ? " ↓" : " ↑" : ""), "sort", () => { desc = sortBy === k ? !desc : k !== "s"; sortBy = k; table(); }) : t)))),
    h("tbody", null, rows.slice(0, limit).map(r => h("tr", {onclick: e => e.target.closest("button") || select(r.s)}, h("td", null, h("span", {class: "cell-asset"}, logo(r.s, 26), h("span", null, h("b", null, r.s), h("small", null, r.n)))), h("td", null, fmt.price(r.p)), h("td", null, delta(r.c)), h("td", null, fmt.big(r.m)), h("td", null, r.pe ? fmt.num(r.pe) : "—"), h("td", null, r.div ? fmt.pct(r.div, false) : "—"), h("td", null, fmt.big(r.v)), h("td", {class: tone(r.a)}, fmt.pct(r.a)), h("td", null, button(icon("plus", 15), "icon-btn", () => toggleWatch(r.s), {"aria-label": "Seguir " + r.s}))))))) : empty("Ninguna empresa cumple esos filtros"), rows.length > limit ? h("div", {class: "pager"}, button(`Mostrar más (${rows.length - limit})`, "btn ghost small", () => { limit += 25; table(); })) : "");
}
async function catalog() {
  const box = $("catalog");
  if (!state.account) { box.replaceChildren(needAccount()); $("cat-count").textContent = ""; return; }
  await attempt(async () => {
    const d = await api(`/api/w/activos?q=${encodeURIComponent(catQ)}&categoria=${catCat}&pagina=${catPage}`);
    catReady = true; $("cat-count").textContent = `${fmt.num(d.total)} activos`;
    const page = n => { catPage = n; catalog(); };
    box.replaceChildren(d.activos.length ? h("div", {class: "catalog"}, d.activos.map(a => h("button", {type: "button", class: "cat", onclick: () => select(a.symbol)}, logo(a.symbol, 34, a.logo_url), h("span", null, h("b", null, a.symbol), h("small", null, a.name)), h("strong", null, fmt.usd(a.price))))) : empty("No encontramos ese activo en Wallbit"),
      h("div", {class: "pager"}, button("Anterior", "btn ghost small", () => page(catPage - 1), {disabled: catPage <= 1}), h("span", null, `Página ${d.pagina} de ${fmt.num(d.paginas)}`), button("Siguiente", "btn ghost small", () => page(catPage + 1), {disabled: catPage >= d.paginas})));
  }, box);
}

// ==================== VARIOS GRÁFICOS ====================
let cells = prefs.get("multi", null), count = prefs.get("multi:n", 4), multiRange = "1D", candles = false, cleaners = [];
export const multi = {
  mount(root) {
    const seg = (id, list, set) => h("div", {class: "seg", id}, list.map(([k, t]) => button(t, "", () => { set(k); this.show(); }, {"data-k": String(k)})));
    root.append(head("Gráficos", "Mira varios activos a la vez. Cambia cualquiera con la lupa.", seg("multi-n", [[2, "2"], [4, "4"], [6, "6"], [9, "9"]], k => { count = k; prefs.set("multi:n", k); }), seg("multi-r", ["1D", "5D", "1M", "6M", "1A", "5A"].map(r => [r, r]), k => { multiRange = k; }), seg("multi-t", [["area", "Área"], ["velas", "Velas"]], k => { candles = k === "velas"; })), h("div", {class: "multi", id: "multi"}));
  },
  show() {
    this.hide();
    cells = [...new Set([...(cells || []), ...watch, "SPY", "QQQ", "DIA", "IWM", "GLD", "NVDA", "AAPL", "MSFT", "AMZN"])].slice(0, 9);
    prefs.set("multi", cells);
    for (const [id, v] of [["multi-n", count], ["multi-r", multiRange], ["multi-t", candles ? "velas" : "area"]]) for (const b of $(id).children) b.setAttribute("aria-pressed", String(b.dataset.k === String(v)));
    const grid = $("multi");
    grid.dataset.n = count;
    grid.replaceChildren(...cells.slice(0, count).map(() => h("section", {class: "panel cell"})));
    [...grid.children].forEach((box, i) => {
      const change = button(icon("search", 15), "win-btn", () => {
        const input = h("input", {placeholder: "Símbolo", maxlength: 15, "aria-label": "Cambiar el activo", autocomplete: "off"});
        const form = h("form", {class: "cell-form", onsubmit: e => { e.preventDefault(); const v = input.value.trim().toUpperCase(); if (v) { const j = cells.indexOf(v); if (j >= 0) cells[j] = cells[i]; cells[i] = v; prefs.set("multi", cells); this.show(); } }}, input, h("button", {class: "btn primary small"}, "Cambiar"));
        box.append(form); input.focus(); input.addEventListener("keydown", e => { if (e.key === "Escape") form.remove(); });
      }, {"aria-label": "Cambiar el activo", "data-tip": "Cambiar"});
      cleaners.push(miniChart(box, cells[i], {range: multiRange, candles, extra: [change]}));
    });
  },
  hide() { cleaners.forEach(f => f()); cleaners = []; },
};

// ==================== CARTERA ====================
let movePage = 1, extra = null;
export const portfolio = {
  mount(root) { this.root = root; on("account", () => state.view === "cartera" && this.show()); },
  show() {
    const a = state.account, r = this.root;
    if (!a) { r.replaceChildren(head("Tu cartera", "Cuánto tienes, en qué está invertido y cómo se movió tu dinero."), panel(null, state.accountError ? empty("No pudimos leer tu cuenta", state.accountError, button("Reintentar", "btn ghost", () => loadAccount())) : needAccount())); return; }
    const inv = a.posiciones.reduce((x, p) => x + (p.valor || 0), 0), known = a.posiciones.filter(p => p.ganancia != null), gain = known.reduce((x, p) => x + p.ganancia, 0);
    const parts = [{name: "Cuenta corriente", value: a.corriente_usd, color: C.series[0]}, {name: "Efectivo para invertir", value: a.inversion_usd, color: C.series[2]}, ...a.posiciones.slice(0, 5).map((p, i) => ({name: p.s, value: p.valor || 0, color: C.series[[1, 3, 4, 5, 6][i]]}))];
    const rest = a.posiciones.slice(5).reduce((x, p) => x + (p.valor || 0), 0);
    if (rest) parts.push({name: "Otras", value: rest, color: C.mute});
    const live = parts.filter(p => p.value > 0), pen = a.cambio?.rate;
    const kpi = (t, v, sub) => h("div", {class: "kpi"}, h("span", null, t), h("strong", null, v), sub && h("small", null, sub));
    r.replaceChildren(head("Tu cartera", `Tu dinero y tus inversiones, leídos de Wallbit: ${fmt.stamp(a.at)}.`, button([icon("refresh", 16), "Actualizar"], "btn ghost small", () => loadAccount())),
      h("div", {class: "kpis panel"}, kpi("Patrimonio", fmt.usd(a.patrimonio_usd), pen && a.patrimonio_usd != null ? fmt.pen(a.patrimonio_usd * pen) : null), kpi("Cuenta corriente", fmt.usd(a.corriente_usd), "Lista para usar"), kpi("Para invertir", fmt.usd(a.inversion_usd), "Cuenta de inversión"), kpi("Invertido", fmt.usd(inv), `${a.posiciones.length} posiciones`), kpi("Ganancia", known.length ? fmt.usd(gain) : "—", known.length ? "Sin vender" : "Aparece con tu primera compra")),
      h("div", {class: "cols-3"}, panel("Cómo está repartido", live.length ? h("div", {class: "donut-row"}, donut(live, fmt.usd(a.patrimonio_usd), "en total"), legend(live.map(p => ({...p, extra: fmt.usd(p.value)})))) : empty("Sin saldo todavía")),
        panel("Entradas y salidas", h("div", {id: "flow"})), panel("Costos y cambio", h("dl", {class: "kv"}, [["Comisión en la app", fmt.pct(a.comision_app_pct, false)], ["Comisión por API", fmt.pct(a.comision_api_pct, false)], ["Dólar (Wallbit)", pen ? "S/ " + fmt.num(pen) : "—"], ["Tarjetas", a.tarjetas.length], ["Billeteras cripto", a.billeteras.length]].map(([k, v]) => h("div", null, h("dt", null, k), h("dd", null, v)))),
          h("div", {id: "bank"}, button([icon("lock", 15), "Ver datos bancarios"], "btn ghost small wide", bank)))),
      panel("Inversiones", positions()), h("section", {class: "panel"}, h("div", {class: "panel-top"}, h("h2", null, "Movimientos"), button("Exportar CSV", "btn ghost small", csv)), h("div", {id: "moves"})));
    flow(a); moves(a);
  },
};
function flow(a) {
  const rows = a.movimientos.filter(m => m.estado === "COMPLETED" && m.a === "USD" && m.tipo !== "TRADE" && !/INVESTMENT/.test(m.tipo)).toReversed();
  if (!rows.length) { $("flow").replaceChildren(empty("Sin movimientos en dólares")); return; }
  const by = {};
  for (const m of rows) { const k = fmt.day(m.at); by[k] = (by[k] || 0) + (/OUT|WITHDRAW|SPENT/.test(m.tipo) ? -m.sale : +m.entra); }
  $("flow").replaceChildren(columns(Object.entries(by).slice(-8).map(([name, v]) => ({name, values: [v]})), [C.series[2]], fmt.num), h("p", {class: "hint"}, "Dólares que entraron o salieron por día."));
}
function moves(a) {
  const draw = (rows, pages) => $("moves").replaceChildren(movesTable(rows), pages > 1 ? h("div", {class: "pager"}, button("Anterior", "btn ghost small", () => turn(-1), {disabled: movePage <= 1}), h("span", null, `Página ${movePage} de ${pages}`), button("Siguiente", "btn ghost small", () => turn(1), {disabled: movePage >= pages})) : "");
  const turn = d => attempt(async () => { movePage += d; extra = await api("/api/w/movimientos?pagina=" + movePage); draw(extra.movimientos, extra.paginas); });
  movePage = 1; draw(a.movimientos, a.paginas);
}
function csv() {
  const safe = v => { const t = String(v ?? ""); return `"${(/^[=+\-@\t\r]/.test(t) && typeof v !== "number" ? "'" : "") + t.replaceAll('"', '""')}"`; };
  const rows = [["fecha", "tipo", "estado", "moneda_salida", "sale", "moneda_entrada", "entra", "simbolo"], ...state.account.movimientos.map(m => [m.at, m.tipo, m.estado, m.de, m.sale, m.a, m.entra, m.simbolo])];
  const url = URL.createObjectURL(new Blob(["﻿" + rows.map(r => r.map(safe).join(",")).join("\n")], {type: "text/csv"}));
  h("a", {href: url, download: "movimientos-wallbit.csv"}).click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
async function bank() {
  await attempt(async () => {
    const d = await api("/api/w/banco"), L = {bank_name: "Banco", holder_name: "Titular", account_type: "Tipo", account_number: "Cuenta", routing_number: "Routing", iban: "IBAN", bic: "BIC", memo: "Memo"};
    $("bank").replaceChildren(h("dl", {class: "kv"}, Object.entries(L).filter(([k]) => d[k]).map(([k, t]) => h("div", null, h("dt", null, t), h("dd", null, d[k])))), button("Ocultar", "btn ghost small wide", () => portfolio.show()));
  });
}

// ==================== AGENTE ====================
let agentSym = "", running = false, engineTimer, agentUsd = 5;
export const agent = {
  mount(root) {
    root.append(head("Agente", "Elige un activo y mira su riesgo, su costo y hasta dónde podría moverse antes de poner dinero.", button([icon("info", 16), "Cómo lo calcula"], "btn ghost small", modelCard)),
      h("section", {class: "panel agent-ask"}, h("form", {onsubmit: e => { e.preventDefault(); analyze($("agent-sym").value.trim().toUpperCase()); }},
        h("label", {class: "field"}, h("span", null, "Activo"), h("input", {id: "agent-sym", maxlength: 15, value: state.symbol, autocomplete: "off", spellcheck: "false", list: "agent-list"})), h("datalist", {id: "agent-list"}, watch.map(x => h("option", {value: x}))),
        h("label", {class: "field"}, h("span", null, "Monto en dólares"), numInput("5", {id: "agent-usd"})), h("button", {class: "btn primary", id: "agent-go"}, "Analizar")),
        h("div", {class: "chips"}, watch.slice(0, 8).map(x => button([logo(x, 18), x], "chip", () => analyze(x))))),
      h("div", {id: "agent-out"}),
      h("section", {class: "panel"}, h("div", {class: "panel-top"}, h("h2", null, "Compara tu lista"), h("span", {class: "mute"}, "De menor a mayor riesgo")), h("div", {id: "radar"}, loading(5))),
      !WEB && h("details", {class: "panel", id: "engine-box"}, h("summary", null, "Motor de ejecución"), h("div", {id: "engine"})));
    on("analyze", analyze);
  },
  show() { const want = state.wantRisk; state.wantRisk = ""; if (want && want !== agentSym) analyze(want); else if (!agentSym) analyze(state.symbol); radar(); if (!WEB) { engine(); clearInterval(engineTimer); engineTimer = setInterval(() => state.view === "agente" && engine(), 4000); } },
  hide() { clearInterval(engineTimer); },
};
async function analyze(sym) {
  if (!sym || running) return;
  running = true; agentSym = sym; $("agent-sym").value = sym; $("agent-go").disabled = true; $("agent-go").textContent = "Analizando…";
  $("agent-out").replaceChildren(panel(null, loading(5)));
  agentUsd = Math.max(1, readNum($("agent-usd")) || 5);
  const q = encodeURIComponent(sym);
  try {
    const [d, f, t] = await Promise.all([api("/api/w/expediente?s=" + q).catch(e => { if (e.status === 429) return api("/api/t/expediente?s=" + q); throw e; }), api("/api/t/perspectiva?s=" + q).catch(e => ({error: e.message})),
      state.account ? api("/api/w/orden", {symbol: sym, side: "BUY", amount: agentUsd}).catch(e => ({error: e.message})) : null]);
    report(d, f, t);
  } catch (e) { $("agent-out").replaceChildren(panel(null, empty("No se pudo analizar " + sym, e.message, button("Reintentar", "btn ghost small", () => analyze(sym))))); }
  finally { running = false; $("agent-go").disabled = false; $("agent-go").textContent = "Analizar"; }
}
const RISK = ["", "Muy bajo", "Bajo", "Bajo a medio", "Medio", "Medio a alto", "Alto", "Muy alto"];
const scale = n => h("div", {class: "risk-scale", role: "img", "aria-label": `Riesgo ${n} de 7: ${RISK[n]}`}, Array.from({length: 7}, (_, i) => h("i", {class: i + 1 === n ? "on" : "", data: {n: i + 1}}, i + 1)));
function report(d, f, t) {
  const r = d.riesgo, usd = agentUsd, good = !f.error, checks = [...d.controles, ...(t?.controles || []).filter(c => !/Precio contrastado|cotiza/.test(c.text))], bad = checks.filter(c => c.ok === false).length;
  const [title, cls] = t?.ok === false || t?.error ? ["No pasa los controles", "bad"] : bad >= 2 ? ["Riesgo alto", "warn"] : bad ? ["Pasa con una advertencia", "warn"] : checks.some(c => c.ok === null) ? ["Falta el precio oficial", "warn"] : ["Pasa los controles", "ok"];
  const price = d.oficial?.price ?? (good ? f.precio : null), money = p => fmt.usd(usd * (1 + p / 100));
  const why = [`La tendencia es ${d.pulso.etiqueta.toLowerCase()}.`, `En el último año ${r.total_pct >= 0 ? "subió" : "bajó"} ${fmt.pct(Math.abs(r.total_pct), false)} y su peor caída fue de ${fmt.pct(Math.abs(r.caida_max_pct), false)}.`, good && `En un mes lo normal sería verlo entre ${fmt.usd(f.bajo)} y ${fmt.usd(f.alto)}.`].filter(Boolean).join(" ");
  const m = (k, v, sub, c) => h("div", {class: "metric"}, h("span", null, k), h("b", {class: c || ""}, v), h("small", null, sub)), fan = h("div");
  const src = [["Wallbit", Boolean(d.oficial), d.oficial ? "Precio oficial " + fmt.usd(d.oficial.price) : state.linked ? "Sin respuesta ahora" : "Conecta tu cuenta"], ["Yahoo Finance", true, "Precios de dos años"], ["SEC", Boolean(d.empresa?.informes?.length), d.empresa?.informes?.length ? `${d.empresa.informes.length} informes` : "Sin informes para este activo"], ["Noticias", Boolean(d.noticias?.length), `${d.noticias?.length || 0} titulares`], ["Modelo de riesgo", good, good ? (f.aciertos_pct != null ? `Acertó ${f.aciertos_pct} % de ${f.pruebas} pruebas` : "Activo") : f.error]];
  $("agent-out").replaceChildren(
    h("section", {class: "panel verdict " + cls}, logo(d.s, 56, d.oficial?.logo_url), h("div", null, h("span", {class: "state " + (cls === "ok" ? "ok" : cls === "bad" ? "bad" : "")}, title), h("h2", null, `${d.oficial?.name || d.s}${price ? ", " + fmt.usd(price) : ""}`), h("p", null, why)),
      h("div", {class: "actions"}, button("Ver gráfico", "btn ghost", () => select(d.s)), button(`Preparar ${fmt.usd(usd)}`, "btn primary", () => { select(d.s); emit("ticket", {side: "BUY", amount: usd}); }))),
    h("div", {class: "agent-main"},
      h("section", {class: "panel"}, h("div", {class: "panel-top"}, h("h2", null, "Hasta dónde podría moverse en un mes"), good && h("span", {class: "mute"}, "8 de cada 10 casos")), good ? fan : empty("Sin estimación", f.error), good && h("p", {class: "hint"}, "La franja muestra cuánto podría moverse, no si subirá o bajará.")),
      h("section", {class: "panel"}, h("h2", null, `Si pones ${fmt.usd(usd)}`), h("div", {class: "metrics"}, good && m("Rango en un mes", `${money(f.bajo_pct)} a ${money(f.alto_pct)}`, "8 de cada 10 casos"), good && m("Chance de caer 10 %", fmt.pct(f.caida_pct, false), "En algún momento del mes", f.caida_pct > 25 ? "down" : ""), m("Costo de entrar y salir", fmt.usd(usd * .008), "Comisión de la app"), m("Punto de equilibrio", fmt.pct(.8), "Debe subir al menos esto")), h("h3", {class: "gap"}, "Nivel de riesgo: ", RISK[good ? f.nivel : 6].toLowerCase()), good && scale(f.nivel))),
    h("div", {class: "cols-3"}, panel("Controles", h("ul", {class: "checks"}, checks.map(c => h("li", {class: c.ok === null ? "" : c.ok ? "ok" : "bad"}, icon(c.ok === null ? "info" : c.ok ? "check" : "cross", 15), c.text)), t?.error && h("li", {class: "bad"}, icon("cross", 15), t.error))),
      panel("Tendencia", gauge(d.pulso.puntaje, d.pulso.etiqueta), h("ul", {class: "votes"}, d.pulso.indicadores.map(i => h("li", null, h("span", null, i.nombre), h("b", {class: i.voto > 0 ? "up" : i.voto < 0 ? "down" : ""}, i.lectura))))),
      panel("Último año", h("div", {class: "metrics"}, m("Resultado", fmt.pct(r.total_pct), "Con dividendos", tone(r.total_pct)), m("Volatilidad", fmt.pct(r.vol_pct, false), d.nivel), m("Peor caída", fmt.pct(r.caida_max_pct), "Desde su máximo", "down"), m("Día malo típico", fmt.pct(r.cvar95_pct), "Media del peor 5 %", "down"), m("Sharpe", r.sharpe ?? "—", "Premio por riesgo"), m("Beta", r.beta ?? "—", "Frente al S&P 500")))),
    h("div", {class: "cols-3"}, panel("Fuentes consultadas", h("ul", {class: "sources"}, src.map(([n, ok, x]) => h("li", {class: ok ? "ok" : ""}, h("i"), h("b", null, n), h("small", null, x)))), h("p", {class: "hint"}, "Consultado a las " + fmt.time(d.at) + ".")), panel("Empresa", companyCard(d.empresa, d.s)), panel("Noticias", newsList((d.noticias || []).slice(0, 4)))));
  if (good) {
    const past = f.historia.slice(-60), next = f.abanico.slice(1), pad = past.map(() => null).slice(1), mid = next.map(() => null);
    lines(fan, {x: [...past.map(([x]) => fmt.date(x + "T12:00")), ...next.map(([n]) => n === 21 ? "En un mes" : `En ${n} sesiones`)], height: 270, y: v => fmt.num(v), label: `Precio de ${d.s} y rango estimado`,
      series: [{color: C.series[0], values: [...pad, f.precio, ...next.map(x => x[2])], band: [...pad, f.precio, ...next.map(x => x[1])]}, {name: "Precio", color: C.ice, values: [...past.map(x => x[1]), ...mid]}, {name: "Rango alto", color: C.series[0], values: [...pad, f.precio, ...next.map(x => x[2])], dim: true}, {name: "Rango bajo", color: C.series[0], values: [...pad, f.precio, ...next.map(x => x[1])], dim: true}]});
  }
}
async function radar() {
  await attempt(async () => {
    const rows = (await api("/api/t/radar?s=" + encodeURIComponent(watch.slice(0, 10).join(",")))).sort((a, b) => a.vol_pct - b.vol_pct);
    $("radar").replaceChildren(rows.length ? h("div", {class: "table-wrap"}, h("table", null, h("thead", null, h("tr", null, ["Activo", "Riesgo", "Rango en un mes", "Chance de caer 10 %", "Tendencia", ""].map(x => h("th", {scope: "col"}, x)))), h("tbody", null, rows.map(x => h("tr", null, h("td", null, h("span", {class: "cell-asset"}, logo(x.s, 26), h("span", null, h("b", null, x.s), h("small", null, fmt.usd(x.precio))))), h("td", null, h("span", {class: "risk-pill", data: {n: x.nivel}}, `${x.nivel} de 7`)), h("td", null, `${fmt.pct(x.bajo_pct)} a ${fmt.pct(x.alto_pct)}`), h("td", null, fmt.pct(x.caida_pct, false)), h("td", {class: tone(x.puntaje)}, x.tendencia), h("td", null, button("Analizar", "btn ghost small", () => { analyze(x.s); $("main").scrollTo({top: 0, behavior: "smooth"}); }))))))) : empty("Agrega activos a tu lista"));
  }, $("radar"));
}
async function modelCard() {
  const d = await attempt(() => api("/api/t/modelo")); if (!d) return;
  const o = d.fuera_de_muestra, p = x => fmt.pct(x * 100, false);
  modal("Cómo lo calcula", body => body.append(h("p", null, `El modelo aprendió de ${fmt.num(d.observaciones)} observaciones de ${d.activos} activos, entre ${fmt.date(d.desde + "T12:00")} y ${fmt.date(d.hasta + "T12:00")}. Cada año se probó con un modelo que solo conocía los años anteriores.`),
    h("dl", {class: "kv"}, [["El precio quedó dentro del rango", p(o.cobertura)], ["Menos error que usar la volatilidad del último mes", p(o.mejora_vs_mes)], ["Distingue los meses con caídas fuertes", `${fmt.num(o.auc_caida)} de 1`], ["Anticipa si sube o baja (2026)", `${fmt.num(d.por_anio["2026"].auc_direccion)} de 1`], ["Pruebas hechas", fmt.num(d.probadas)]].map(([k, x]) => h("div", null, h("dt", null, k), h("dd", null, x)))),
    h("p", {class: "hint"}, "0.5 equivale a lanzar una moneda. Por eso el agente muestra el riesgo y no dice si el precio subirá o bajará.")));
}
async function engine() {
  let x; try { x = await api("/api/real/status"); } catch { return; }
  const act = (path, body) => attempt(async () => { await api("/api/real/" + path, body); engine(); });
  $("engine").replaceChildren(h("div", {class: "panel-top"}, h("span", {class: "state " + (x.chain_ok ? "ok" : "bad")}, x.chain_ok ? "Bitácora íntegra" : "Bitácora alterada")),
    h("div", {class: "kpis"}, [["Estado", x.state], ["Vigilancia", x.watch?.on ? "Activa" : "Inactiva"], ["Órdenes reales", x.live ? "Activadas" : "Solo lectura"], ["Tope por orden", fmt.usd(x.hard_cap)]].map(([k, v]) => h("div", {class: "kpi"}, h("span", null, k), h("strong", {class: "sm"}, v)))),
    h("p", {class: "mute"}, x.message), h("div", {class: "actions"}, button(x.paused ? "Reanudar órdenes" : "Pausar órdenes", "btn ghost small", () => act("pause", {on: !x.paused})), button("Detener todo", "btn ghost small", () => act("stop", {}), {disabled: !(x.running || x.armed)})),
    h("details", null, h("summary", null, "Bitácora"), h("ol", {class: "log"}, x.events.slice(0, 15).map(e => h("li", null, h("time", null, fmt.stamp(e.ts)), h("span", null, e.text))))));
}

// ==================== LABORATORIO ====================
let picks = ["SPY", "QQQ", "NVDA"], period = "1y", labSym = "SPY", fee = .4;
export const lab = {
  mount(root) {
    root.append(head("Laboratorio", "Prueba ideas antes de invertir: mira cómo les habría ido con precios reales del pasado."),
      h("section", {class: "panel"}, h("div", {class: "panel-top"}, h("h2", null, "Comparar activos"), h("div", {class: "seg", id: "lab-period"}, [["6mo", "6 meses"], ["1y", "1 año"], ["2y", "2 años"], ["5y", "5 años"]].map(([k, t]) => h("button", {type: "button", data: {k}, onclick: () => { period = k; compare(); }}, t)))),
        h("div", {class: "picks", id: "picks"}), h("div", {id: "cmp"}, loading(5))),
      h("section", {class: "panel"}, h("div", {class: "panel-top"}, h("h2", null, "Probar estrategias"), h("form", {class: "inline", onsubmit: e => { e.preventDefault(); labSym = $("lab-sym").value.trim().toUpperCase() || "SPY"; fee = +$("lab-fee").value; strategies(); }}, h("input", {id: "lab-sym", value: labSym, maxlength: 15, "aria-label": "Símbolo"}), h("select", {id: "lab-fee", "aria-label": "Comisión"}, [["0.4", "Comisión de la app: 0.40 %"], ["0", "Comisión por API: 0 %"]].map(([v, t]) => h("option", {value: v}, t))), h("button", {class: "btn ghost"}, "Probar"))), h("div", {id: "strat"}, loading(5))),
      h("section", {class: "panel"}, h("div", {class: "panel-top"}, h("h2", null, "Aportes mensuales"), h("form", {class: "inline", onsubmit: e => { e.preventDefault(); plan(); }}, numInput("50", {id: "dca-usd", "aria-label": "Aporte mensual en dólares"}), h("select", {id: "dca-r", "aria-label": "Plazo"}, [["5y", "5 años"], ["2y", "2 años"], ["10y", "10 años"]].map(([v, t]) => h("option", {value: v}, t))), h("button", {class: "btn ghost"}, "Calcular"))), h("div", {id: "dca"}, loading(4))),
      h("section", {class: "panel"}, h("h2", null, "Escenarios a un año"), h("div", {id: "mc"}, loading(4))));
    on("compare", l => { picks = [...new Set(l)].slice(0, 8); compare(); });
  },
  show() { if (!this.ready) { this.ready = true; compare(); strategies(); } },
};
async function compare() {
  for (const b of $("lab-period").children) b.setAttribute("aria-pressed", String(b.dataset.k === period));
  const input = h("input", {placeholder: "Agregar", maxlength: 15, "aria-label": "Agregar símbolo"});
  $("picks").replaceChildren(...picks.map((p, i) => h("span", {class: "pick"}, h("i", {style: {background: C.series[i]}}), p, button(icon("close", 12), "win-btn", () => { if (picks.length > 1) { picks = picks.filter(x => x !== p); compare(); } }, {"aria-label": "Quitar " + p}))), picks.length < 8 ? h("form", {onsubmit: e => { e.preventDefault(); const v = input.value.trim().toUpperCase(); if (v && !picks.includes(v)) { picks.push(v); compare(); } }}, input) : "");
  await attempt(async () => {
    const d = await api(`/api/t/comparar?s=${encodeURIComponent(picks.join(","))}&r=${period}`), color = n => C.series[picks.indexOf(n)], names = Object.keys(d.base100), chartBox = h("div");
    if (d.faltan.length) toast("Sin datos de " + d.faltan.join(", ") + ".", "error");
    const scatter = s("svg", {viewBox: "0 0 420 250", class: "scatter", role: "img", "aria-label": "Riesgo y rendimiento"}), mx = Math.max(...names.map(n => d.metricas[n].vol_pct)) * 1.15, ys = names.map(n => d.metricas[n].anual_pct), hi = Math.max(5, ...ys) * 1.2, lo = Math.min(0, ...ys) * 1.2, py = v => 12 + (hi - v) / (hi - lo) * 200;
    scatter.append(s("line", {x1: 40, x2: 410, y1: py(0), y2: py(0), class: "zeroline"}), s("text", {x: 410, y: 242, "text-anchor": "end"}, "Más volatilidad →"), s("text", {x: 4, y: 14}, fmt.pct(hi)), s("text", {x: 4, y: 212}, fmt.pct(lo)));
    for (const n of names) { const c = s("circle", {cx: 40 + d.metricas[n].vol_pct / mx * 360, cy: py(d.metricas[n].anual_pct), r: 7, style: {fill: color(n)}, class: "dot"}); c.addEventListener("pointermove", e => showTip(e, h("strong", null, n), h("div", null, `${fmt.pct(d.metricas[n].anual_pct)} al año, volatilidad ${fmt.pct(d.metricas[n].vol_pct, false)}`))); c.addEventListener("pointerleave", hideTip); scatter.append(c, s("text", {x: +c.getAttribute("cx") + 11, y: +c.getAttribute("cy") + 4}, n)); }
    $("cmp").replaceChildren(legend(names.map(n => ({name: n, color: color(n), extra: fmt.pct(d.metricas[n].total_pct), tone: tone(d.metricas[n].total_pct)}))), chartBox,
      h("div", {class: "cols-3"}, h("div", null, h("h3", null, "Riesgo y rendimiento"), scatter), h("div", null, h("h3", null, "Qué tanto se mueven juntos"), matrix(names, d.correlacion), h("p", {class: "hint"}, "1 es idéntico; 0, sin relación; −1, opuesto.")), h("div", null, h("h3", null, "Medidas"), h("div", {class: "table-wrap"}, h("table", null, h("thead", null, h("tr", null, ["", "Al año", "Volat.", "Peor caída", "Sharpe"].map(t => h("th", null, t)))), h("tbody", null, names.map(n => h("tr", null, h("td", null, h("b", null, n)), h("td", {class: tone(d.metricas[n].anual_pct)}, fmt.pct(d.metricas[n].anual_pct)), h("td", null, fmt.pct(d.metricas[n].vol_pct, false)), h("td", {class: "down"}, fmt.pct(d.metricas[n].caida_max_pct)), h("td", null, d.metricas[n].sharpe ?? "—")))))))));
    lines(chartBox, {x: d.fechas.map(f => fmt.date(f + "T12:00")), series: names.map(n => ({name: n, color: color(n), values: d.base100[n]})), zero: 100, label: "Comparación en base 100"});
  }, $("cmp"));
}
async function strategies() {
  $("strat").replaceChildren(loading(5)); $("mc").replaceChildren(loading(4));
  const sym = labSym;
  plan();
  await attempt(async () => {
    const d = await api(`/api/t/estrategias?s=${encodeURIComponent(sym)}&comision=${fee}`), hold = d.estrategias[0], best = d.estrategias.slice(1).some(e => e.total_pct > hold.total_pct), box = h("div");
    $("strat").replaceChildren(h("p", {class: "lead"}, best ? `Con ${sym}, alguna estrategia superó a comprar y mantener en este periodo. No garantiza que se repita.` : `Con ${sym}, ninguna estrategia superó a comprar y mantener en este periodo.`), legend(d.estrategias.map((e, i) => ({name: e.nombre, color: C.series[i]}))), box,
      h("div", {class: "table-wrap"}, h("table", null, h("thead", null, h("tr", null, ["Estrategia", "Total", "Al año", "Peor caída", "Sharpe", "Operaciones", "Tiempo invertido"].map(t => h("th", null, t)))), h("tbody", null, d.estrategias.map((e, i) => h("tr", null, h("td", null, h("i", {class: "sw", style: {background: C.series[i]}}), e.nombre), h("td", {class: tone(e.total_pct)}, fmt.pct(e.total_pct)), h("td", null, fmt.pct(e.anual_pct)), h("td", {class: "down"}, fmt.pct(e.caida_max_pct)), h("td", null, e.sharpe ?? "—"), h("td", null, e.operaciones), h("td", null, e.expuesto_pct + " %")))))),
      h("p", {class: "hint"}, `Precios reales desde ${fmt.date(d.fechas[0] + "T12:00")}, comisión de ${fmt.pct(d.comision_pct, false)} por operación. Cada señal usa solo datos ya conocidos ese día. No incluye impuestos.`));
    lines(box, {x: d.fechas.map(f => fmt.date(f + "T12:00")), series: d.estrategias.map((e, i) => ({name: e.nombre, color: C.series[i], values: e.curva.map(v => v * 100)})), zero: 100, label: "Resultado de cada estrategia"});
  }, $("strat"));
  await attempt(async () => {
    const d = await api("/api/t/escenarios?s=" + encodeURIComponent(sym)), b = d.bandas, k = v => v.map(x => x * 100), box = h("div");
    $("mc").replaceChildren(h("p", {class: "lead"}, `Si pusieras US$ 100 en ${sym}, en ${d.prob_perdida_pct} de cada 100 escenarios terminarías con pérdida tras un año.`), box, legend([{name: "Escenario central", color: C.ice}, {name: "Mitad de los casos", color: C.series[0]}, {name: "9 de cada 10 casos", color: "#3a5688"}]), h("p", {class: "hint"}, `${d.escenarios} recorridos armados con los rendimientos reales de los últimos 5 años. No es un pronóstico.`));
    lines(box, {x: d.dias.map(n => n ? `Día ${n}` : "Hoy"), series: [{color: "#3a5688", values: k(b.p95), band: k(b.p5)}, {color: C.series[0], values: k(b.p75), band: k(b.p25)}, {name: "Caso bueno (95 %)", color: "#3a5688", values: k(b.p95), dim: true}, {name: "Central", color: C.ice, values: k(b.p50)}, {name: "Caso malo (5 %)", color: "#3a5688", values: k(b.p5), dim: true}], y: v => "$" + fmt.num(v), zero: 100, label: "Escenarios a un año"});
  }, $("mc"));
}

async function plan() {
  const usd = readNum($("dca-usd")) || 50, sym = labSym;
  await attempt(async () => {
    const d = await api(`/api/t/aportes?s=${encodeURIComponent(sym)}&monto=${usd}&r=${$("dca-r").value}&comision=${fee}`), box = h("div");
    $("dca").replaceChildren(h("p", {class: "lead"}, `Con ${fmt.usd(usd)} al mes en ${sym} desde ${fmt.date(d.fechas[0] + "T12:00")}, habrías puesto ${fmt.usd(d.aportado)} y tendrías ${fmt.usd(d.valor)} (${fmt.pct(d.resultado_pct)}).`), legend([{name: "Valor", color: C.series[2]}, {name: "Lo que pusiste", color: C.mute}]), box, h("p", {class: "hint"}, "Precios reales, con dividendos y comisión. No garantiza resultados futuros."));
    lines(box, {x: d.fechas.map(f => fmt.date(f + "T12:00")), series: [{name: "Valor", color: C.series[2], values: d.curva}, {name: "Lo que pusiste", color: C.mute, values: d.puesto, dim: true}], y: v => "$" + fmt.num(v), height: 220, label: "Aportes mensuales"});
  }, $("dca"));
}

// ==================== CALENDARIO ====================
let country = "USD", impact = "med", events;
const CURVE = [["^IRX", "3 meses"], ["^FVX", "5 años"], ["^TNX", "10 años"], ["^TYX", "30 años"]];
const COUNTRY = {USD: "EE. UU.", EUR: "Zona euro", GBP: "Reino Unido", JPY: "Japón", CNY: "China", CAD: "Canadá", AUD: "Australia", NZD: "Nueva Zelanda", CHF: "Suiza", All: "Mundial"};
export const calendar = {
  mount(root) {
    root.append(head("Calendario", "Lo que puede mover los precios esta semana, en tu hora local."),
      h("div", {class: "cols-cal"}, h("section", {class: "panel"}, h("div", {class: "panel-top"}, h("h2", null, "Datos económicos"), h("div", {class: "filters"}, h("select", {"aria-label": "País", onchange: e => { country = e.target.value; eco(); }}, [["USD", "EE. UU."], ["", "Todos"]].map(([v, t]) => h("option", {value: v}, t))), h("select", {"aria-label": "Importancia", onchange: e => { impact = e.target.value; eco(); }}, [["med", "Importantes"], ["high", "Solo los más fuertes"], ["", "Todos"]].map(([v, t]) => h("option", {value: v}, t))))), h("div", {id: "eco"}, loading(6))),
        h("div", {class: "stack"}, panel("Próximos resultados de empresas", h("div", {id: "earn"}, loading(5))), panel("Tasas del Tesoro de EE. UU.", h("div", {id: "curve"})))));
    on("quotes", () => state.view === "calendario" && curve());
  },
  show() {
    track("curva", CURVE.map(c => c[0])); curve();
    attempt(async () => { events = await api("/api/t/calendario"); eco(); }, $("eco"));
    attempt(async () => {
      uni ||= await api("/api/t/mapa"); const now = Date.now() / 1000;
      const rows = uni.empresas.filter(r => r.resultados > now - 43200 && r.resultados < now + 45 * 86400).sort((a, b) => a.resultados - b.resultados).slice(0, 14);
      $("earn").replaceChildren(rows.length ? h("ul", {class: "rows"}, rows.map(r => h("li", null, h("button", {type: "button", class: "row-btn", onclick: () => select(r.s)}, logo(r.s, 28), h("span", null, h("b", null, r.s), h("small", null, r.n)), h("span", {class: "right"}, h("b", null, fmt.day(r.resultados * 1000)), h("small", null, r.estimado ? "Fecha estimada" : "Confirmada")))))) : empty("Sin resultados próximos entre las mayores empresas"));
    }, $("earn"));
  },
  hide() { track("curva", []); },
};
function eco() {
  if (!events) return;
  const rows = events.filter(e => (!country || e.pais === country) && (!impact || (impact === "high" ? e.impacto === "High" : ["High", "Medium"].includes(e.impacto))));
  const groups = Object.entries(Object.groupBy(rows, e => fmt.day(e.at))), today = fmt.day(Date.now());
  $("eco").replaceChildren(...(groups.length ? groups.map(([d, l]) => h("div", {class: "eco-day" + (d === today ? " today" : "")}, h("h3", null, d, d === today && h("span", {class: "state ok"}, "Hoy")), l.map(e => h("div", {class: "eco" + (new Date(e.at) < Date.now() ? " past" : "")}, h("time", null, fmt.time(e.at)), h("span", {class: "impact " + e.impacto, title: {High: "Impacto alto", Medium: "Impacto medio"}[e.impacto] || "Impacto bajo"}, h("i"), h("i"), h("i")), h("span", {class: "eco-name"}, h("b", null, e.t), h("small", null, COUNTRY[e.pais] || e.pais)), h("span", null, h("small", null, "Anterior"), e.prev || "—"), h("span", null, h("small", null, "Previsto"), e.est || "—"))))) : [empty("Sin datos con esos filtros")]));
}
function curve() {
  const pts = CURVE.map(([x, n]) => [n, quotes.get(x)?.p]).filter(p => p[1]);
  if (pts.length > 1) { lines($("curve"), {x: pts.map(p => p[0]), series: [{name: "Rendimiento anual", color: C.ice, values: pts.map(p => p[1])}], y: v => fmt.num(v) + " %", height: 300, label: "Curva de tasas"}); $("curve").lastElementChild.after(h("p", {class: "hint"}, "Lo que paga prestarle dinero al gobierno de EE. UU., según el plazo.")); }
}

// ==================== CUENTA ====================
export const account = {
  mount(root) { this.root = root; on("account", () => state.view === "conexion" && this.show()); on("link", () => { const e = $("lat"); if (e) e.textContent = link.latency + " ms"; }); setInterval(() => state.view === "conexion" && !document.hidden && usage(), 10000); },
  show() {
    const a = state.account, r = this.root, kv = rows => h("dl", {class: "kv"}, rows.map(([k, x]) => h("div", null, h("dt", null, k), h("dd", null, x))));
    const toggle = (id, label, text, value, set) => h("label", {class: "switch"}, h("span", null, h("b", null, label), h("small", null, text)), h("input", {type: "checkbox", role: "switch", id, checked: value, onchange: e => set(e.target.checked)}));
    const src = [["Wallbit", "Saldos, inversiones, movimientos y precio oficial", "https://wallbit.io"], ["Yahoo Finance", "Gráficos, noticias y empresas. Hasta 15 min de retraso", "https://finance.yahoo.com"], ["SEC", "Informes oficiales de las empresas", "https://www.sec.gov"], ["Forex Factory", "Calendario económico", "https://www.forexfactory.com/calendar"]];
    r.replaceChildren(head("Cuenta y ajustes", "Tu conexión con Wallbit, tu privacidad y cómo funciona Proofline."),
      h("div", {class: "cols-2"},
        h("section", {class: "panel"}, h("div", {class: "panel-top"}, h("h2", null, "Cuenta de Wallbit"), h("span", {class: "state " + (a ? "ok" : "")}, a ? "Conectada" : state.linked ? "En pausa" : "Sin conectar")),
          a ? kv([["Última lectura", fmt.stamp(a.at)], ["Servicios que responden", `${a.servicios.filter(x => x.ok).length} de ${a.servicios.length}`], ["Dónde está tu clave", WEB ? "Solo en esta pestaña" : "En tu equipo"], ["Plan de comisiones", fmt.pct(a.comision_app_pct, false) + " en la app"]]) : h("p", {class: "mute"}, state.accountError || "Conecta tu cuenta para ver tus datos reales."),
          a && h("details", null, h("summary", null, "Ver cada servicio"), h("div", {class: "services"}, a.servicios.map(x => h("div", {class: x.ok ? "ok" : "bad"}, h("i"), h("span", null, h("b", null, x.nombre), h("small", null, x.ok ? x.ruta : x.error)), h("em", null, x.ms + " ms"))))),
          h("div", {class: "actions gap"}, button(a ? "Cambiar cuenta" : "Conectar Wallbit", a ? "btn ghost" : "btn primary", () => emit("connect")), a && button("Actualizar", "btn ghost", () => loadAccount()), (a || state.linked) && button("Desconectar", "btn ghost", disconnect), h("a", {class: "btn ghost", href: "https://developer.wallbit.io/dashboard", target: "_blank", rel: "noopener noreferrer"}, "Administrar claves"))),
        h("section", {class: "panel"}, h("div", {class: "panel-top"}, h("h2", null, "Consultas a Wallbit"), h("span", {class: "state", id: "use-state"}, "—")), h("div", {class: "meter"}, h("i", {id: "use-bar"})), h("div", {id: "use-text", class: "mute"}, "Midiendo…"), toggle("set-auto", "Actualizar sola", "Cada 5 minutos, solo con la página a la vista", prefs.get("auto", true), x => prefs.set("auto", x)), h("p", {class: "hint"}, "Proofline agrupa las consultas y espera si Wallbit lo pide."))),
      h("div", {class: "cols-2"},
        panel("Privacidad y pantalla", toggle("set-private", "Ocultar saldos", "Difumina tus montos, útil si compartes pantalla", prefs.get("privado", false), x => { prefs.set("privado", x); document.body.classList.toggle("private", x); }),
          toggle("set-notify", "Avisos de alertas", "Notificaciones del navegador cuando se cumple un precio", "Notification" in window && Notification.permission === "granted", async x => { if (x && "Notification" in window) { const p = await Notification.requestPermission(); if (p !== "granted") toast("Actívalas en los permisos del navegador.", "error"); } else toast("Se desactivan en los permisos del navegador."); this.show(); }),
          h("div", {class: "actions gap"}, button("Borrar ajustes de este navegador", "btn ghost small", () => modal("Borrar ajustes", (body, m) => body.append(h("p", null, "Se borrarán tu lista, tus alertas y la posición de las ventanas. Tu cuenta de Wallbit no cambia."), h("div", {class: "actions gap"}, button("Borrar", "btn sell", () => { for (const k of Object.keys(localStorage)) if (k.startsWith("pl:")) localStorage.removeItem(k); location.reload(); }), button("Cancelar", "btn ghost", () => m.close()))))))),
        panel("Qué puede hacer Proofline", h("ul", {class: "checks"}, [[1, "Leer saldos, inversiones y movimientos"], [1, "Consultar precios oficiales y comisiones"], [1, "Comprobar que una compra apareció en tu historial"], [0, "Mover dinero o comprar sin que lo confirmes"], [0, "Guardar tu clave en internet"]].map(([y, t]) => h("li", {class: y ? "ok" : "bad"}, icon(y ? "check" : "cross", 15), y ? t : "No puede: " + t.toLowerCase()))), h("p", {class: "hint"}, WEB ? "Tu clave queda en esta pestaña y se borra al cerrarla. Viaja cifrada a Proofline solo para consultar Wallbit; no se guarda ni se registra." : "Tu clave queda en este equipo."))),
      panel("Datos y avisos legales", h("ul", {class: "rows"}, src.map(([n, d, u]) => h("li", null, h("span", null, h("b", null, n), h("small", {class: "mute"}, " " + d)), h("a", {href: u, target: "_blank", rel: "noopener noreferrer"}, "Abrir")))), h("p", {class: "hint"}, "Respuesta de Proofline: ", h("b", {id: "lat"}, (link.latency ?? "—") + " ms"), ". Gráficos con ", h("a", {href: "https://www.tradingview.com/", target: "_blank", rel: "noopener noreferrer"}, "Lightweight Charts de TradingView"), "."), h("details", null, h("summary", null, "Aviso legal"), h("p", {class: "hint"}, "Proofline es un proyecto independiente y no pertenece a Wallbit. La información es general y no es una recomendación personal. Toda inversión puede perder valor."))));
    usage();
  },
};
async function usage() {
  let u; try { u = await api("/api/w/consumo"); } catch { return; }
  const el = $("use-state"); if (!el) return;
  const left = Math.max(u.pausa_s, pause.left());
  el.className = "state " + (left ? "bad" : "ok"); el.textContent = left ? "En pausa" : "Disponible";
  $("use-bar").style.width = Math.min(100, u.minuto / u.tope * 100) + "%";
  $("use-text").textContent = left ? `Wallbit pidió esperar ${Math.ceil(left / 60)} min.` : `${u.minuto} de ${u.tope} en el último minuto`;
}
async function disconnect() {
  if (WEB) { key.set(""); dropAccount(); emit("account"); toast("Cuenta desconectada.", "ok"); return; }
  await attempt(async () => { await api("/api/disconnect", {}); dropAccount(); await loadAccount(true); emit("account"); toast("Cuenta desconectada.", "ok"); });
}
