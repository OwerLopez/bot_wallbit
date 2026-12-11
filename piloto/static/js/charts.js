// Gráficos: velas (TradingView Lightweight Charts) y figuras SVG propias.
import {createChart, CandlestickSeries, LineSeries, AreaSeries, BarSeries, HistogramSeries, LineStyle, PriceScaleMode} from "/static/vendor/lightweight-charts.js";
import {h, s, fmt, tone, tradable} from "./core.js";

export const C = {up: "#3fd69b", down: "#ff6d7f", ink: "#eef2fb", mute: "#98a3bb", grid: "rgba(150,175,230,.07)", ice: "#afd6f0",
  series: ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]};

// ---------- indicadores ----------
const sma = (p, n) => { let sum = 0; return p.map((x, i) => { sum += x - (i >= n ? p[i - n] : 0); return i >= n - 1 ? sum / n : null; }); };
const ema = (p, n) => { const k = 2 / (n + 1); let e = p[0]; return p.map(x => e += k * (x - e)); };
function rsi(p, n = 14) {
  let up = 0, dn = 0;
  return p.map((x, i) => {
    if (!i) return null;
    const d = x - p[i - 1], a = Math.max(d, 0), b = Math.max(-d, 0);
    if (i <= n) { up += a / n; dn += b / n; if (i < n) return null; } else { up = (up * (n - 1) + a) / n; dn = (dn * (n - 1) + b) / n; }
    return dn ? 100 - 100 / (1 + up / dn) : 100;
  });
}
function bands(p, n = 20) {
  const m = sma(p, n);
  const sd = p.map((_, i) => i < n - 1 ? null : Math.sqrt(p.slice(i - n + 1, i + 1).reduce((a, x) => a + (x - m[i]) ** 2, 0) / n));
  return [m.map((x, i) => x == null ? null : x + 2 * sd[i]), m.map((x, i) => x == null ? null : x - 2 * sd[i])];
}
export const INDICATORS = {vol: "Volumen", sma20: "Media 20", sma50: "Media 50", sma200: "Media 200", ema9: "EMA 9", boll: "Bollinger", rsi: "RSI 14", macd: "MACD"};

// ---------- gráfico principal ----------
export class PriceChart {
  constructor(box, {mini = false, candles = false, onHover} = {}) {
    this.box = box; this.mini = mini; this.candles = candles; this.versus = null; this.onHover = onHover; this.series = []; this.lines = []; this.type = "velas"; this.ind = new Set(["vol"]);
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    this.chart = createChart(box, {
      autoSize: true,
      layout: {background: {type: "solid", color: "transparent"}, textColor: C.mute, fontFamily: "Manrope, system-ui, sans-serif", fontSize: 11, attributionLogo: false, panes: {separatorColor: "rgba(150,175,230,.14)", enableResize: true}},
      grid: {vertLines: {color: mini ? "transparent" : C.grid}, horzLines: {color: C.grid}},
      rightPriceScale: {borderVisible: false}, timeScale: {borderVisible: false, rightOffset: mini ? 1 : 4, tickMarkFormatter: (t, kind) => this.tick(t, kind)},
      crosshair: {vertLine: {color: "#6f86b4", labelBackgroundColor: "#26365a"}, horzLine: {color: "#6f86b4", labelBackgroundColor: "#26365a"}},
      localization: {locale: "es-PE", priceFormatter: fmt.price, timeFormatter: t => this.intraday ? fmt.stamp(t * 1000) : fmt.date(t * 1000)},
    });
    this.dot = h("span", {class: "live-dot" + (reduced ? " still" : ""), "aria-hidden": "true", hidden: true});
    box.append(this.dot);
    this.chart.timeScale().subscribeVisibleLogicalRangeChange(() => this.place());
    this.chart.subscribeCrosshairMove(p => {
      const i = p.time == null ? null : this.index?.get(p.time);
      this.onHover?.(i == null ? null : this.data.velas[i], i);
    });
    this.observer = new ResizeObserver(() => requestAnimationFrame(() => this.place()));
    this.observer.observe(box);
  }
  tick(t, kind) {
    const o = kind === 0 ? {year: "numeric"} : kind === 1 ? {month: "short"} : kind === 2 ? {day: "numeric", month: "short"} : {hour: "2-digit", minute: "2-digit", hour12: false};
    return new Intl.DateTimeFormat("es-PE", o).format(new Date(t * 1000));
  }
  place() {
    const last = this.data?.velas.at(-1);
    if (!last || !this.main) return;
    const x = this.chart.timeScale().timeToCoordinate(last[0]), y = this.main.priceToCoordinate(last[4]);
    this.dot.hidden = x == null || y == null;
    if (x != null && y != null) this.dot.style.transform = `translate(${x}px,${y}px)`;
  }
  add(kind, options, data, pane = 0) {
    const series = this.chart.addSeries(kind, {priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, ...options}, pane);
    series.setData(data);
    this.series.push(series);
    return series;
  }
  set(data, keep) {
    const same = keep && this.data && this.data.s === data.s && this.data.rango === data.rango;
    const view = same ? this.chart.timeScale().getVisibleLogicalRange() : null;
    this.data = data;
    this.intraday = ["1D", "5D", "1M"].includes(data.rango);
    this.index = new Map(data.velas.map((v, i) => [v[0], i]));
    this.chart.applyOptions({timeScale: {timeVisible: this.intraday, secondsVisible: false}});
    this.draw();
    const ts = this.chart.timeScale();
    if (view) ts.setVisibleLogicalRange(view);
    else if (data.desde) { const from = data.velas.findIndex(v => v[0] >= data.desde); ts.setVisibleLogicalRange({from, to: data.velas.length + (this.mini ? 0 : 4)}); }
    else ts.fitContent();
    requestAnimationFrame(() => this.place());
  }
  draw() {
    for (const x of this.series) this.chart.removeSeries(x);
    while (this.chart.panes().length > 1) this.chart.removePane(this.chart.panes().length - 1);
    this.series = [];
    const v = this.data.velas, close = v.map(x => x[4]), up = close.at(-1) >= (this.data.prev ?? close[this.data.desde ? Math.max(0, v.findIndex(x => x[0] >= this.data.desde)) : 0]);
    const col = up ? C.up : C.down, line = arr => arr.map((y, i) => y == null ? {time: v[i][0]} : {time: v[i][0], value: y}), ohlc = v.map(x => ({time: x[0], open: x[1], high: x[2], low: x[3], close: x[4]}));
    const on = k => !this.mini && this.ind.has(k);
    if (on("vol")) {
      const vol = this.add(HistogramSeries, {priceScaleId: "vol", priceFormat: {type: "volume"}}, v.map((x, i) => ({time: x[0], value: x[5], color: (i && x[4] < v[i - 1][4]) ? "rgba(255,109,127,.28)" : "rgba(63,214,155,.26)"})));
      vol.priceScale().applyOptions({scaleMargins: {top: .84, bottom: 0}});
    }
    const base = {priceLineVisible: !this.mini, lastValueVisible: true};
    if (this.mini ? this.candles : this.type === "velas") this.main = this.add(CandlestickSeries, {...base, upColor: C.up, downColor: C.down, wickUpColor: C.up, wickDownColor: C.down, borderVisible: false}, ohlc);
    else if (this.type === "barras" && !this.mini) this.main = this.add(BarSeries, {...base, upColor: C.up, downColor: C.down}, ohlc);
    else this.main = this.add(AreaSeries, {...base, lineColor: col, lineWidth: 2, topColor: up ? "rgba(63,214,155,.34)" : "rgba(255,109,127,.34)", bottomColor: "rgba(10,14,26,0)", crosshairMarkerVisible: true}, line(close));
    this.main.priceScale().applyOptions({scaleMargins: {top: .08, bottom: on("vol") ? .18 : .08}});
    this.dot.style.setProperty("--c", col);
    if (this.data.prev) this.main.createPriceLine({price: this.data.prev, color: "rgba(160,178,215,.55)", lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: this.mini ? "" : "Cierre anterior"});
    for (const l of this.lines) this.main.createPriceLine({price: l.price, color: C.ice, lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: true, title: l.title});
    if (this.versus && !this.mini) this.add(LineSeries, {color: C.series[1], lineWidth: 2, lastValueVisible: true, title: this.versus.s}, this.versus.velas.map(x => ({time: x[0], value: x[4]})));
    if (on("sma20")) this.add(LineSeries, {color: C.series[0], lineWidth: 1.5}, line(sma(close, 20)));
    if (on("sma50")) this.add(LineSeries, {color: C.series[3], lineWidth: 1.5}, line(sma(close, 50)));
    if (on("sma200")) this.add(LineSeries, {color: C.series[4], lineWidth: 1.5}, line(sma(close, 200)));
    if (on("ema9")) this.add(LineSeries, {color: C.series[6], lineWidth: 1.5}, line(ema(close, 9)));
    if (on("boll")) for (const b of bands(close)) this.add(LineSeries, {color: "rgba(175,214,240,.5)", lineWidth: 1}, line(b));
    let pane = 0;
    if (on("rsi")) {
      const r = this.add(LineSeries, {color: C.series[6], lineWidth: 1.5, lastValueVisible: true, priceFormat: {type: "price", precision: 0, minMove: 1}}, line(rsi(close)), ++pane);
      for (const x of [30, 70]) r.createPriceLine({price: x, color: "rgba(160,178,215,.4)", lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: ""});
    }
    if (on("macd")) {
      const m = ema(close, 12).map((x, i) => x - ema26(close)[i]), sig = ema(m, 9);
      ++pane;
      this.add(HistogramSeries, {}, v.map((x, i) => ({time: x[0], value: m[i] - sig[i], color: m[i] >= sig[i] ? "rgba(63,214,155,.5)" : "rgba(255,109,127,.5)"})), pane);
      this.add(LineSeries, {color: C.series[0], lineWidth: 1.5}, line(m), pane);
      this.add(LineSeries, {color: C.series[1], lineWidth: 1.5}, line(sig), pane);
    }
    if (!this.mini) this.chart.panes().forEach((p, i) => p.priceScale("right").applyOptions({mode: this.versus && !i ? PriceScaleMode.Percentage : PriceScaleMode.Normal}));
    const panes = this.chart.panes();
    panes.forEach((p, i) => p.setStretchFactor(i ? 1 : 3.6));
  }
  setLines(lines) { this.lines = lines; if (this.data) this.draw(); }
  onPick(fn) {  // el siguiente clic en el gráfico elige un precio
    this.box.classList.add("picking");
    const done = p => { this.chart.unsubscribeClick(done); this.box.classList.remove("picking"); const y = p?.point && this.main.coordinateToPrice(p.point.y); fn(y ?? null); };
    this.chart.subscribeClick(done);
    this.cancelPick = () => done(null);
  }
  shot() { return this.chart.takeScreenshot(); }
  destroy() { this.observer.disconnect(); this.chart.remove(); this.dot.remove(); }
}
let memo = [];
function ema26(p) { if (memo[0] !== p) memo = [p, ema(p, 26)]; return memo[1]; }

// ---------- línea pequeña ----------
export function spark(data, w = 78, hgt = 28, up) {
  const svg = s("svg", {viewBox: `0 0 ${w} ${hgt}`, width: w, height: hgt, class: "spark " + (up == null ? tone(data.at(-1) - data[0]) : up ? "up" : "down"), "aria-hidden": "true"});
  if (data.length < 2) return svg;
  const lo = Math.min(...data), hi = Math.max(...data), k = hi - lo || 1;
  const pts = data.map((y, i) => [(i / (data.length - 1) * w).toFixed(1), (hgt - 3 - (y - lo) / k * (hgt - 6)).toFixed(1)]);
  svg.append(s("polygon", {points: `0,${hgt} ${pts.join(" ")} ${w},${hgt}`}), s("polyline", {points: pts.join(" ")}));
  return svg;
}

// ---------- globo de ayuda compartido ----------
const tip = h("div", {class: "tip", role: "status", hidden: true});
export function showTip(e, ...content) {
  if (!tip.isConnected) document.body.append(tip);
  tip.replaceChildren(...content);
  tip.hidden = false;
  const r = tip.getBoundingClientRect();
  tip.style.transform = `translate(${Math.max(6, Math.min(e.clientX + 14, innerWidth - r.width - 8))}px,${Math.max(6, Math.min(e.clientY + 14, innerHeight - r.height - 8))}px)`;
}
export const hideTip = () => { tip.hidden = true; };
addEventListener("scroll", hideTip, true);

// ---------- líneas comparadas ----------
const resized = new ResizeObserver(list => { for (const {target: b} of list) if (b.chart && b.clientWidth && Math.abs(b.clientWidth - b.chartWidth) > 24) requestAnimationFrame(() => lines(b, b.chart)); });
export function lines(box, options) {
  const {x, series, y = fmt.num, height = 260, zero, label} = options;
  box.chart = options; box.chartWidth = box.clientWidth; resized.observe(box);
  const W = Math.max(320, Math.round(box.clientWidth || 900)), H = height, L = 8, R = 62, T = 12, B = 24, all = series.flatMap(q => [...q.values, ...(q.band || [])]).filter(v => v != null).concat(zero ?? []);
  let lo = Math.min(...all), hi = Math.max(...all);
  const raw = (hi - lo || 1) / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].find(k => k * mag >= raw) * mag;
  lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step; if (hi === lo) hi = lo + step;
  const n = x.length, px = i => L + i / (n - 1) * (W - L - R), py = v => T + (hi - v) / (hi - lo) * (H - T - B);
  const svg = s("svg", {viewBox: `0 0 ${W} ${H}`, class: "lines", role: "img", "aria-label": label});
  for (let i = 0; i <= Math.round((hi - lo) / step); i++) {
    const v = Number((lo + step * i).toPrecision(10));
    svg.append(s("line", {x1: L, x2: W - R, y1: py(v), y2: py(v), class: "gridline"}), s("text", {x: W - R + 8, y: py(v) + 4}, y(v)));
  }
  if (zero != null) svg.append(s("line", {x1: L, x2: W - R, y1: py(zero), y2: py(zero), class: "zeroline"}));
  for (let i = 0; i < 6; i++) { const k = Math.round(i * (n - 1) / 5); svg.append(s("text", {x: px(k), y: H - 6, "text-anchor": i === 0 ? "start" : i === 5 ? "end" : "middle"}, x[k])); }
  for (const q of series) {
    const d = q.values.map((v, i) => [v, i]).filter(([v]) => v != null).map(([v, i], k) => `${k ? "L" : "M"}${px(i).toFixed(1)} ${py(v).toFixed(1)}`).join("");
    if (q.band) svg.append(s("path", {d: d + q.band.map((v, i) => [v, i]).filter(([v]) => v != null).reverse().map(([v, i]) => `L${px(i).toFixed(1)} ${py(v).toFixed(1)}`).join("") + "Z", class: "band", style: {fill: q.color}}));
    else svg.append(s("path", {d, class: "serie" + (q.dim ? " dim" : ""), style: {stroke: q.color}, pathLength: 1}));
  }
  const cross = s("line", {y1: T, y2: H - B, class: "cross", visibility: "hidden"}); svg.append(cross);
  svg.addEventListener("pointermove", e => {
    const m = svg.getScreenCTM(); if (!m) return;
    const i = Math.max(0, Math.min(n - 1, Math.round(((e.clientX - m.e) / m.a - L) / (W - L - R) * (n - 1))));
    cross.setAttribute("x1", px(i)); cross.setAttribute("x2", px(i)); cross.setAttribute("visibility", "visible");
    showTip(e, h("strong", null, x[i]), ...series.filter(q => !q.band && q.name).map(q => h("div", {class: "tip-row"}, h("i", {style: {background: q.color}}), h("span", null, q.name), h("b", null, y(q.values[i])))));
  });
  svg.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); hideTip(); });
  box.replaceChildren(svg);
}
export const legend = items => h("div", {class: "legend"}, items.map(q => h("span", null, h("i", {style: {background: q.color}}), q.name, q.extra && h("b", {class: q.tone || ""}, q.extra))));

// ---------- dona ----------
export function donut(parts, center, sub) {
  const total = parts.reduce((a, p) => a + p.value, 0), r = 62, len = 2 * Math.PI * r;
  const svg = s("svg", {viewBox: "0 0 160 160", class: "donut", role: "img", "aria-label": parts.map(p => `${p.name} ${fmt.pct(p.value / total * 100, false)}`).join(", ")}, s("circle", {cx: 80, cy: 80, r, class: "track"}));
  let at = 0;
  for (const p of parts.filter(q => q.value > 0)) {
    const part = p.value / total * len, gap = parts.length > 1 ? 3 : 0;
    const ring = s("circle", {cx: 80, cy: 80, r, class: "slice", style: {stroke: p.color, "stroke-dasharray": `${Math.max(1, part - gap)} ${len}`, "stroke-dashoffset": -at}});
    ring.addEventListener("pointermove", e => showTip(e, h("strong", null, p.name), h("div", null, `${fmt.usd(p.value)} · ${fmt.pct(p.value / total * 100, false)}`)));
    ring.addEventListener("pointerleave", hideTip);
    svg.append(ring); at += part;
  }
  svg.append(s("text", {x: 80, y: 80, class: "donut-main"}, center), s("text", {x: 80, y: 98, class: "donut-sub"}, sub));
  return svg;
}

// ---------- medidor de tendencia ----------
export function gauge(score, label) {
  const a = Math.PI * (1 - (score + 100) / 200), x = 100 + Math.cos(a) * 66, y = 96 - Math.sin(a) * 66;
  const arc = (from, to) => { const p = v => { const t = Math.PI * (1 - v); return `${100 + Math.cos(t) * 80} ${96 - Math.sin(t) * 80}`; }; return `M${p(from)}A80 80 0 0 1 ${p(to)}`; };
  return s("svg", {viewBox: "0 0 200 124", class: "gauge", role: "img", "aria-label": `Tendencia ${label}, ${score} de 100`},
    s("path", {d: arc(0, .195), class: "g1"}), s("path", {d: arc(.205, .395), class: "g2"}), s("path", {d: arc(.405, .595), class: "g3"}), s("path", {d: arc(.605, .795), class: "g4"}), s("path", {d: arc(.805, 1), class: "g5"}),
    s("line", {x1: 100, y1: 96, x2: x, y2: y, class: "needle"}), s("circle", {cx: 100, cy: 96, r: 5, class: "hub"}), s("text", {x: 100, y: 120, class: "gauge-label " + (score >= 20 ? "up" : score <= -20 ? "down" : "")}, label));
}

// ---------- mapa de calor del mercado ----------
export function heatColor(c, max = 4) {
  const k = Math.max(-1, Math.min(1, (c || 0) / max)), mix = (a, b) => a.map((x, i) => Math.round(x + (b[i] - x) * Math.abs(k) ** .75));
  return `rgb(${mix([38, 45, 64], k >= 0 ? [22, 140, 96] : [190, 48, 70]).join(",")})`;
}
function squarify(items, x, y, w, hgt) {  // rectángulos lo más cuadrados posible
  const out = [], total = items.reduce((a, i) => a + i.v, 0), rest = items.map(i => ({...i, a: i.v / total * w * hgt}));
  while (rest.length) {
    const side = Math.min(w, hgt); let row = [], sum = 0, best = Infinity;
    while (rest.length) {
      const next = sum + rest[0].a, t = next / side, worst = Math.max(...[...row, rest[0]].map(i => Math.max(t / (i.a / t), (i.a / t) / t)));
      if (worst > best) break;
      best = worst; sum = next; row.push(rest.shift());
    }
    const t = sum / side; let off = 0;
    for (const i of row) { const l = i.a / t; out.push(w >= hgt ? {...i, x, y: y + off, w: t, h: l} : {...i, x: x + off, y, w: l, h: t}); off += l; }
    if (w >= hgt) { x += t; w -= t; } else { y += t; hgt -= t; }
  }
  return out;
}
export function treemap(box, rows, pick) {
  const W = box.clientWidth, H = box.clientHeight;
  if (!W || !H) return;
  const groups = Object.entries(Object.groupBy(rows, r => r.sector)).map(([name, list]) => ({name, list: list.toSorted((a, b) => b.m - a.m), v: list.reduce((a, r) => a + r.m ** .62, 0)})).sort((a, b) => b.v - a.v);
  const nodes = [];
  for (const g of squarify(groups, 0, 0, W, H)) {
    const head = g.h > 46 && g.w > 60 ? 17 : 0;
    if (head) nodes.push(h("span", {class: "tm-sector", style: {left: g.x + 4 + "px", top: g.y + 1 + "px", width: g.w - 8 + "px"}}, g.name));
    for (const t of squarify(g.list.map(r => ({...r, v: r.m ** .62})), g.x + 1, g.y + head, g.w - 2, g.h - head - 1)) {
      const big = t.w > 36 && t.h > 20, size = Math.max(9, Math.min(20, Math.sqrt(t.w * t.h) / 5));
      const cell = h("button", {type: "button", class: "tm-cell", "aria-label": `${t.s}, ${fmt.pct(t.c)}`, style: {left: t.x + 1 + "px", top: t.y + 1 + "px", width: Math.max(1, t.w - 2) + "px", height: Math.max(1, t.h - 2) + "px", background: heatColor(t.c), "font-size": size + "px"}, onclick: () => pick(t.s)},
        big && h("b", null, t.s), big && t.w > 46 && t.h > size * 2.6 && h("small", null, fmt.pct(t.c)));
      cell.addEventListener("pointermove", e => showTip(e, h("strong", null, `${t.s} · ${t.n}`), h("div", null, `${fmt.usd(t.p)} · ${fmt.pct(t.c)}`), h("div", {class: "mute"}, `${t.sector} · vale US$ ${fmt.big(t.m)}`)));
      cell.addEventListener("pointerleave", hideTip);
      nodes.push(cell);
    }
  }
  box.replaceChildren(...nodes);
}

// ---------- matriz ----------
export function matrix(names, data) {
  const color = v => `rgb(${(v >= 0 ? [[38, 45, 64], [44, 112, 205]] : [[38, 45, 64], [205, 96, 40]]).reduce((a, b) => a.map((x, i) => Math.round(x + (b[i] - x) * Math.abs(v)))).join(",")})`;
  return h("div", {class: "table-wrap"}, h("table", {class: "matrix"}, h("thead", null, h("tr", null, h("th"), names.map(n => h("th", {scope: "col"}, n)))),
    h("tbody", null, names.map(a => h("tr", null, h("th", {scope: "row"}, a), names.map(b => h("td", {style: {background: color(data[a][b])}, title: `${a} y ${b}`}, fmt.num(data[a][b]))))))));
}
export function bars(items, {max, f = fmt.pct} = {}) {
  const top = max || Math.max(...items.map(i => Math.abs(i.value)), .01);
  return h("div", {class: "bars"}, items.map(i => h("div", {class: "bar-row"}, h("span", null, i.name), h("div", {class: "bar-track"}, h("i", {class: tone(i.value), style: {width: Math.abs(i.value) / top * 50 + "%", [i.value >= 0 ? "left" : "right"]: "50%"}})), h("b", {class: tone(i.value)}, f(i.value)))));
}
export function columns(groups, colors, f = fmt.big) {  // barras agrupadas por año
  const top = Math.max(...groups.flatMap(g => g.values.map(v => Math.abs(v || 0))), 1);
  return h("div", {class: "cols"}, groups.map(g => h("div", {class: "col"}, h("div", {class: "col-bars"}, g.values.map((v, i) => {
    const b = h("i", {class: v < 0 ? "neg" : "", style: {height: Math.max(2, Math.abs(v || 0) / top * 100) + "%", background: colors[i]}, tabindex: 0, "aria-label": `${g.name}: ${f(v)}`});
    b.addEventListener("pointermove", e => showTip(e, h("strong", null, g.name), h("div", null, "US$ " + f(v)))); b.addEventListener("pointerleave", hideTip);
    return b;
  })), h("span", null, g.name))));
}
export {tradable};
