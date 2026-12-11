const TOKEN = document.querySelector("meta[name=token]").content;
const $ = id => document.getElementById(id);
const usd = n => Number(n || 0).toLocaleString("en-US", {style: "currency", currency: "USD"});
const KIND = {probe: "Compra de prueba", main: "Compra principal", exit: "Venta", fund: "Traspaso", manual: "Compra en la app"};
const STATE = {SENDING: "enviando", ACCEPTED: "aceptada, sin confirmar", WAITING: "espera tu compra", PARTIAL: "ejecutada en parte", UNKNOWN: "en duda, se está buscando", DIVERGENT: "no cuadra, revísala", FILLED: "ejecutada", REJECTED: "rechazada", CANCELLED: "cancelada", EXPIRED: "vencida"};
let live = false, plan = null;

function el(tag, text, cls) { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; }
function fill(node, ...kids) { node.replaceChildren(...kids); }

async function call(path, body) {
  const r = await fetch(path, {method: body ? "POST" : "GET", headers: {"X-Piloto-Token": TOKEN, "Content-Type": "application/json"}, body: body && JSON.stringify(body)});
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Revisa el monto y la pérdida máxima.");
  return data;
}
const form = () => ({text: $("text").value, amount: Number($("amount").value), max_loss_pct: Number($("loss").value), allow_funding: $("fund").checked});

async function act(btn, fn) {
  $("err").textContent = ""; btn.disabled = true;
  try { render(await fn()); } catch (e) { $("err").textContent = e.message; }
  btn.disabled = false; gate();
}
function gate() { $("arm").disabled = !(live && plan && $("confirm").value.trim().toUpperCase() === "INVERTIR"); }

$("text").addEventListener("input", e => {
  const t = e.target.value.replace(/(\d),(?=\d{3}(?!\d))/g, "$1").replace(/,(?=\d)/g, ".");
  const loss = t.match(/(\d+(?:\.\d+)?)\s*(?:%|por ?ciento)/i);
  const money = t.match(/\$\s*(\d+(?:\.\d+)?)/) || t.match(/(\d+(?:\.\d+)?)\s*(?:usd|d[oó]lar)/i);
  if (loss) $("loss").value = loss[1];
  if (money) $("amount").value = money[1];
  gate();
});
$("amount").addEventListener("input", gate); $("confirm").addEventListener("input", gate);
$("analyze").onclick = e => act(e.target, () => call("/api/real/analyze", form()));
$("arm").onclick = e => act(e.target, async () => { const r = await call("/api/real/arm", {plan, confirm: $("confirm").value}); $("confirm").value = ""; return r; });
$("assist").onclick = e => act(e.target, () => call("/api/real/assist", form()));
$("stop").onclick = e => act(e.target, () => call("/api/real/stop", {}));
$("sell").onclick = e => { if (confirm("¿Vender toda la posición de Proofline a precio de mercado?")) act(e.target, () => call("/api/real/sell", {})); };
$("receipt").onclick = async () => {
  const blob = new Blob([JSON.stringify(await call("/api/real/receipt"), null, 2)], {type: "application/json"});
  const a = el("a"); a.href = URL.createObjectURL(blob); a.download = "recibo-proofline.json"; a.click(); URL.revokeObjectURL(a.href);
};

function rows(dl, pairs) { fill(dl, ...pairs.flatMap(([k, v]) => [el("dt", k), el("dd", v)])); }

function render(s) {
  live = s.live; plan = s.state === "PLAN LISTO" ? s.plan.ticket.id : null;
  $("st").textContent = s.state; $("msg").textContent = s.message;
  $("state").className = "state " + (s.state === "INVERTIDO" ? "ok" : ["ERROR", "REVISAR", "PLAN RECHAZADO", "VENDE AHORA", "CONFIRMAR DE NUEVO", "VIGILANCIA INTERRUMPIDA"].includes(s.state) ? "bad" : "");
  $("livebox").hidden = !s.live; $("liveoff").hidden = s.live;
  fill($("tags"),
    el("span", s.account.ok ? "Wallbit vinculado" : "Wallbit sin vincular", "tag " + (s.account.ok ? "ok" : "bad")),
    el("span", s.live ? "Dinero real activado" : "Solo lectura", "tag " + (s.live ? "warn" : "")),
    el("span", s.market_open ? "Bolsa abierta" : "Bolsa cerrada · abre " + new Date(s.next_open).toLocaleString("es", {weekday: "short", hour: "2-digit", minute: "2-digit"}), "tag " + (s.market_open ? "ok" : "")),
    el("span", s.ai ? "Comité Claude" : "Decide por reglas", "tag"));
  const a = s.account;
  if (a.ok) {
    const dl = el("dl");
    rows(dl, [["Cuenta corriente", usd(a.checking)], ["Disponible para invertir", usd(a.invest_cash)], ["Comisión por operación", a.fee_pct + "%"],
      ...Object.entries(a.holdings).map(([k, v]) => [k, Number(v).toFixed(6) + " acc."])]);
    fill($("account"), dl);
  } else fill($("account"), el("p", a.error || "Cargando…", "mute"));

  const d = s.plan && s.plan.decision, v = s.plan && s.plan.verdict;
  if (d) {
    const block = (t, x) => { const b = el("div", null, "op"); b.append(el("strong", t), el("p", x)); return b; };
    const kids = [block("Elige " + d.simbolo + " · " + d.fuente, d.razon)];
    if (d.a_favor !== d.razon) kids.push(block("A favor", d.a_favor));
    kids.push(block("En contra", d.en_contra)); if (d.nota) kids.push(el("p", d.nota, "mute small"));
    $("decision").className = ""; fill($("decision"), ...kids);
    $("checksec").hidden = false;
    fill($("checks"), ...v.checks.map(c => { const li = el("li"); li.append(el("strong", c.ok ? "✓ " : "✕ "), c.text); li.style.color = c.ok ? "" : "var(--bad)"; return li; }));
  } else { $("decision").className = "mute"; $("decision").textContent = "Aún no hay análisis. Escribe tu mandato y pulsa «Analizar sin invertir»."; $("checksec").hidden = true; }

  const p = s.position;
  $("possec").hidden = !p.symbol; $("sell").hidden = !(s.holding && s.live);
  if (p.symbol) rows($("position"), [["Activo", p.symbol], ["Acciones", p.shares.toFixed(6)], ["Invertido", usd(p.cost)], ["Valor actual", usd(p.value)], ["Resultado", p.pnl_pct.toFixed(2) + "%"], ["Límite de pérdida", p.stop_pct + "%"]]);

  const ops = [...s.intents, ...s.open.filter(o => !s.intents.some(i => i.id === o.id))];
  $("recsec").hidden = !ops.length;
  fill($("ops"), ...ops.map(i => {
    const li = el("li"); li.append(el("strong", `${KIND[i.kind] || "Movimiento externo"} · ${i.symbol} · ${STATE[i.state]}`));
    const r = i.result;
    if (i.state === "FILLED" && r.uuid) li.append(el("div", `${r.shares.toFixed(6)} acciones a ${usd(r.price)} = ${usd(r.usd)}. Efectivo: ${usd(r.cash_before)} → ${usd(r.cash_after)}`), el("div", "Transacción Wallbit " + r.uuid, "mute small"));
    if (r.error) li.append(el("div", r.error, "mute small"));
    if (!s.running && s.open.some(o => o.id === i.id)) {
      const no = el("button", "Comprobé en la app que no se ejecutó"), yes = el("button", "Comprobé que sí se ejecutó");
      no.onclick = () => { if (confirm("¿Seguro que no aparece en tu app de Wallbit? Si sí se ejecutó, podrías comprar dos veces.")) act(no, () => call("/api/real/resolve", {intent: i.id, executed: false})); };
      yes.onclick = () => act(yes, () => call("/api/real/resolve", {intent: i.id, executed: true}));
      li.append(el("br"), no, " ", yes);
    }
    return li;
  }));
  fill($("events"), ...s.events.map(e => { const li = el("li"); li.append(el("time", new Date(e.ts).toLocaleTimeString("es")), e.text); return li; }));
  if (!$("amount").value) $("amount").placeholder = "máx. " + s.hard_cap;
  gate();
}
async function tick() { try { render(await call("/api/real/status")); } catch (e) { $("st").textContent = "SIN CONEXIÓN"; $("msg").textContent = "El panel no responde. Revisa la ventana donde se ejecuta Proofline."; $("state").className = "state bad"; } }
tick(); setInterval(tick, 3000);
