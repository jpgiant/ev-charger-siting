// London EV charger access: map, ranked-sites slider, curve and borough table
{
  const params = new URLSearchParams(location.search);
  const DATA = params.get("data") || window.EVSITE.data;
  const COL = { w1: "#0b6e4f", w2: "#3fa274", w3: "#a8d8b9", w4: "#eef4f0", nw: "#7d9dff", site: "#1f5bff" };
  const fmt = (x) => Math.round(x).toLocaleString("en-GB");
  const $ = (id) => document.getElementById(id);

  const state = { m: 5, n: 100, sort: { k: "sites", dir: -1 }, focus: null };
  let S, SITES, OAS, map, firstLabel, ready = false;

  // slider position -> number of sites; linear to 100, then log steps to 2,000
  const toSites = (v) => (v <= 50 ? Math.round(v * 2) : Math.round((100 * Math.pow(20, (v - 50) / 50)) / 10) * 10);
  const toSlider = (n) => (n <= 100 ? n / 2 : 50 + (50 * Math.log(n / 100)) / Math.log(20));

  // scale labels placed where the slider actually gives that number
  $("ticks").innerHTML = [0, 50, 100, 500, 2000]
    .map((n) => `<span style="--p:${toSlider(n) / 100}">${n.toLocaleString("en-GB")}</span>`)
    .join("");

  // cumulative homes added for the first n sites at a limit
  const cum = {};
  function cumAt(m, n) {
    const c = cum[m];
    return n <= 0 ? 0 : c[Math.min(n, c.length) - 1];
  }

  async function getJSON(name) {
    const r = await fetch(DATA + name);
    if (!r.ok) throw new Error(`${name}: HTTP ${r.status}`);
    return r.json();
  }

  async function basemapStyle() {
    // plain background if the basemap cannot be loaded
    try {
      const r = await fetch(window.EVSITE.basemap);
      if (r.ok) return await r.json();
    } catch (e) { /* offline */ }
    return { version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": "#e3ebe6" } }] };
  }

  async function init() {
    // data, chargers and basemap load in parallel; OA tiles start as soon as the map is ready
    const data = Promise.all([getJSON("summary.json"), getJSON("sites.json"), getJSON("oas.json")]);
    const chargers = getJSON("chargers.json");
    const mapReady = initMap();
    [S, SITES, OAS] = await data;
    state.m = S.headline;
    for (const m of S.limits) {
      let t = 0;
      cum[m] = SITES[m].map((s) => (t += s[2]));
    }
    buildSeg();
    if (S.atlas) {
      const a = $("atlas-link");
      a.href = DATA + "atlas_boroughs.pdf";
      if (S.atlas_mb) a.textContent = `Borough maps (PDF, ${S.atlas_mb} MB)`;
      a.hidden = false;
    }
    if (S.borough_pdfs) $("boroughs").tHead.rows[0].insertAdjacentHTML("beforeend", "<th>Map</th>");
    $("built").textContent = `Built ${S.built}.`;
    if (S.optimised) {
      const p = S.optimised.n_sites, g = cumAt(S.headline, p);
      $("opt-note").textContent =
        `At ${S.headline} minutes an exact optimisation of ${p} sites reaches ${fmt(S.optimised.added)} homes; ` +
        `the ranked list reaches ${fmt(g)} with the same number.`;
    }
    update();
    await mapReady;
    addLayers(await chargers);
  }

  function buildSeg() {
    $("seg").innerHTML = S.limits
      .map((m) => `<button data-m="${m}" aria-pressed="${m === state.m}">${m} min</button>`)
      .join("");
    $("seg").addEventListener("click", (e) => {
      const m = Number(e.target.dataset.m);
      if (!m) return;
      state.m = m;
      for (const b of $("seg").children) b.setAttribute("aria-pressed", Number(b.dataset.m) === m);
      setSites();
      update();
    });
  }

  // resolves once the basemap has loaded and the OA layer is added
  async function initMap() {
    const protocol = new pmtiles.Protocol();
    maplibregl.addProtocol("pmtiles", protocol.tile);
    map = new maplibregl.Map({
      container: "map",
      style: await basemapStyle(),
      bounds: [[-0.52, 51.28], [0.34, 51.70]],
      fitBoundsOptions: { padding: 20 },
      attributionControl: { compact: true },
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.on("error", (e) => console.warn(e.error && e.error.message));
    await new Promise((ok) => map.once("load", ok));
    // own layers go under the basemap's first label layer
    firstLabel = (map.getStyle().layers.find((l) => l.type === "symbol") || {}).id;
    // i = 1-based row in oas.json; used as feature id for the "new" state
    map.addSource("oa", { type: "vector", url: `pmtiles://${DATA}oa.pmtiles`, promoteId: "i" });
    map.addLayer({ id: "oa-fill", type: "fill", source: "oa", "source-layer": "oa", paint: { "fill-color": oaColour(), "fill-opacity": 0.85 } }, firstLabel);
    map.addLayer({ id: "oa-line", type: "line", source: "oa", "source-layer": "oa", minzoom: 13, paint: { "line-color": "#ffffff", "line-width": 0.4, "line-opacity": 0.6 } }, firstLabel);
  }

  function addLayers(ch) {
    map.addSource("boroughs", { type: "geojson", data: DATA + "boroughs.geojson" });
    map.addLayer({ id: "borough-line", type: "line", source: "boroughs", paint: { "line-color": "#36453c", "line-width": ["interpolate", ["linear"], ["zoom"], 9, 0.6, 13, 1.4], "line-opacity": 0.7 } }, firstLabel);

    map.addSource("chargers", {
      type: "geojson",
      data: { type: "FeatureCollection", features: ch.map(([x, y, k]) => ({ type: "Feature", properties: { k }, geometry: { type: "Point", coordinates: [x, y] } })) },
    });
    map.addLayer({ id: "chargers", type: "circle", source: "chargers", minzoom: 12, paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 12, 2, 16, 4.5], "circle-color": "#263238", "circle-stroke-color": "#ffffff", "circle-stroke-width": 0.8 } });

    map.addSource("sites", { type: "geojson", data: sitesGeoJSON() });
    map.addLayer({
      id: "sites", type: "circle", source: "sites",
      // shown/hidden through feature state, so the slider never re-parses the source
      paint: {
        "circle-color": COL.site,
        "circle-opacity": ["case", ["boolean", ["feature-state", "on"], false], 1, 0],
        "circle-stroke-color": "#ffffff",
        "circle-stroke-opacity": ["case", ["boolean", ["feature-state", "on"], false], 1, 0],
        "circle-stroke-width": 1.5,
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 9, ["+", 2.5, ["*", 0.12, ["sqrt", ["get", "added"]]]], 14, ["+", 5, ["*", 0.3, ["sqrt", ["get", "added"]]]]],
      },
    });

    // borough focus: white veil outside the chosen borough, thick outline around it
    map.addLayer({ id: "focus-veil", type: "fill", source: "boroughs", filter: ["==", ["get", "code"], ""], paint: { "fill-color": "#ffffff", "fill-opacity": 0.65 } });
    map.addLayer({ id: "focus-line", type: "line", source: "boroughs", filter: ["==", ["get", "code"], ""], paint: { "line-color": "#0f1f17", "line-width": 3 } });

    const shown = (fs) => fs.filter((f) => f.properties.rank <= state.n);
    map.on("click", "sites", (e) => {
      const f = shown(e.features)[0];
      if (!f) return;
      const p = f.properties;
      popup(e.lngLat, `<b>New site #${p.rank}</b><br>${esc(p.name)} (${esc(p.kind.replace("_", " "))})<br>${esc(p.borough)}<br>+${fmt(p.added)} homes in reach`);
    });
    map.on("click", "oa-fill", (e) => {
      if (shown(map.queryRenderedFeatures(e.point, { layers: ["sites"] })).length) return;
      const p = e.features[0].properties, o = OAS && OAS.rows[p.i - 1];
      const r = o ? o[3 + S.limits.indexOf(state.m)] : null;
      const t = p.walk_min == null ? "over 10 min" : `${p.walk_min} min`;
      const extra = r != null && r <= state.n ? `<br>In reach after new site #${r}` : "";
      popup(e.lngLat, `<b>Walk to nearest charger: ${t}</b><br>${fmt(p.demand)} homes without a driveway${extra}`);
    });
    for (const id of ["sites", "oa-fill"]) {
      map.on("mouseenter", id, () => (map.getCanvas().style.cursor = "pointer"));
      map.on("mouseleave", id, () => (map.getCanvas().style.cursor = ""));
    }
    ready = true;
    $("status").textContent = "";
    if (state.focus) focus(state.focus);
    paintMap();
  }

  // highlight one borough (code) or clear with null
  function focus(code) {
    state.focus = code;
    $("focus-clear").hidden = !code;
    $("focus-name").textContent = code ? S.boroughs.find((b) => b.code === code).name : "";
    for (const tr of $("boroughs").tBodies[0].rows) tr.classList.toggle("sel", tr.dataset.code === code);
    if (!ready) return;
    map.setFilter("focus-veil", code ? ["!=", ["get", "code"], code] : ["==", ["get", "code"], ""]);
    map.setFilter("focus-line", ["==", ["get", "code"], code || ""]);
  }

  function popup(lngLat, html) {
    new maplibregl.Popup({ maxWidth: "260px" }).setLngLat(lngLat).setHTML(html).addTo(map);
  }
  function esc(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  }

  // fixed expression: newly reached OAs (feature state) in blue, others by walk time today
  function oaColour() {
    const t = ["coalesce", ["get", "walk_min"], 99];
    return ["case", ["boolean", ["feature-state", "new"], false], COL.nw, ["step", t, COL.w1, 3.05, COL.w2, 5.05, COL.w3, 10.05, COL.w4]];
  }

  // set the "new" state only on OAs whose status changed since the last call
  let isNew;
  function markNew() {
    const rows = OAS.rows, li = S.limits.indexOf(state.m);
    if (!isNew) isNew = new Uint8Array(rows.length);
    for (let k = 0; k < rows.length; k++) {
      const r = rows[k][3 + li], want = r != null && r <= state.n ? 1 : 0;
      if (want !== isNew[k]) {
        map.setFeatureState({ source: "oa", sourceLayer: "oa", id: k + 1 }, { new: !!want });
        isNew[k] = want;
      }
    }
  }

  function sitesGeoJSON() {
    const names = S.boroughs.map((b) => b.name);
    return {
      type: "FeatureCollection",
      features: SITES[state.m].map(([x, y, added, name, kind, b], i) => ({
        type: "Feature",
        id: i + 1,
        properties: { rank: i + 1, added, name, kind, borough: names[b] || "" },
        geometry: { type: "Point", coordinates: [x, y] },
      })),
    };
  }

  function setSites() {
    if (!ready) return;
    map.getSource("sites").setData(sitesGeoJSON());
    map.removeFeatureState({ source: "sites" });
    sitesOn = 0;
  }

  // switch the "on" state only for ranks between the old and new slider value
  let sitesOn = 0;
  function markSites() {
    const n = Math.min(state.n, SITES[state.m].length);
    for (let k = Math.min(n, sitesOn) + 1; k <= Math.max(n, sitesOn); k++) {
      map.setFeatureState({ source: "sites", id: k }, { on: k <= n });
    }
    sitesOn = n;
  }

  // map changes at most once per frame, with the latest slider value
  let frame = 0;
  function paintMap() {
    if (!ready || frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      markNew();
      markSites();
    });
  }

  function update() {
    state.n = toSites(Number($("n").value));
    const T = S.totals[state.m], n = Math.min(state.n, cum[state.m].length);
    const add = cumAt(state.m, n);
    $("nval").textContent = state.n.toLocaleString("en-GB");
    $("before").textContent = ((100 * T.before) / T.total).toFixed(1) + "%";
    $("after").textContent = ((100 * (T.before + add)) / T.total).toFixed(1) + "%";
    $("added").textContent = n
      ? `${fmt(add)} more homes in reach, about ${fmt(add / n)} per site.`
      : "Move the slider to add sites in order of homes reached.";
    drawCurve();
    drawTable();
    paintMap();
  }

  function drawCurve() {
    const svg = $("curve"), W = svg.clientWidth, H = svg.clientHeight;
    if (!W) return;
    const l = 42, r = 14, t = 18, b = 22, max = S.max_sites;
    const x = (v) => l + (v / max) * (W - l - r), y = (v) => H - b - (v / 100) * (H - t - b);
    let g = [0, 50, 100].map((v) => `<line x1="${l}" x2="${W - r}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="${l - 6}" y="${y(v) + 4}" text-anchor="end" font-size="12" fill="var(--mute)">${v}%</text>`).join("");
    g += [0, max / 4, max / 2, max].map((v) => `<text x="${x(v)}" y="${H - 5}" text-anchor="${v === max ? "end" : v === 0 ? "start" : "middle"}" font-size="12" fill="var(--mute)">${v.toLocaleString("en-GB")}</text>`).join("");
    for (const m of S.limits) {
      const T = S.totals[m], on = m === state.m;
      // sample every 10th site to keep the path short
      const pts = [[0, T.before]];
      cum[m].forEach((c, i) => { if ((i + 1) % 10 === 0 || i === cum[m].length - 1) pts.push([i + 1, T.before + c]); });
      const d = pts.map(([n, v], i) => `${i ? "L" : "M"}${x(n).toFixed(1)} ${y((100 * v) / T.total).toFixed(1)}`).join(" ");
      const last = pts[pts.length - 1];
      g += `<path d="${d}" fill="none" stroke="${on ? COL.site : "var(--mute)"}" stroke-opacity="${on ? 1 : 0.35}" stroke-width="${on ? 2.5 : 1.5}"/>`;
      g += `<text x="${x(last[0]) - 4}" y="${Math.max(t - 4, y((100 * last[1]) / T.total) - 6)}" text-anchor="end" font-size="11" fill="${on ? COL.site : "var(--mute)"}">${m} min</text>`;
    }
    const T = S.totals[state.m], n = Math.min(state.n, max);
    g += `<line x1="${x(n)}" x2="${x(n)}" y1="${t}" y2="${H - b}" stroke="var(--ink)" stroke-dasharray="3 3"/>`;
    g += `<circle cx="${x(n)}" cy="${y((100 * (T.before + cumAt(state.m, n))) / T.total)}" r="4.5" fill="${COL.site}"/>`;
    svg.innerHTML = g;
  }

  // borough figures from the OA table: today, after the first n sites, and site count
  function boroughRows() {
    const li = S.limits.indexOf(state.m), lim = state.m + 0.05;
    const rows = S.boroughs.map((b) => ({ name: b.name, code: b.code, bbox: b.bbox, d: 0, b0: 0, b1: 0, sites: 0 }));
    for (const o of OAS.rows) {
      const R = rows[o[0]];
      if (!R) continue;
      const d = o[1], t = o[2], r = o[3 + li];
      R.d += d;
      if (t != null && t <= lim) R.b0 += d;
      else if (r != null && r <= state.n) R.b1 += d;
    }
    SITES[state.m].slice(0, state.n).forEach((s) => { if (rows[s[5]]) rows[s[5]].sites += 1; });
    return rows.map((R) => ({ ...R, before: R.d ? (100 * R.b0) / R.d : 0, after: R.d ? (100 * (R.b0 + R.b1)) / R.d : 0 }));
  }

  function drawTable() {
    const { k, dir } = state.sort;
    const rows = boroughRows().sort((a, b) => (k === "name" ? a.name.localeCompare(b.name) : a[k] - b[k]) * dir || a.name.localeCompare(b.name));
    $("boroughs").tBodies[0].innerHTML = rows
      .map((R, i) => `<tr data-i="${i}" data-code="${R.code}"${R.code === state.focus ? ' class="sel"' : ""}><td>${esc(R.name)}</td><td class="n">${R.before.toFixed(1)}%</td><td class="n">${R.after.toFixed(1)}%</td><td class="n">${R.sites}</td>${S.borough_pdfs ? `<td><a href="${DATA}boroughs/borough_${R.code}.pdf" target="_blank" rel="noopener">PDF</a></td>` : ""}</tr>`)
      .join("");
    drawTable.rows = rows;
    for (const th of $("boroughs").tHead.rows[0].cells) {
      if (th.dataset.k === k) th.setAttribute("aria-sort", dir > 0 ? "ascending" : "descending");
      else th.removeAttribute("aria-sort");
    }
  }

  $("boroughs").tHead.addEventListener("click", (e) => {
    const k = e.target.dataset.k;
    if (!k) return;
    state.sort = { k, dir: state.sort.k === k ? -state.sort.dir : k === "name" ? 1 : -1 };
    drawTable();
  });
  $("boroughs").tBodies[0].addEventListener("click", (e) => {
    const tr = e.target.closest("tr");
    if (!tr || !map || e.target.closest("a")) return;
    const R = drawTable.rows[Number(tr.dataset.i)];
    if (R.code === state.focus) return focus(null);
    focus(R.code);
    const [x0, y0, x1, y1] = R.bbox;
    map.fitBounds([[x0, y0], [x1, y1]], { padding: 30 });
    if (innerWidth <= 900) $("map").scrollIntoView({ behavior: "smooth" });
  });
  $("focus-clear").addEventListener("click", () => {
    focus(null);
    map.fitBounds([[-0.52, 51.28], [0.34, 51.70]], { padding: 20 });
  });
  addEventListener("keydown", (e) => { if (e.key === "Escape" && state.focus) $("focus-clear").click(); });
  $("n").addEventListener("input", update);
  if (innerWidth <= 900) $("legend").open = false;
  new ResizeObserver(() => S && drawCurve()).observe($("curve"));

  init().catch((e) => {
    $("status").textContent = "The map data could not be loaded. Please try again later.";
    console.error(e);
  });
}
