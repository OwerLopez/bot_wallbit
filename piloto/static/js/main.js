// Arranque: navegación, cinta de precios, reloj de la bolsa y conexión.
import {$, h, api, button, delta, dropAccount, emit, fmt, icon, key, link, loadAccount, prefs, on, poll, quotes, retryFailed, select, startPolling, state, toast, track, WEB, FIXED} from "./core.js";
import * as terminal from "./terminal.js";
import {market, multi, portfolio, agent, lab, calendar, account} from "./views.js";
import {checkAlerts, TOOLS} from "./herramientas.js";
import {commands} from "./paleta.js";
import {modal, openTool, restore, toolbar} from "./ventanas.js";

const VIEWS = {terminal: ["Terminal", "terminal", terminal], graficos: ["Gráficos", "grid", multi], mercado: ["Mercado", "market", market], cartera: ["Cartera", "portfolio", portfolio], agente: ["Agente", "agent", agent],
  laboratorio: ["Laboratorio", "lab", lab], calendario: ["Calendario", "calendar", calendar], conexion: ["Cuenta", "account", account]};
const mounted = new Set();

function view(name) {
  if (!VIEWS[name]) name = "terminal";
  const before = VIEWS[state.view][2], change = () => {
    for (const k of Object.keys(VIEWS)) $("view-" + k).hidden = k !== name;
    for (const b of document.querySelectorAll("[data-view]")) b.dataset.view === name ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current");
  };
  if (state.view !== name) before.hide?.();
  state.view = name;
  $("guide").hidden = name !== "terminal" || prefs.get("guia", false);
  document.title = `${VIEWS[name][0]} · Proofline`;
  if (location.hash.slice(1) !== name) history.replaceState(null, "", "#" + name);
  const run = () => { change(); if (!mounted.has(name)) { mounted.add(name); VIEWS[name][2].mount($("view-" + name)); } VIEWS[name][2].show?.(); };
  if (document.startViewTransition && !matchMedia("(prefers-reduced-motion: reduce)").matches && mounted.size) document.startViewTransition(run); else run();
}

// ---------- barra lateral ----------
const railBtn = ([k, [t, i]]) => h("button", {type: "button", class: "rail-btn", data: {view: k}, onclick: () => view(k)}, icon(i, 22), h("span", null, t));
$("rail").append(...Object.entries(VIEWS).filter(([k]) => k !== "conexion").map(railBtn));
$("rail-end").append(railBtn(["conexion", VIEWS.conexion]));
$("guide-close").addEventListener("click", () => { prefs.set("guia", true); $("guide").hidden = true; });
$("step-find").addEventListener("click", () => $("search").click());
$("step-risk").addEventListener("click", () => emit("risk"));
$("step-link").addEventListener("click", () => $("account-btn").click());
on("risk", () => { state.wantRisk = state.symbol; view("agente"); });
$("help-top").addEventListener("click", help);
toolbar($("toolbar-list"), TOOLS);
$("help").append(icon("help", 20)); $("help").addEventListener("click", help);
// En el teléfono, lo que no cabe abajo va en «Más».
$("more").prepend(icon("grid", 21));
$("more").addEventListener("click", () => modal("Más", (body, m) => body.append(h("div", {class: "more"},
  ["graficos", "laboratorio", "calendario", "conexion"].map(k => button([icon(VIEWS[k][1], 20), VIEWS[k][0]], "more-btn", () => { m.close(); view(k); })), button([icon("help", 20), "Ayuda"], "more-btn", () => { m.close(); help(); }),
  [["calculadora", "Calculadora", "calc"], ["alertas", "Alertas", "bell"], ["noticias", "Noticias", "news"], ["mundo", "Bolsas del mundo", "globe"], ["cambio", "Dólares y soles", "exchange"]].map(([id, t, i]) => button([icon(i, 20), t], "more-btn", () => { m.close(); openTool(id); }))))));

// ---------- atajos ----------
const KEYS = [["Ctrl K  o  /", "Buscar un activo o escribir una orden"], ["B", "Preparar una compra"], ["S", "Preparar una venta"], ["1 a 7", "Cambiar el periodo del gráfico"], ["A", "Alertas de precio"], ["N", "Noticias"], ["?", "Ver esta ayuda"]];
const PHRASES = ["compra 5 de NVDA", "analiza TSLA", "compara SPY QQQ", "alerta AAPL 350"];
function help() {
  modal("Ayuda", (body, m) => body.append(h("ol", {class: "steps"}, [["Busca un activo", "Escribe su nombre o símbolo arriba, por ejemplo NVDA."], ["Mira su riesgo", "El Agente te dice cuánto podría moverse y cuánto te cuesta."], ["Conecta Wallbit", "Con una clave de solo lectura ves tu dinero y tus inversiones."], ["Revisa y decide", "Ves el costo total antes de confirmar. La decisión siempre es tuya."]].map(([t, x]) => h("li", null, h("b", null, t), h("span", null, x)))), h("h3", null, "Atajos de teclado"), h("dl", {class: "kv keys"}, KEYS.map(([k, t]) => h("div", null, h("dt", null, t), h("dd", null, h("kbd", null, k))))), h("h3", null, "También puedes escribir en el buscador"), h("div", {class: "chips"}, PHRASES.map(p => button(p, "chip", () => { m.close(); emit("palette", p); })))));
}
addEventListener("keydown", e => {
  if (e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName) || document.querySelector("dialog[open]")) return;
  const k = e.key.toLowerCase();
  if (k === "?") help();
  else if (k === "a") openTool("alertas");
  else if (k === "n") openTool("noticias");
  else if (k === "b" || k === "s") { e.preventDefault(); view("terminal"); terminal.setSide(k === "b" ? "BUY" : "SELL"); }
  else if (/^[1-7]$/.test(k) && state.view === "terminal") terminal.setRange(+k - 1);
});

// ---------- buscador ----------
const palette = commands(view);
$("search").prepend(icon("search", 16));
$("search").addEventListener("click", () => palette());
on("palette", palette); on("view", view); on("connect", () => connect());

// ---------- cinta ----------
function tape() {
  const list = state.session?.cinta || [], cells = () => list.map(x => [x, quotes.get(x)]).filter(([, q]) => q).map(([x, q]) => h("button", {type: "button", class: "tick", tabindex: -1, onclick: () => select(x)}, h("span", null, FIXED[x] || x), h("b", null, fmt.price(q.p)), delta(q.c)));
  const run = $("tape-run");
  if (run.children.length === list.length * 2) { [...run.children].forEach((el, i) => { const x = list[i % list.length], q = quotes.get(x); if (q) { el.children[1].textContent = fmt.price(q.p); el.children[2].replaceWith(delta(q.c)); } }); return; }
  run.replaceChildren(...cells(), ...cells());
}
on("quotes", () => { tape(); checkAlerts(); });

// ---------- reloj ----------
async function session() { try { state.session = await api("/api/t/sesion"); track("cinta", state.session.cinta); } catch { /* se reintenta en un minuto */ } clock(); }
function clock() {
  const s = state.session, el = $("clock"); if (!s) return;
  el.dataset.open = String(s.abierta);
  let sub = "EE. UU. en vivo";
  if (!s.abierta && s.abre) { const m = Math.max(0, Math.floor((new Date(s.abre) - Date.now()) / 60000)); sub = m < 1 ? "abriendo" : `abre en ${m >= 1440 ? Math.floor(m / 1440) + " d " : ""}${Math.floor(m % 1440 / 60)} h ${m % 60} min`; }
  el.replaceChildren(h("i"), h("span", null, h("b", null, s.abierta ? "Bolsa abierta" : "Bolsa cerrada"), h("small", null, sub)));
}

// ---------- cuenta ----------
on("account", () => {
  const a = state.account, el = $("account-btn");
  el.dataset.on = String(Boolean(a || state.linked));
  el.replaceChildren(h("i"), a ? h("span", null, h("small", null, "Tu cuenta"), h("b", null, fmt.usd(a.patrimonio_usd ?? a.corriente_usd + a.inversion_usd))) : state.linked ? h("span", null, h("small", null, "Wallbit"), h("b", null, "En pausa")) : h("span", null, h("b", null, "Conectar Wallbit")));
});
$("account-btn").addEventListener("click", () => state.account || state.linked ? view("cartera") : connect());
function connect() { $("connect-error").hidden = true; $("connect-where").textContent = WEB ? "Queda solo en esta pestaña y se borra al cerrarla. Proofline la usa para consultar Wallbit; no la guarda ni la registra." : "Se guarda en el almacén seguro de tu equipo."; $("connect").showModal(); }
$("connect-form").addEventListener("submit", async e => {
  e.preventDefault();
  const input = $("connect-key"), value = input.value.trim(), b = $("connect-go"); input.value = "";
  b.disabled = true; b.textContent = "Comprobando…";
  try {
    dropAccount();
    if (WEB) { key.set(value); state.account = await api("/api/w/cuenta"); state.accountError = ""; state.linked = true; emit("account"); }
    else { await api("/api/connect", {key: value}); await loadAccount(true); }
    $("connect").close(); toast("Wallbit conectado.", "ok");
  } catch (err) { if (WEB) key.set(""); $("connect-error").textContent = err.message; $("connect-error").hidden = false; }
  finally { b.disabled = false; b.textContent = "Conectar"; }
});
for (const b of document.querySelectorAll("[data-close]")) b.addEventListener("click", () => b.closest("dialog").close());

// ---------- estado ----------
let offline = false, probe;
on("link", () => {
  if (!link.ok && !offline) { offline = true; $("offline").hidden = false; probe = setInterval(recover, 3000); }
  else if (link.ok && offline) { offline = false; clearInterval(probe); $("offline").hidden = true; retryFailed(); emit("online"); poll(true); loadAccount(true); session(); }
});
// Si el programa se reinició, su llave cambió y hay que recargar la página.
async function recover() {
  try {
    const r = await fetch("/", {cache: "no-store", signal: AbortSignal.timeout(2500)});
    if (!r.ok) return;
    const fresh = (await r.text()).match(/name="token" content="([^"]*)"/)?.[1], mine = document.querySelector('meta[name="token"]').content;
    if (fresh != null && fresh !== mine) { location.reload(); return; }
    link.ok = true; emit("link");
  } catch { /* sigue sin conexión */ }
}
on("link", () => { const el = $("link"); el.dataset.ok = String(link.ok); el.lastElementChild.textContent = link.ok ? `En línea, ${link.latency} ms` : "Sin conexión"; });
addEventListener("hashchange", () => { const k = location.hash.slice(1); if (VIEWS[k]) view(k); });
on("symbol", sym => { document.body.dataset.tone = "flat"; });

async function nextEvent() {
  try {
    const list = (await api("/api/t/calendario")).filter(e => e.pais === "USD" && e.impacto === "High" && new Date(e.at) > Date.now()), el = $("next");
    el.hidden = !list.length;
    if (list.length) { el.replaceChildren(icon("calendar", 13), `Próximo dato: ${list[0].t}, ${fmt.day(list[0].at)} ${fmt.time(list[0].at)}`); el.onclick = () => view("calendario"); }
  } catch { /* opcional */ }
}
await session();
view(location.hash.slice(1) || "terminal");
startPolling();
loadAccount(true);
setInterval(session, 60000); setInterval(clock, 15000); setInterval(() => !document.hidden && prefs.get("auto", true) && state.account && loadAccount(true), 300000);
document.body.classList.toggle("private", prefs.get("privado", false));
nextEvent(); setInterval(nextEvent, 600000);
restore();
document.body.classList.add("ready");
