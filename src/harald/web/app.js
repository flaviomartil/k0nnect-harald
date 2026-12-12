// harald dashboard. reads api/data once and draws it. it never writes: there is
// nothing to write to. all text reaches the page through textContent.
"use strict";

const $ = (id) => document.getElementById(id);
const LANE_H = 46;
const AXIS_H = 26;
const MAX_LANES = 10;
const MAX_ROWS = 300;
const SIG_SUFFIX = "-0000-1000-8000-00805f9b34fb";

function el(tag, props, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else node.setAttribute(k, v);
  }
  for (const kid of kids) node.append(kid);
  return node;
}

const hex4 = (n) => "0x" + n.toString(16).padStart(4, "0");
const spaced = (hex) => hex.replace(/(..)(?=.)/g, "$1 ");
const shortUuid = (u) => (u && u.startsWith("0000") && u.endsWith(SIG_SUFFIX) ? u.slice(4, 8) : u);
const dirLabel = (d) => (d === "out" ? "phone → device" : "device → phone");
const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

function target(e) {
  if (e.kind === "rfcomm") return `ch=${e.channel}`;
  const u = shortUuid(e.uuid);
  if (u) return u.length > 8 ? u.slice(0, 8) + "…" : u;
  return e.handle == null ? "-" : `h=${hex4(e.handle)}`;
}

function fmtTime(t, step) {
  const places = step >= 1 ? 0 : Math.min(6, Math.ceil(-Math.log10(step)));
  return `+${t.toFixed(places)}s`;
}

function fmtDuration(s) {
  if (s >= 3600) return [(s / 3600).toFixed(1), "h"];
  if (s >= 120) return [(s / 60).toFixed(1), "min"];
  return [s >= 10 ? s.toFixed(0) : s.toFixed(1), "s"];
}

function fmtStamp(iso) {
  if (!iso) return ["undated", ""];
  const d = new Date(iso);
  if (isNaN(d)) return [iso, ""];
  const pad = (n) => String(n).padStart(2, "0");
  return [
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`,
    `${pad(d.getHours())}:${pad(d.getMinutes())}`,
  ];
}

// wrap each match of the query's words in <mark>, as dom nodes
function marked(text, words) {
  const frag = document.createDocumentFragment();
  const lower = text.toLowerCase();
  let at = 0;
  while (at < text.length) {
    let best = -1;
    let len = 0;
    for (const w of words) {
      const i = lower.indexOf(w, at);
      if (i !== -1 && (best === -1 || i < best)) [best, len] = [i, w.length];
    }
    if (best === -1) break;
    frag.append(text.slice(at, best), el("mark", { text: text.slice(best, best + len) }));
    at = best + len;
  }
  frag.append(text.slice(at));
  return frag;
}

const words = (q) => q.toLowerCase().split(/\s+/).filter(Boolean);

// --- the timeline ------------------------------------------------------------------

const tl = {
  events: [],
  hay: [],
  lanes: [],
  laneOf: [],
  shown: [], // indexes into events that pass the filters, in time order
  passes: null,
  t0: 0,
  t1: 1,
  min: 0,
  max: 1,
  selected: -1,
  hover: -1,
  ops: new Map(), // op -> on
  dir: "",
  conn: "",
  query: "",
  colors: {},
};

function setupTimeline(data) {
  tl.events = data.events;
  tl.hay = tl.events.map((e) =>
    [
      `#${e.i}`, e.op, e.kind, dirLabel(e.dir), e.dir === "out" ? "phone->device" : "device->phone",
      `c=${hex4(e.conn)}`, e.uuid || "", shortUuid(e.uuid) || "",
      e.handle == null ? "" : `h=${hex4(e.handle)}`,
      e.channel == null ? "" : `ch=${e.channel}`,
      spaced(e.hex), e.hex,
    ].join(" ").toLowerCase()
  );

  // lanes: one per characteristic or channel, in order of first appearance
  const keys = new Map();
  for (const e of tl.events) {
    const key = `${e.conn}|${e.kind}|${e.kind === "rfcomm" ? e.channel : e.uuid || e.handle}`;
    if (!keys.has(key)) {
      keys.set(key, { label: target(e), sub: `${e.kind} · c=${hex4(e.conn)}`, count: 0 });
    }
    keys.get(key).count += 1;
    e._key = key;
  }
  let lanes = [...keys.entries()];
  if (lanes.length > MAX_LANES) {
    const keep = new Set(
      [...lanes].sort((a, b) => b[1].count - a[1].count).slice(0, MAX_LANES - 1).map((l) => l[0])
    );
    const rest = lanes.filter((l) => !keep.has(l[0]));
    lanes = lanes.filter((l) => keep.has(l[0]));
    lanes.push(["other", { label: "other", sub: plural(rest.length, "more target"), count: 0 }]);
  }
  const index = new Map(lanes.map((l, i) => [l[0], i]));
  tl.lanes = lanes.map((l) => l[1]);
  tl.laneOf = tl.events.map((e) => (index.has(e._key) ? index.get(e._key) : lanes.length - 1));

  const last = tl.events.length ? tl.events[tl.events.length - 1].t : 0;
  const pad = Math.max(last * 0.02, 0.05);
  tl.min = -pad;
  tl.max = last + pad;
  tl.t0 = tl.min;
  tl.t1 = tl.max;

  // op chips, most common first
  const counts = new Map();
  for (const e of tl.events) counts.set(e.op, (counts.get(e.op) || 0) + 1);
  const chips = $("f-ops");
  for (const [op, n] of [...counts.entries()].sort((a, b) => b[1] - a[1])) {
    tl.ops.set(op, true);
    const b = el("button", { type: "button", "aria-pressed": "true" }, op, el("span", { class: "n", text: String(n) }));
    b.addEventListener("click", () => {
      tl.ops.set(op, !tl.ops.get(op));
      b.setAttribute("aria-pressed", String(tl.ops.get(op)));
      refilter();
    });
    chips.append(b);
  }

  const conns = [...new Set(tl.events.map((e) => e.conn))].sort((a, b) => a - b);
  for (const c of conns) $("f-conn").append(el("option", { value: String(c), text: `c=${hex4(c)}` }));
  $("f-conn").addEventListener("change", (ev) => { tl.conn = ev.target.value; refilter(); });

  for (const b of $("f-dir").querySelectorAll("button")) {
    b.addEventListener("click", () => {
      tl.dir = b.dataset.value;
      for (const o of $("f-dir").querySelectorAll("button")) o.setAttribute("aria-pressed", String(o === b));
      refilter();
    });
  }
  $("ev-search").addEventListener("input", (ev) => { tl.query = ev.target.value; refilter(); });
  $("zoom-in").addEventListener("click", () => zoom(0.5));
  $("zoom-out").addEventListener("click", () => zoom(2));
  $("zoom-fit").addEventListener("click", () => setView(tl.min, tl.max));
  $("ev-prev").addEventListener("click", () => step(-1));
  $("ev-next").addEventListener("click", () => step(1));

  bindChart();
  bindOverview();
  readColors();
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { readColors(); draw(); });
  new ResizeObserver(() => draw()).observe($("chart-wrap"));
  refilter();
}

function readColors() {
  const css = getComputedStyle(document.documentElement);
  for (const name of ["paper", "panel", "ink", "muted", "faint", "rule", "red", "red-wash"]) {
    tl.colors[name] = css.getPropertyValue(`--${name}`).trim();
  }
  tl.colors.mono = css.getPropertyValue("--mono").trim();
  tl.colors.sans = css.getPropertyValue("--sans").trim();
}

function refilter() {
  const q = tl.query.trim().toLowerCase();
  const ws = words(q);
  tl.passes = new Uint8Array(tl.events.length);
  tl.shown = [];
  tl.events.forEach((e, i) => {
    if (!tl.ops.get(e.op)) return;
    if (tl.dir && e.dir !== tl.dir) return;
    if (tl.conn && String(e.conn) !== tl.conn) return;
    if (q && !tl.hay[i].includes(q) && !ws.every((w) => tl.hay[i].includes(w))) return;
    tl.passes[i] = 1;
    tl.shown.push(i);
  });
  draw();
}

// first index in `list` (event indexes, time order) whose time is >= t
function lowerBound(list, t) {
  let lo = 0;
  let hi = list.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (tl.events[list[mid]].t < t) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

function setView(t0, t1) {
  const full = tl.max - tl.min;
  let span = Math.min(Math.max(t1 - t0, 0.001), full);
  let start = t0;
  if (start < tl.min) start = tl.min;
  if (start + span > tl.max) start = tl.max - span;
  tl.t0 = start;
  tl.t1 = start + span;
  draw();
}

function zoom(factor, around) {
  const span = tl.t1 - tl.t0;
  const pivot = around == null ? tl.t0 + span / 2 : around;
  const next = span * factor;
  setView(pivot - ((pivot - tl.t0) / span) * next, pivot + ((tl.t1 - pivot) / span) * next);
}

function select(i, reveal) {
  tl.selected = i;
  if (reveal && i >= 0) {
    const t = tl.events[i].t;
    const span = tl.t1 - tl.t0;
    if (t < tl.t0 || t > tl.t1) return setView(t - span / 2, t + span / 2);
  }
  draw();
}

function step(by) {
  if (!tl.shown.length) return;
  let at = tl.shown.indexOf(tl.selected);
  if (at === -1) at = by > 0 ? lowerBound(tl.shown, tl.t0) - 1 : lowerBound(tl.shown, tl.t1);
  at = Math.min(tl.shown.length - 1, Math.max(0, at + by));
  select(tl.shown[at], true);
}

function sizeCanvas(canvas, height) {
  const dpr = window.devicePixelRatio || 1;
  const width = canvas.parentElement.clientWidth;
  if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    canvas.style.height = `${height}px`;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);
  return [ctx, width];
}

const gutter = (width) => (width < 620 ? 84 : 132);
const xOf = (t, width) => gutter(width) + ((t - tl.t0) / (tl.t1 - tl.t0)) * (width - gutter(width) - 8);
const tOf = (x, width) => tl.t0 + ((x - gutter(width)) / (width - gutter(width) - 8)) * (tl.t1 - tl.t0);
const markH = (len) => 5 + Math.min(1, Math.log2(len + 1) / 8) * (LANE_H / 2 - 9);

function niceStep(span, slots) {
  const raw = span / Math.max(2, slots);
  const pow = Math.pow(10, Math.floor(Math.log10(raw)));
  for (const m of [1, 2, 5, 10]) if (m * pow >= raw) return m * pow;
  return 10 * pow;
}

function draw() {
  drawChart();
  drawOverview();
  renderRows();
  renderDetail();
}

function drawChart() {
  const canvas = $("chart");
  const lanes = Math.max(1, tl.lanes.length);
  const height = lanes * LANE_H + AXIS_H;
  const [ctx, width] = sizeCanvas(canvas, height);
  const c = tl.colors;
  const g = gutter(width);
  const bottom = lanes * LANE_H;

  // axis and grid
  const stepT = niceStep(tl.t1 - tl.t0, (width - g) / 110);
  ctx.font = `11px ${c.mono}`;
  ctx.textBaseline = "middle";
  ctx.fillStyle = c.muted;
  ctx.strokeStyle = c.rule;
  ctx.lineWidth = 1;
  for (let t = Math.ceil(tl.t0 / stepT) * stepT; t <= tl.t1 + 1e-9; t += stepT) {
    const x = Math.round(xOf(t, width)) + 0.5;
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, bottom + 5);
    ctx.stroke();
    ctx.textAlign = x > width - 40 ? "right" : "left";
    ctx.fillText(fmtTime(Math.abs(t) < 1e-9 ? 0 : t, stepT), x + (ctx.textAlign === "right" ? -4 : 4), bottom + 14);
  }

  // lanes
  ctx.textAlign = "left";
  tl.lanes.forEach((lane, i) => {
    const mid = i * LANE_H + LANE_H / 2;
    ctx.strokeStyle = c.rule;
    ctx.beginPath();
    ctx.moveTo(g, mid + 0.5);
    ctx.lineTo(width, mid + 0.5);
    ctx.stroke();
    ctx.fillStyle = c.ink;
    ctx.font = `12.5px ${c.mono}`;
    ctx.fillText(lane.label, 0, mid - 7, g - 10);
    ctx.fillStyle = c.muted;
    ctx.font = `10.5px ${c.mono}`;
    ctx.fillText(lane.sub, 0, mid + 8, g - 10);
  });
  ctx.save(); // the clip keeps marks from running under the labels
  ctx.beginPath();
  ctx.rect(g - 2, 0, width - g + 2, bottom);
  ctx.clip();

  // marks: filtered-out ones faint, then the ones that pass
  const all = tl.events;
  let lo = 0;
  let hi = all.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (all[m].t < tl.t0) lo = m + 1; else hi = m; }
  const first = lo;
  for (const pass of [0, 1]) {
    for (let i = first; i < all.length && all[i].t <= tl.t1; i++) {
      if (tl.passes[i] !== pass) continue;
      const e = all[i];
      const x = Math.round(xOf(e.t, width));
      const mid = tl.laneOf[i] * LANE_H + LANE_H / 2;
      const h = markH(e.len);
      ctx.fillStyle = pass ? (e.dir === "out" ? c.red : c.ink) : c.faint;
      ctx.globalAlpha = pass ? 1 : 0.45;
      if (e.dir === "out") ctx.fillRect(x - 1, mid - h, 2, h);
      else ctx.fillRect(x - 1, mid + 1, 2, h);
    }
  }
  ctx.globalAlpha = 1;

  // the hovered and the selected event
  for (const [i, strong] of [[tl.hover, false], [tl.selected, true]]) {
    if (i < 0 || all[i].t < tl.t0 || all[i].t > tl.t1) continue;
    const e = all[i];
    const x = Math.round(xOf(e.t, width));
    const mid = tl.laneOf[i] * LANE_H + LANE_H / 2;
    const h = markH(e.len);
    if (strong) {
      ctx.strokeStyle = c.red;
      ctx.setLineDash([2, 3]);
      ctx.beginPath();
      ctx.moveTo(x + 0.5, 0);
      ctx.lineTo(x + 0.5, bottom);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    ctx.strokeStyle = strong ? c.red : c.ink;
    ctx.lineWidth = strong ? 1.5 : 1;
    const top = e.dir === "out" ? mid - h : mid + 1;
    ctx.strokeRect(x - 4.5, top - 3.5, 9, h + 7);
    ctx.lineWidth = 1;
  }
  ctx.restore();

  if (!all.length) {
    ctx.fillStyle = c.muted;
    ctx.font = `13px ${c.sans}`;
    ctx.fillText("this capture has no att or rfcomm events.", g, LANE_H / 2);
  }
}

function drawOverview() {
  const [ctx, width] = sizeCanvas($("overview"), 40);
  const c = tl.colors;
  const g = gutter(width);
  const w = width - g - 8;
  const span = tl.max - tl.min;
  ctx.font = `10.5px ${c.mono}`;
  ctx.textBaseline = "middle";
  ctx.fillStyle = c.muted;
  ctx.fillText("whole capture", 0, 20, g - 10);

  const bins = Math.max(1, Math.floor(w / 3));
  const counts = new Float64Array(bins);
  for (const i of tl.shown) {
    counts[Math.min(bins - 1, Math.floor(((tl.events[i].t - tl.min) / span) * bins))] += 1;
  }
  const peak = Math.max(1, ...counts);
  ctx.fillStyle = c.ink;
  for (let b = 0; b < bins; b++) {
    if (!counts[b]) continue;
    const h = 3 + (Math.sqrt(counts[b] / peak)) * 27;
    ctx.fillRect(g + b * 3, 36 - h, 2, h);
  }
  // the window in view
  const x0 = g + ((tl.t0 - tl.min) / span) * w;
  const x1 = g + ((tl.t1 - tl.min) / span) * w;
  ctx.fillStyle = c["red-wash"];
  ctx.fillRect(x0, 0, Math.max(2, x1 - x0), 40);
  ctx.strokeStyle = c.red;
  ctx.lineWidth = 1.5;
  ctx.strokeRect(x0 + 0.75, 0.75, Math.max(2, x1 - x0) - 1.5, 38.5);
}

function hit(x, y, width) {
  const lane = Math.floor(y / LANE_H);
  if (lane < 0 || lane >= tl.lanes.length || x < gutter(width) - 6) return -1;
  const t = tOf(x, width);
  const reach = ((tl.t1 - tl.t0) / (width - gutter(width))) * 7;
  let best = -1;
  let bestD = Infinity;
  for (let k = lowerBound(tl.shown, t - reach); k < tl.shown.length; k++) {
    const i = tl.shown[k];
    const d = Math.abs(tl.events[i].t - t);
    if (tl.events[i].t > t + reach) break;
    if (tl.laneOf[i] === lane && d < bestD) [best, bestD] = [i, d];
  }
  return best;
}

function bindChart() {
  const canvas = $("chart");
  const tip = $("tip");
  let drag = null;

  const at = (ev) => {
    const r = canvas.getBoundingClientRect();
    return [ev.clientX - r.left, ev.clientY - r.top, r.width];
  };

  canvas.addEventListener("pointerdown", (ev) => {
    const [x, , width] = at(ev);
    drag = { x, t0: tl.t0, t1: tl.t1, width, moved: false };
    canvas.setPointerCapture(ev.pointerId);
  });
  canvas.addEventListener("pointermove", (ev) => {
    const [x, y, width] = at(ev);
    if (drag) {
      const dx = x - drag.x;
      if (Math.abs(dx) > 3) drag.moved = true;
      if (drag.moved) {
        canvas.classList.add("dragging");
        tip.hidden = true;
        const dt = (dx / (width - gutter(width) - 8)) * (drag.t1 - drag.t0);
        setView(drag.t0 - dt, drag.t1 - dt);
      }
      return;
    }
    const i = hit(x, y, width);
    if (i !== tl.hover) { tl.hover = i; drawChart(); }
    if (i < 0) { tip.hidden = true; return; }
    const e = tl.events[i];
    const bytes = e.len ? spaced(e.hex.slice(0, 48)) + (e.len > 24 ? " …" : "") : "no payload";
    tip.textContent = `#${e.i}  +${e.t.toFixed(3)}s  ${e.op}  ${target(e)}\n${bytes}`;
    tip.hidden = false;
    const left = Math.min(x + 12, width - tip.offsetWidth - 4);
    tip.style.left = `${Math.max(0, left)}px`;
    tip.style.top = `${Math.max(0, y - tip.offsetHeight - 10)}px`;
  });
  const end = (ev) => {
    if (!drag) return;
    const wasClick = !drag.moved;
    drag = null;
    canvas.classList.remove("dragging");
    if (wasClick && ev.type === "pointerup") {
      const [x, y, width] = at(ev);
      const i = hit(x, y, width);
      if (i >= 0) select(i, false);
    }
  };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);
  canvas.addEventListener("pointerleave", () => { tip.hidden = true; if (tl.hover !== -1) { tl.hover = -1; drawChart(); } });
  canvas.addEventListener("dblclick", (ev) => { const [x, , width] = at(ev); zoom(0.4, tOf(x, width)); });
  canvas.addEventListener("wheel", (ev) => {
    const [x, , width] = at(ev);
    if (ev.ctrlKey || ev.metaKey) {
      ev.preventDefault();
      zoom(Math.exp(ev.deltaY * 0.01), tOf(Math.max(x, gutter(width)), width));
    } else if (Math.abs(ev.deltaX) > Math.abs(ev.deltaY)) {
      ev.preventDefault();
      const dt = (ev.deltaX / (width - gutter(width))) * (tl.t1 - tl.t0);
      setView(tl.t0 + dt, tl.t1 + dt);
    }
  }, { passive: false });
  canvas.addEventListener("keydown", (ev) => {
    const keys = {
      ArrowRight: () => step(1), ArrowLeft: () => step(-1),
      "+": () => zoom(0.5), "=": () => zoom(0.5), "-": () => zoom(2), "0": () => setView(tl.min, tl.max),
    };
    if (keys[ev.key]) { ev.preventDefault(); keys[ev.key](); }
  });
}

function bindOverview() {
  const canvas = $("overview");
  let dragging = false;
  const move = (ev) => {
    const r = canvas.getBoundingClientRect();
    const g = gutter(r.width);
    const frac = Math.min(1, Math.max(0, (ev.clientX - r.left - g) / (r.width - g - 8)));
    const span = tl.t1 - tl.t0;
    const mid = tl.min + frac * (tl.max - tl.min);
    setView(mid - span / 2, mid + span / 2);
  };
  canvas.addEventListener("pointerdown", (ev) => { dragging = true; canvas.setPointerCapture(ev.pointerId); move(ev); });
  canvas.addEventListener("pointermove", (ev) => { if (dragging) move(ev); });
  canvas.addEventListener("pointerup", () => { dragging = false; });
  canvas.addEventListener("pointercancel", () => { dragging = false; });
}

let rowsKey = "";
function renderRows() {
  const lo = lowerBound(tl.shown, tl.t0);
  let hi = lo;
  while (hi < tl.shown.length && tl.events[tl.shown[hi]].t <= tl.t1) hi++;
  const inView = hi - lo;
  let start = lo;
  // keep the selected event among the rows when there are more than fit
  const selAt = tl.shown.indexOf(tl.selected);
  if (inView > MAX_ROWS && selAt >= lo && selAt < hi) {
    start = Math.min(Math.max(lo, selAt - MAX_ROWS / 2), hi - MAX_ROWS);
  }
  const end = Math.min(hi, start + MAX_ROWS);
  const zoomed = tl.t0 > tl.min || tl.t1 < tl.max;
  $("ev-count").textContent =
    (inView > MAX_ROWS ? `${MAX_ROWS} of ${inView.toLocaleString()} shown · ` : "") +
    `${plural(inView, "event")}${zoomed ? " in view" : ""} of ${tl.events.length.toLocaleString()}`;
  $("ev-empty").hidden = inView > 0;

  const key = `${start}:${end}:${tl.shown.length}:${tl.query}`;
  const body = $("ev-rows");
  if (key !== rowsKey) {
    rowsKey = key;
    const frag = document.createDocumentFragment();
    for (let k = start; k < end; k++) {
      const i = tl.shown[k];
      const e = tl.events[i];
      const tr = el("tr", { "data-i": String(i), tabindex: "-1" },
        el("td", { text: String(e.i) }),
        el("td", { text: `+${e.t.toFixed(3)}s` }),
        el("td", { class: `dir dir-${e.dir}`, text: e.dir === "out" ? "→" : "←", title: dirLabel(e.dir) }),
        el("td", { text: e.op }),
        el("td", { text: target(e) }),
        el("td", { class: "r", text: String(e.len) }),
        el("td", { class: "bytes", text: e.len ? spaced(e.hex.slice(0, 64)) : "-" }));
      frag.append(tr);
    }
    body.replaceChildren(frag);
  }
  for (const tr of body.children) {
    const on = Number(tr.dataset.i) === tl.selected;
    if (on !== (tr.getAttribute("aria-selected") === "true")) {
      tr.setAttribute("aria-selected", String(on));
      if (on) {
        const box = $("ev-scroll");
        const top = tr.offsetTop - 34;
        if (top < box.scrollTop || top + tr.offsetHeight > box.scrollTop + box.clientHeight - 34) {
          box.scrollTop = top - box.clientHeight / 3;
        }
      }
    }
  }
}

function hexdump(hex) {
  const pre = el("pre", { class: "hexdump" });
  for (let off = 0; off < hex.length; off += 32) {
    const chunk = hex.slice(off, off + 32);
    let ascii = "";
    for (let k = 0; k < chunk.length; k += 2) {
      const b = parseInt(chunk.slice(k, k + 2), 16);
      ascii += b >= 0x20 && b < 0x7f ? String.fromCharCode(b) : "·";
    }
    const left = spaced(chunk.slice(0, 16)) + (chunk.length > 16 ? "  " + spaced(chunk.slice(16)) : "");
    pre.append(el("span", { class: "off", text: (off / 2).toString(16).padStart(4, "0") + "  " }), left.padEnd(49) + " " + ascii + "\n");
  }
  return pre;
}

let detailFor = -2;
function renderDetail() {
  if (detailFor === tl.selected) return;
  detailFor = tl.selected;
  const body = $("detail-body");
  if (tl.selected < 0) {
    $("detail-title").textContent = "event";
    body.replaceChildren(el("p", { class: "empty", text: "pick a mark or a row to read its bytes." }));
    return;
  }
  const e = tl.events[tl.selected];
  $("detail-title").textContent = `event #${e.i} · ${e.op}`;
  const dl = el("dl");
  const row = (k, v) => dl.append(el("dt", { text: k }), el("dd", { text: v }));
  row("time", `+${e.t.toFixed(6)}s`);
  row("direction", dirLabel(e.dir));
  row("transport", e.kind === "rfcomm" ? "bluetooth classic, rfcomm" : "bluetooth le, att");
  row("connection", `c=${hex4(e.conn)}`);
  if (e.kind === "rfcomm") row("channel", String(e.channel));
  else {
    row("handle", e.handle == null ? "-" : hex4(e.handle));
    row("uuid", e.uuid || "not discovered in this capture");
  }
  row("length", plural(e.len, "byte"));
  const kids = [dl];
  if (e.len) {
    kids.push(hexdump(e.hex));
    const said = el("span", { class: "quiet", "aria-live": "polite" });
    const copy = el("button", { type: "button", text: "copy hex" });
    copy.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(e.hex); said.textContent = "copied"; }
      catch { said.textContent = "copying is blocked here; select the bytes above"; }
    });
    const shownBytes = e.hex.length / 2;
    if (shownBytes < e.len) said.textContent = `first ${shownBytes} of ${e.len} bytes`;
    kids.push(el("div", { class: "detail-actions" }, copy, said));
  } else {
    kids.push(el("p", { class: "empty", text: "no payload." }));
  }
  body.replaceChildren(...kids);
}

// --- devices -----------------------------------------------------------------------

function protocolNodes(text, ws) {
  const out = [];
  let code = null;
  let para = [];
  let block = []; // table rows and indented lines, kept together and unwrapped
  const flush = () => { if (para.length) { out.push(el("p", {}, marked(para.join(" "), ws))); para = []; } };
  const flushBlock = () => { if (block.length) { out.push(el("pre", {}, marked(block.join("\n"), ws))); block = []; } };
  for (const line of text.split("\n")) {
    if (line.trimStart().startsWith("```")) {
      flushBlock();
      if (code) { out.push(el("pre", {}, marked(code.join("\n"), ws))); code = null; }
      else { flush(); code = []; }
    } else if (code) code.push(line);
    else if (/^#{1,6} /.test(line)) {
      flush();
      const depth = line.indexOf(" ");
      out.push(el("h4", depth === 1 ? { class: "h1" } : {}, marked(line.slice(depth + 1), ws)));
    } else if (line.startsWith("|") || /^\s{4,}\S/.test(line)) { flush(); block.push(line); continue; }
    else if (!line.trim()) flush();
    else para.push(line.trim());
    flushBlock();
  }
  if (code) out.push(el("pre", {}, marked(code.join("\n"), ws)));
  flush();
  flushBlock();
  return out;
}

function setupDevices(lib) {
  const state = { q: "", status: "" };
  const list = $("dev-list");
  if (lib.problems.length) {
    $("dev-problems").hidden = false;
    for (const p of lib.problems) $("dev-problems").append(el("li", { text: `skipped ${p}` }));
  }
  const statuses = ["", ...new Set(lib.devices.map((d) => d.status))];
  for (const s of statuses) {
    const b = el("button", { type: "button", "aria-pressed": String(s === ""), text: s || "all" });
    b.addEventListener("click", () => {
      state.status = s;
      for (const o of $("dev-status").children) o.setAttribute("aria-pressed", String(o === b));
      render();
    });
    $("dev-status").append(b);
  }
  $("dev-search").addEventListener("input", (ev) => { state.q = ev.target.value; render(); });
  const open = new Set();

  function render() {
    const ws = words(state.q);
    const rows = [];
    for (const d of lib.devices) {
      if (state.status && d.status !== state.status) continue;
      const meta = [d.slug, d.name, d.vendor, d.status, d.transport, d.cipher, d.summary, d.name_hint, ...d.service_uuids].join(" ").toLowerCase();
      const proto = d.protocol.toLowerCase();
      if (!ws.every((w) => meta.includes(w) || proto.includes(w))) continue;
      const inProtocol = ws.length > 0 && ws.some((w) => !meta.includes(w));
      const summary = el("summary", {},
        el("span", {}, el("span", { class: "name" }, marked(d.name, ws)), el("span", { class: "slug" }, marked(d.slug, ws))),
        el("span", { class: "vendor" }, marked(d.vendor, ws)),
        el("span", { class: "transport mono", text: d.transport === "ble" ? "le" : "classic" }),
        el("span", { class: `status ${d.status.replace(" ", "-")}`, text: d.status }),
        el("span", { class: "sum" }, marked(d.summary || (inProtocol ? "matched in the protocol" : ""), ws)),
        el("span", { class: "turn", "aria-hidden": "true" }));
      const dl = el("dl");
      const row = (k, v) => dl.append(el("dt", { text: k }), el("dd", {}, marked(v, ws)));
      row("transport", d.transport === "ble" ? "bluetooth le" : "bluetooth classic");
      row("cipher", d.cipher);
      row("key", d.has_key ? `${d.key_scope}, kept in device.toml and not shown here` : "none needed");
      if (d.name_hint) row("advertises as", d.name_hint);
      for (const u of d.service_uuids) row("service", u);
      row("driver", d.has_driver ? `harald drive ${d.slug}` : "not written yet");
      row("read more", `harald device ${d.slug}`);
      const proto_el = d.protocol
        ? el("div", { class: "protocol" }, ...protocolNodes(d.protocol, ws))
        : el("p", { class: "empty", text: "no protocol written up yet." });
      const details = el("details", { class: "device" }, summary, el("div", { class: "device-body" }, dl, proto_el));
      if (open.has(d.slug) || inProtocol) details.open = true;
      details.addEventListener("toggle", () => (details.open ? open.add(d.slug) : open.delete(d.slug)));
      rows.push(details);
    }
    list.replaceChildren(...rows);
    $("dev-empty").hidden = rows.length > 0;
    $("dev-empty").textContent = lib.devices.length ? "no devices match." : "the device library is empty.";
  }
  render();
}

// --- notes -------------------------------------------------------------------------

function setupNotes(spaces, sample) {
  const state = { q: "", slug: "" };
  const total = spaces.reduce((n, s) => n + s.count, 0);
  $("notes-lede").textContent = sample
    ? "sample notes, shown because harald-work/ has none yet. yours appear here once an agent runs harald note."
    : spaces.length
      ? `${plural(total, "note")} across ${plural(spaces.length, "workspace")} in harald-work/, newest work first.`
      : "no notes yet. an agent keeps them with harald note <slug> <text> while it works a gadget out.";
  $("note-search").addEventListener("input", (ev) => { state.q = ev.target.value; render(); });

  function spark(space) {
    // notes per day across the workspace's own span, at most 24 bars
    const days = space.entries.map((e) => Date.parse(e.ts)).filter((n) => !isNaN(n));
    if (days.length < 2) return null;
    const lo = Math.min(...days);
    const span = Math.max(...days) - lo || 1;
    const bins = new Array(Math.min(24, Math.max(2, Math.ceil(span / 864e5) + 1))).fill(0);
    for (const d of days) bins[Math.min(bins.length - 1, Math.floor(((d - lo) / span) * bins.length))] += 1;
    const peak = Math.max(...bins);
    const box = el("span", { class: "spark", "aria-hidden": "true" });
    for (const n of bins) { const bar = el("i"); bar.style.height = `${(n / peak) * 100}%`; box.append(bar); }
    return box;
  }

  function render() {
    const ws = words(state.q);
    const match = (e) => ws.every((w) => e.text.toLowerCase().includes(w) || e.ts.includes(w));
    const nav = [];
    const pick = (slug, name, count, when, extra) => {
      const b = el("button", { type: "button", "aria-pressed": String(state.slug === slug) },
        el("span", { class: "s-name", text: name }), el("span", { class: "s-count", text: String(count) }));
      if (when) b.append(el("span", { class: "s-when", text: when }));
      if (extra) b.append(extra);
      b.addEventListener("click", () => { state.slug = slug; render(); });
      nav.push(b);
    };
    const hits = spaces.map((s) => s.entries.filter(match));
    if (spaces.length > 1) pick("", "all workspaces", hits.reduce((n, h) => n + h.length, 0), "", null);
    spaces.forEach((s, k) => {
      const [day] = fmtStamp(s.last);
      pick(s.slug, s.slug, hits[k].length, `last note ${day}${s.has_driver ? " · has a driver" : ""}`, spark(s));
    });
    $("note-spaces").replaceChildren(...nav);

    const rows = [];
    spaces.forEach((s, k) => {
      if (state.slug && s.slug !== state.slug) return;
      for (const e of hits[k]) rows.push([s.slug, e]);
    });
    rows.sort((a, b) => (a[1].ts < b[1].ts ? 1 : a[1].ts > b[1].ts ? -1 : 0));
    const out = rows.slice(0, 400).map(([slug, e]) => {
      const [day, time] = fmtStamp(e.ts);
      const when = el("div", { class: "when" }, el("b", { text: `${day} ${time}`.trim() }), slug);
      return el("article", { class: "entry" }, when, el("p", { class: "text" }, marked(e.text, ws)));
    });
    if (!out.length) out.push(el("p", { class: "empty", text: spaces.length ? "no notes match." : "nothing here yet." }));
    else if (rows.length > 400) out.push(el("p", { class: "empty", text: `showing the newest 400 of ${rows.length}. search to narrow.` }));
    $("note-entries").replaceChildren(...out);
  }
  render();
}

// --- start -------------------------------------------------------------------------

function setupFigures(data) {
  const ev = data.timeline.events;
  const [dur, unit] = fmtDuration(ev.length ? ev[ev.length - 1].t : 0);
  const figures = [
    ["events", data.timeline.total.toLocaleString(), ""],
    ["connections", String(new Set(ev.map((e) => e.conn)).size), ""],
    ["span", dur, unit],
    ["devices in the library", String(data.library.devices.length), ""],
    ["notes", String(data.notes.reduce((n, s) => n + s.count, 0)), data.notes_are_sample ? "sample" : ""],
  ];
  for (const [label, value, unitText] of figures) {
    const dd = el("dd", { text: value });
    if (unitText) dd.append(el("small", { text: unitText }));
    $("figures").append(el("div", {}, el("dt", { text: label }), dd));
  }
}

async function start() {
  let data;
  try {
    const res = await fetch("api/data", { cache: "no-store", credentials: "omit" });
    data = await res.json();
    if (!res.ok) throw new Error(data.error || `the server answered ${res.status}`);
  } catch (err) {
    $("fatal").hidden = false;
    $("fatal").textContent = `could not load the dashboard data: ${err.message}. is harald dashboard still running?`;
    $("source-tag").textContent = "offline";
    return;
  }
  const t = data.timeline;
  const tag = $("source-tag");
  tag.textContent = t.source === "demo" ? "demo data" : t.name;
  tag.title = t.name;
  tag.classList.toggle("demo", t.source === "demo");
  $("foot-version").textContent = `harald ${data.version}`;
  document.title = `${t.source === "demo" ? "demo" : t.name} · harald dashboard`;

  $("timeline-lede").textContent = t.source === "demo"
    ? "a made-up session with a lamp and a headset, so there is something to look at. run harald dashboard <capture> with a .pklg or btsnoop file to see your own."
    : `every att and rfcomm event in ${t.name}` + (t.start ? `, starting ${t.start.replace("T", " ").replace("+00:00", " utc")}.` : ".");
  const warnings = [...t.warnings];
  if (t.total > t.events.length) {
    warnings.unshift(`this capture has ${t.total.toLocaleString()} events; the first ${t.events.length.toLocaleString()} are shown. harald capture open pages through the rest.`);
  }
  if (warnings.length) {
    $("warnings").hidden = false;
    for (const w of warnings) $("warnings").append(el("li", { text: w }));
  }

  setupFigures(data);
  setupTimeline(t);
  setupDevices(data.library);
  setupNotes(data.notes, data.notes_are_sample);

  $("ev-rows").addEventListener("click", (ev) => {
    const tr = ev.target.closest("tr");
    if (tr) select(Number(tr.dataset.i), true);
  });
}

start();
