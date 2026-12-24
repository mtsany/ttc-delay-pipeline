/* TTC subway delay map.
 *
 * Loads three files made by the pipeline (see src/ttc_delay_pipeline/export/web.py):
 *   data/station_stats.json   per-station monthly, hourly and per-cause numbers
 *   data/stations.geojson     station locations
 *   data/subway_lines.geojson subway line shapes (from the TTC's GTFS feed)
 * Everything else (filters, ranking, charts) is computed here in the browser,
 * so there is no server: the page is static files on GitHub Pages.
 */
"use strict";

const LINE_COLORS = { 1: "#ffcc00", 2: "#00a54f", 3: "#0082c9", 4: "#a8518a" };
const GROUP_COLORS = ["#6fa8dc", "#e06666", "#f6b26b", "#b4a7d6", "#93c47d", "#666b75"];
const RAMP = ["#2fbf71", "#f2c94c", "#f2994a", "#eb5757"];
const MIN_DELAYS_FOR_AVERAGE = 20; // "min per delay" is noisy below this
const METRICS = {
  minutes: { label: "Delay minutes", hint: "Total minutes of delay recorded at the station." },
  incidents: { label: "Incidents", hint: "Number of recorded incidents, including ones that caused no delay." },
  per: {
    label: "Minutes per delay",
    hint: `Average length of incidents that delayed trains (stations with at least ${MIN_DELAYS_FOR_AVERAGE}).`,
  },
};
const nf = new Intl.NumberFormat("en-CA");
const nf1 = new Intl.NumberFormat("en-CA", { maximumFractionDigits: 1, minimumFractionDigits: 1 });

let DATA, STATIONS_GEO, map, popup;
const state = { metric: "minutes", from: null, to: null, line: "all", groups: new Set(), station: null };

// ---------- helpers ----------

const $ = (id) => document.getElementById(id);
const fmt = (v, metric) => (v == null ? "–" : metric === "per" ? nf1.format(v) : nf.format(Math.round(v)));

function sentenceCase(s) {
  const lower = s.toLowerCase().replace(/\s+/g, " ").trim();
  return lower.charAt(0).toUpperCase() + lower.slice(1);
}

function monthRange() {
  const first = DATA.months.findIndex((m) => +m.slice(0, 4) >= state.from);
  let last = -1;
  DATA.months.forEach((m, i) => { if (+m.slice(0, 4) <= state.to) last = i; });
  return [first, last];
}

function sumGrid(grid, groups, m0, m1) {
  let total = 0;
  for (const g of groups) {
    const row = grid[g];
    for (let m = m0; m <= m1; m++) total += row[m];
  }
  return total;
}

function stationTotals(name, groups = state.groups) {
  const s = DATA.stations[name];
  const [m0, m1] = monthRange();
  const minutes = sumGrid(s.minutes, groups, m0, m1);
  const incidents = sumGrid(s.incidents, groups, m0, m1);
  const delayed = sumGrid(s.delayed, groups, m0, m1);
  const per = delayed >= MIN_DELAYS_FOR_AVERAGE ? minutes / delayed : null;
  return { minutes, incidents, delayed, per };
}

function onLine(feature) {
  return state.line === "all" || feature.properties.lines.includes(state.line);
}

// Value of the chosen measure for every station shown, ranked high to low.
function ranking() {
  const rows = [];
  for (const f of STATIONS_GEO.features) {
    if (!onLine(f)) continue;
    const t = stationTotals(f.properties.name);
    rows.push({ name: f.properties.name, value: t[state.metric], totals: t });
  }
  const ranked = rows.filter((r) => r.value != null && r.value > 0).sort((a, b) => b.value - a.value);
  ranked.forEach((r, i) => (r.rank = i + 1));
  return { rows, ranked };
}

// ---------- URL state (shareable links, like #station=Kennedy&m=per) ----------

function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  if (METRICS[p.get("m")]) state.metric = p.get("m");
  const years = DATA.years;
  const from = +p.get("from"), to = +p.get("to");
  state.from = years.includes(from) ? from : years[0];
  state.to = years.includes(to) && to >= state.from ? to : years[years.length - 1];
  if (["all", "1", "2", "3", "4"].includes(p.get("line"))) state.line = p.get("line");
  const g = p.get("g");
  state.groups = new Set(g ? g.split(",").map(Number).filter((i) => DATA.groups[i]) : DATA.groups.map((_, i) => i));
  state.station = DATA.stations[p.get("station")] ? p.get("station") : null;
}

function writeHash() {
  const p = new URLSearchParams({
    m: state.metric, from: state.from, to: state.to, line: state.line, g: [...state.groups].join(","),
  });
  if (state.station) p.set("station", state.station);
  history.replaceState(null, "", "#" + p.toString());
}

// ---------- controls ----------

function setupControls() {
  for (const sel of [$("from"), $("to")]) {
    sel.innerHTML = DATA.years.map((y) => `<option value="${y}">${y}</option>`).join("");
  }
  $("from").value = state.from;
  $("to").value = state.to;
  $("from").onchange = () => { state.from = +$("from").value; if (state.to < state.from) state.to = state.from; update(); };
  $("to").onchange = () => { state.to = +$("to").value; if (state.from > state.to) state.from = state.to; update(); };

  for (const [id, key] of [["metric", "metric"], ["line", "line"]]) {
    for (const b of $(id).querySelectorAll("button")) {
      b.onclick = () => { state[key] = b.dataset.value; update(); };
    }
  }

  // The last group ("Unclassified", a handful of incidents) has no chip and is always included.
  $("groups").innerHTML = DATA.groups.slice(0, 5).map((g, i) =>
    `<button class="chip" data-i="${i}"><i class="dot" style="background:${GROUP_COLORS[i]}"></i>${g}</button>`
  ).join("");
  for (const b of $("groups").querySelectorAll("button")) {
    b.onclick = () => {
      const i = +b.dataset.i;
      if (state.groups.has(i) && state.groups.size > 2) state.groups.delete(i);
      else state.groups.add(i);
      update();
    };
  }
  $("close").onclick = () => select(null);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") select(null); });
}

function syncControls() {
  for (const [id, key] of [["metric", "metric"], ["line", "line"]]) {
    for (const b of $(id).querySelectorAll("button")) b.classList.toggle("on", b.dataset.value === state[key]);
  }
  for (const b of $("groups").querySelectorAll("button")) b.classList.toggle("on", state.groups.has(+b.dataset.i));
  $("from").value = state.from;
  $("to").value = state.to;
  $("metric-hint").textContent = METRICS[state.metric].hint;
  $("legend-title").textContent = `${METRICS[state.metric].label}, ${state.from === state.to ? state.from : state.from + "–" + state.to}`;
}

// ---------- map ----------

function setupMap() {
  map = new maplibregl.Map({
    container: "map",
    style: "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json",
    center: [-79.40, 43.70],
    zoom: 10.6,
    attributionControl: { compact: true },
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 12 });

  map.on("load", async () => {
    const lines = await fetch("data/subway_lines.geojson").then((r) => (r.ok ? r.json() : null)).catch(() => null);
    if (lines) {
      map.addSource("lines", { type: "geojson", data: lines });
      map.addLayer({
        id: "lines", type: "line", source: "lines",
        paint: {
          "line-color": ["match", ["get", "line"], "1", LINE_COLORS[1], "2", LINE_COLORS[2], "4", LINE_COLORS[4], "#888"],
          "line-width": ["interpolate", ["linear"], ["zoom"], 10, 2, 14, 5],
          "line-opacity": 0.55,
        },
      });
    }
    map.addSource("stations", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    // Size: sqrt of the value (circle area tracks it), larger as you zoom in.
    // (MapLibre only allows ["zoom"] at the top of an expression, hence a function.)
    const radius = (extra = 0) => [
      "interpolate", ["linear"], ["zoom"],
      10, ["interpolate", ["linear"], ["get", "norm"], 0, 2.5 + extra, 1, 14 + extra],
      14, ["interpolate", ["linear"], ["get", "norm"], 0, 6 + extra, 1, 32 + extra],
    ];
    map.addLayer({
      id: "stations", type: "circle", source: "stations",
      paint: {
        "circle-radius": radius(),
        // Colour: rank among the stations shown (green = least, red = most).
        "circle-color": ["interpolate", ["linear"], ["get", "pct"], 0, RAMP[0], 0.5, RAMP[1], 0.8, RAMP[2], 1, RAMP[3]],
        "circle-opacity": ["case", ["get", "hasValue"], 0.85, 0.35],
        "circle-stroke-color": "#0f1115",
        "circle-stroke-width": 1,
      },
    });
    map.addLayer({
      id: "selected", type: "circle", source: "stations",
      filter: ["==", ["get", "name"], ""],
      paint: {
        "circle-radius": radius(4),
        "circle-color": "rgba(0,0,0,0)",
        "circle-stroke-color": "#ffffff",
        "circle-stroke-width": 2.5,
      },
    });

    map.on("mousemove", "stations", (e) => {
      map.getCanvas().style.cursor = "pointer";
      const p = e.features[0].properties;
      const value = p.hasValue ? fmt(p.value, state.metric) : "not enough data";
      popup.setLngLat(e.features[0].geometry.coordinates)
        .setHTML(`<b>${p.name}</b><br>${METRICS[state.metric].label}: ${value}`)
        .addTo(map);
    });
    map.on("mouseleave", "stations", () => { map.getCanvas().style.cursor = ""; popup.remove(); });
    map.on("click", "stations", (e) => select(e.features[0].properties.name));

    const b = new maplibregl.LngLatBounds();
    STATIONS_GEO.features.forEach((f) => b.extend(f.geometry.coordinates));
    map.fitBounds(b, { padding: 40, duration: 0 });
    update();
    if (state.station) select(state.station, { fly: true });
  });
}

function updateMap(rows) {
  if (!map.getSource("stations")) return;
  const max = Math.max(1, ...rows.map((r) => r.value || 0));
  const byName = Object.fromEntries(rows.map((r) => [r.name, r]));
  const ranked = rows.filter((r) => r.value > 0).sort((a, b) => a.value - b.value);
  const pct = Object.fromEntries(ranked.map((r, i) => [r.name, ranked.length > 1 ? i / (ranked.length - 1) : 1]));
  const features = STATIONS_GEO.features.filter(onLine).map((f) => {
    const r = byName[f.properties.name];
    const hasValue = r.value != null && r.value > 0;
    return {
      ...f,
      properties: {
        name: f.properties.name,
        value: r.value || 0,
        hasValue,
        norm: hasValue ? Math.sqrt(r.value / max) : 0, // sqrt: circle area tracks the value
        pct: hasValue ? pct[f.properties.name] : 0,
      },
    };
  });
  // Draw the biggest circles first so small stations stay clickable on top.
  features.sort((a, b) => b.properties.norm - a.properties.norm);
  map.getSource("stations").setData({ type: "FeatureCollection", features });
  map.setFilter("selected", ["==", ["get", "name"], state.station || ""]);
}

// ---------- ranking list ----------

function updateRanking(ranked) {
  const top = ranked.slice(0, 12);
  const max = top.length ? top[0].value : 1;
  $("rank").innerHTML = top.map((r) => {
    const color = r.rank <= 5 ? RAMP[3] : RAMP[2];
    return `<li data-name="${r.name}" class="${r.name === state.station ? "sel" : ""}">
      <span class="n">${r.rank}</span><span>${r.name}</span><span class="v">${fmt(r.value, state.metric)}</span>
      <span class="bar" style="width:${(r.value / max) * 75}%;background:${color}"></span></li>`;
  }).join("") || `<li>No stations match these filters.</li>`;
  for (const li of $("rank").querySelectorAll("li[data-name]")) li.onclick = () => select(li.dataset.name, { fly: true });
}

// ---------- detail panel ----------

function select(name, { fly = false } = {}) {
  state.station = name;
  if (name && fly) {
    const f = STATIONS_GEO.features.find((x) => x.properties.name === name);
    if (f) map.flyTo({ center: f.geometry.coordinates, zoom: Math.max(map.getZoom(), 12.5), padding: { right: 380 } });
  }
  update();
}

function updateDetail(ranked) {
  const name = state.station;
  $("detail").hidden = !name;
  if (!name) return;
  const feature = STATIONS_GEO.features.find((f) => f.properties.name === name);
  const lines = feature ? feature.properties.lines : [];
  const t = stationTotals(name);
  const r = ranked.find((x) => x.name === name);
  const period = state.from === state.to ? `${state.from}` : `${state.from}–${state.to}`;

  $("d-name").textContent = name;
  $("d-lines").innerHTML = lines.map((l) => `<span class="badge" style="background:${LINE_COLORS[l]}">Line ${l}</span>`).join("")
    + (lines.length === 1 && lines[0] === "3" ? `<span class="closed">Line 3 closed in July 2023</span>` : "");
  $("d-rank").textContent = r
    ? `#${r.rank} of ${ranked.length} stations by ${METRICS[state.metric].label.toLowerCase()}, ${period}`
    : `Not ranked for ${period} (too few delays).`;
  $("d-min").textContent = fmt(t.minutes, "minutes");
  $("d-inc").textContent = fmt(t.incidents, "incidents");
  $("d-per").textContent = fmt(t.per, "per");

  const s = DATA.stations[name];
  $("d-trend").innerHTML = trendChart(s);
  $("d-hours").innerHTML = hoursChart(s);
  $("d-groups").innerHTML = groupsBar(name);
  $("d-causes").innerHTML = topCauses(s);
}

function trendChart(s) {
  const W = 324, H = 90, pad = 14;
  const values = DATA.months.map((_, m) => [...state.groups].reduce((a, g) => a + s.minutes[g][m], 0));
  const max = Math.max(1, ...values);
  const x = (i) => (i / (values.length - 1)) * W;
  const y = (v) => H - pad - (v / max) * (H - pad - 4);
  const [m0, m1] = monthRange();
  const path = values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const ticks = DATA.years.filter((yr) => yr % 2 === 0).map((yr) => {
    const i = DATA.months.indexOf(`${yr}-01`);
    const anchor = i === 0 ? "start" : "middle";
    return i < 0 ? "" : `<text x="${x(i)}" y="${H - 2}" text-anchor="${anchor}">${yr}</text>`;
  }).join("");
  return `<svg viewBox="0 0 ${W} ${H}">
    <rect x="${x(m0)}" y="0" width="${Math.max(2, x(m1) - x(m0))}" height="${H - pad}" fill="#ffffff" opacity="0.05"/>
    <path d="${path} L${W},${H - pad} L0,${H - pad} Z" fill="${RAMP[3]}" opacity="0.15"/>
    <path d="${path}" fill="none" stroke="${RAMP[3]}" stroke-width="1.3"/>
    <text x="0" y="9">${nf.format(max)} max / month</text>${ticks}</svg>`;
}

function hoursChart(s) {
  const W = 324, H = 80, pad = 14;
  const y0 = DATA.years.indexOf(state.from), y1 = DATA.years.indexOf(state.to);
  const hours = Array.from({ length: 24 }, (_, h) => {
    let v = 0;
    for (let y = y0; y <= y1; y++) v += s.hours[y][h];
    return v;
  });
  const max = Math.max(1, ...hours);
  const bw = W / 24;
  const bars = hours.map((v, h) => {
    const bh = (v / max) * (H - pad - 4);
    return `<rect x="${h * bw + 1}" y="${H - pad - bh}" width="${bw - 2}" height="${bh}" fill="${RAMP[2]}" opacity="0.8"><title>${h}:00 – ${nf.format(v)} min</title></rect>`;
  }).join("");
  const labels = [0, 6, 12, 18].map((h) => `<text x="${h ? h * bw + bw / 2 : 0}" y="${H - 2}" text-anchor="${h ? "middle" : "start"}">${h === 0 ? "12am" : h === 12 ? "12pm" : h < 12 ? h + "am" : h - 12 + "pm"}</text>`).join("");
  return `<svg viewBox="0 0 ${W} ${H}">${bars}${labels}</svg><p class="hint">All causes, delay minutes.</p>`;
}

function groupsBar(name) {
  const all = DATA.groups.map((_, i) => i).slice(0, 5);
  const vals = all.map((g) => stationTotals(name, [g]).minutes);
  const total = vals.reduce((a, b) => a + b, 0) || 1;
  const segs = all.map((g, i) => `<div style="width:${(vals[i] / total) * 100}%;background:${GROUP_COLORS[g]}" title="${DATA.groups[g]}"></div>`).join("");
  const legend = all
    .map((g, i) => ({ g, v: vals[i] }))
    .sort((a, b) => b.v - a.v)
    .map(({ g, v }) => `<span><i class="dot" style="background:${GROUP_COLORS[g]}"></i> ${DATA.groups[g]}</span><b>${Math.round((v / total) * 100)}%</b>`)
    .join("");
  return `<div class="stack">${segs}</div><div class="stack-legend">${legend}</div>`;
}

function topCauses(s) {
  const y0 = DATA.years.indexOf(state.from), y1 = DATA.years.indexOf(state.to);
  const agg = new Map();
  for (let y = y0; y <= y1; y++) {
    for (const [c, inc, min] of s.causes[y]) {
      if (!state.groups.has(DATA.causes[c][2])) continue;
      const a = agg.get(c) || [0, 0];
      agg.set(c, [a[0] + inc, a[1] + min]);
    }
  }
  const top = [...agg.entries()].sort((a, b) => b[1][1] - a[1][1]).slice(0, 5);
  if (!top.length) return "<li>No delays in this period.</li>";
  return top.map(([c, [inc, min]]) => {
    const [code, desc] = DATA.causes[c];
    const label = desc.startsWith("Unknown") ? `Code ${code} (not in TTC's list)` : sentenceCase(desc);
    return `<li>${label}<br><span class="c-v">${nf.format(min)} min · ${nf.format(inc)} incidents</span></li>`;
  }).join("");
}

// ---------- main loop ----------

function update() {
  syncControls();
  const { rows, ranked } = ranking();
  updateMap(rows);
  updateRanking(ranked);
  updateDetail(ranked);
  writeHash();
}

async function main() {
  [DATA, STATIONS_GEO] = await Promise.all([
    fetch("data/station_stats.json").then((r) => r.json()),
    fetch("data/stations.geojson").then((r) => r.json()),
  ]);
  const first = DATA.months[0], last = DATA.months[DATA.months.length - 1];
  const label = (m) => new Date(`${m}-01T12:00`).toLocaleDateString("en-CA", { month: "short", year: "numeric" });
  $("data-range").textContent = `${label(first)} to ${label(last)}`;
  $("generated").textContent = `Data updated ${DATA.generated.slice(0, 10)}.`;
  readHash();
  setupControls();
  setupMap();
}

main().catch((err) => {
  console.error(err);
  document.body.insertAdjacentHTML("beforeend", `<p style="position:fixed;top:40%;left:40%">Could not load the data: ${err.message}</p>`);
});
