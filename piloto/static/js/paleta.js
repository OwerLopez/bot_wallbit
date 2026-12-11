// Buscador de activos y órdenes escritas en español.
import {$, api, emit, fmt, h, icon, logo, quotes, select, watch} from "./core.js";
import {addAlert, floatChart} from "./herramientas.js";
import {closeAll, openTool, tile} from "./ventanas.js";

// ---------- buscador de comandos ----------
export function commands(view) {
  const dlg = $("palette"), input = $("palette-input"), list = $("palette-list");
  let items = [], at = 0, timer, version = 0;
  const go = (label, hint, run, ico = "right") => ({label, hint, run, ico});
  const base = () => [["terminal", "Terminal"], ["graficos", "Varios gráficos a la vez"], ["mercado", "Mercado y mapa de calor"], ["cartera", "Tu cartera"], ["agente", "Agente de análisis"], ["laboratorio", "Laboratorio: comparar y probar estrategias"], ["calendario", "Calendario económico"], ["conexion", "Cuenta y conexión con Wallbit"]].map(([v, t]) => go(t, "Ir", () => view(v)))
    .concat([["calculadora", "Calculadora de posición", "calc"], ["alertas", "Alertas de precio", "bell"], ["noticias", "Noticias", "news"], ["mundo", "Bolsas del mundo", "globe"], ["cambio", "Dólares y soles", "exchange"]].map(([id, t, i]) => go(t, "Herramienta", () => openTool(id), i)))
    .concat([go("Desprender el gráfico en una ventana", "Ventana", () => floatChart(), "pop"), go("Ordenar ventanas", "Ventana", tile, "grid"), go("Cerrar todas las ventanas", "Ventana", closeAll, "close")]);
  function parse(q) {  // órdenes en español, sin adivinar: solo lo que reconoce
    const t = q.toLowerCase().trim();
    let m = t.match(/^(compra|comprar|invierte|invertir|vende|vender)\s+(?:us\$|\$)?\s*([\d.]+)\s*(?:d[oó]lares|usd)?\s*(?:de|en)?\s+([a-z.\-]{1,10})$/);
    if (m) return [go(`${/^v/.test(m[1]) ? "Vender" : "Comprar"} ${fmt.usd(+m[2])} de ${m[3].toUpperCase()}`, "Preparar orden", () => { select(m[3].toUpperCase()); emit("ticket", {side: /^v/.test(m[1]) ? "SELL" : "BUY", amount: +m[2]}); }, "terminal")];
    if ((m = t.match(/^alerta\s+([a-z.\-]{1,10})\s+(?:a\s+)?\$?([\d.]+)$/))) return [go(`Avisarme cuando ${m[1].toUpperCase()} llegue a ${fmt.usd(+m[2])}`, "Crear alerta", () => addAlert(m[1].toUpperCase(), +m[2]), "bell")];
    if ((m = t.match(/^compara[r]?\s+(.+)$/))) return [go(`Comparar ${m[1].toUpperCase()}`, "Laboratorio", () => { view("laboratorio"); emit("compare", m[1].toUpperCase().split(/[\s,]+|\sY\s/).filter(x => x && x !== "Y")); }, "lab")];
    if ((m = t.match(/^(?:analiza|riesgo)\s+([a-z.\-]{1,10})$/))) return [go(`Analizar ${m[1].toUpperCase()}`, "Agente", () => { view("agente"); emit("analyze", m[1].toUpperCase()); }, "agent")];
    return [];
  }
  const paint = () => {
    list.replaceChildren(...items.map((it, i) => h("li", {role: "option", id: "opt-" + i, "aria-selected": String(i === at), class: i === at ? "on" : "", onclick: () => run(i), onpointermove: () => { if (at !== i) { at = i; mark(); } }}, it.sym ? logo(it.sym, 26) : icon(it.ico), h("span", null, h("b", null, it.label), it.sub && h("small", null, it.sub)), h("em", null, it.hint))));
    mark();
  };
  const mark = () => { [...list.children].forEach((li, i) => { li.classList.toggle("on", i === at); li.setAttribute("aria-selected", String(i === at)); if (i === at) li.scrollIntoView({block: "nearest"}); }); input.setAttribute("aria-activedescendant", "opt-" + at); };
  const run = i => { const it = items[i]; if (!it) return; dlg.close(); it.run(); };
  const asset = x => ({label: x.s, sub: x.n, hint: x.tipo || "Activo", sym: x.s, run: () => select(x.s)});
  async function find() {
    const q = input.value.trim(), v = ++version;
    const cmd = parse(q), own = base().filter(i => !q || i.label.toLowerCase().includes(q.toLowerCase()));
    items = q ? [...cmd, ...own] : [...watch.slice(0, 5).map(x => asset({s: x, n: quotes.get(x) ? fmt.usd(quotes.get(x).p) : "", tipo: "Seguimiento"})), ...own];
    at = 0; paint();
    if (!q || cmd.length) return;
    clearTimeout(timer);
    timer = setTimeout(async () => { try { const found = await api("/api/t/buscar?q=" + encodeURIComponent(q)); if (v === version) { items = [...found.map(asset), ...own]; at = 0; paint(); } } catch { /* quedan las opciones locales */ } }, 180);
  }
  input.addEventListener("input", find);
  input.addEventListener("keydown", e => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); at = (at + (e.key === "ArrowDown" ? 1 : -1) + items.length) % Math.max(1, items.length); mark(); }
    else if (e.key === "Enter") { e.preventDefault(); run(at); }
  });
  const show = (text = "") => { input.value = text; if (!dlg.open) dlg.showModal(); input.focus(); find(); };
  addEventListener("keydown", e => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
    if ((e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey)) || (e.key === "/" && !typing)) { e.preventDefault(); show(); }
  });
  dlg.addEventListener("click", e => { if (e.target === dlg) dlg.close(); });
  return show;
}
