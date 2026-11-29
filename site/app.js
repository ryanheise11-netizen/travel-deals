/* MSP Deals — renders site/data/deals.json. No framework, no build step. */
(() => {
  "use strict";

  // ---- Always start at the top (load, reload, iOS back-forward cache) ----
  const toTop = () => window.scrollTo(0, 0);
  window.addEventListener("load", toTop);
  window.addEventListener("pageshow", toTop);
  if (location.hash && location.hash !== "#") history.replaceState(null, "", location.pathname + location.search);

  const $ = (s, el = document) => el.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? u : "#");
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode etc. */ } },
  };

  const PAGE = 12;
  const REGION_TINT = {
    "Europe": ["#2b4c7e", "#567ebb"], "Asia": ["#8a2c2c", "#d46a4c"], "Mexico & Caribbean": ["#0d7a7a", "#2fc1b0"],
    "South America": ["#3b6e2e", "#8fbf4d"], "USA & Canada": ["#3a3f58", "#7a86b8"], "Middle East": ["#8a5a1c", "#d9a94f"],
    "Africa": ["#7a3e12", "#d98c3a"], "Oceania": ["#165f86", "#4fb3d9"], "Other": ["#444", "#888"],
  };

  let DATA = null, party = store.get("party", 1), shown = PAGE, map = null, markers = null;
  const state = { origins: new Set(), region: "", month: "", trip: "", len: "", sort: "score", max: 1500, nonstop: false, dealsOnly: false };

  // ---- formatting ----
  const money = (n) => "$" + Math.round(n).toLocaleString("en-US");
  const fmtDate = (s) => s ? new Date(s + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "";
  const fmtDateY = (s) => s ? new Date(s + "T12:00:00").toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", year: "numeric" }) : "";
  const stopsTxt = (n) => n == null ? null : n === 0 ? "Nonstop" : n === 1 ? "1 stop" : `${n} stops`;
  const dur = (m) => m ? `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m` : null;
  const ago = (iso) => {
    const s = (Date.now() - new Date(iso).getTime()) / 1000;
    if (s < 90) return "just now";
    if (s < 5400) return `${Math.round(s / 60)} min ago`;
    if (s < 129600) return `${Math.round(s / 3600)} hr ago`;
    return `${Math.round(s / 86400)} days ago`;
  };
  const priceLine = (d) => {
    const pp = money(d.price);
    return party > 1 ? `${pp}<span> /person · ${money(d.price * party)} for ${party}</span>` : `${pp}<span> /person</span>`;
  };

  function badges(d, inHero = false) {
    const b = [];
    if (d.label === "mistake") b.push(`<span class="badge mistake">⚡ Possible mistake fare</span>`);
    if (d.pct_below != null && d.pct_below >= 0.05) b.push(`<span class="badge pct">${Math.round(d.pct_below * 100)}% below normal</span>`);
    if (!inHero) {
      if (d.verified) b.push(`<span class="badge live">✓ Live price</span>`);
      else if (d.source === "Travelpayouts") b.push(`<span class="badge" title="From recent searches; may have changed">Cached</span>`);
    }
    return b.join("");
  }

  function media(d, big = false) {
    const p = d.photo;
    const tint = REGION_TINT[d.region] || REGION_TINT.Other;
    const bg = `background:linear-gradient(135deg,${tint[0]},${tint[1]})`;
    const img = p ? `<img src="${esc(big ? p.url : p.thumb)}" alt="${esc(p.alt)}" loading="${big ? "eager" : "lazy"}" decoding="async" style="background:${esc(p.color)}">`
      : `<div class="fallback" style="${bg}">${esc((d.dest_city || d.city || "?").slice(0, 3))}</div>`;
    return img;
  }
  function credit(d) {
    const p = d.photo;
    if (!p) return "";
    return `Photo by <a href="${esc(safeUrl(p.profile))}" target="_blank" rel="noopener">${esc(p.photographer)}</a> on <a href="${esc(safeUrl(p.unsplash))}" target="_blank" rel="noopener">Unsplash</a>`;
  }

  // ---- where to stay ----
  // Hotel prices are for one room for 2. Travelers share rooms two to a room.
  const rooms = () => Math.ceil(party / 2);
  const stayPP = (roomTotal) => (rooms() * roomTotal) / party;
  function stayLinks(d) {
    if (!d.depart || !d.return) return "";
    const place = `${d.city}${d.country ? ", " + d.country : ""}`;
    const q = encodeURIComponent(place);
    const booking = `https://www.booking.com/searchresults.html?ss=${q}&checkin=${d.depart}&checkout=${d.return}&group_adults=${party}&no_rooms=${rooms()}&group_children=0`;
    const airbnb = `https://www.airbnb.com/s/${encodeURIComponent(place.replace(/, /g, "--"))}/homes?checkin=${d.depart}&checkout=${d.return}&adults=${party}`;
    const google = `https://www.google.com/travel/search?q=${encodeURIComponent("hotels in " + place)}&checkin=${d.depart}&checkout=${d.return}&adults=${party}&hl=en&gl=us&curr=USD`;
    return `<div class="stay-links">Find stays: <a href="${esc(booking)}" target="_blank" rel="noopener">Booking.com</a> · <a href="${esc(airbnb)}" target="_blank" rel="noopener">Airbnb</a> · <a href="${esc(google)}" target="_blank" rel="noopener">Google Hotels</a></div>`;
  }
  function stayBlock(d) {
    if (d.trip !== "RT" || !d.depart) return "";
    const s = d.stay;
    if (!s || !s.picks || !s.picks.length) {
      return `<div class="stay"><div class="stay-head">Where to stay</div>${stayLinks(d)}</div>`;
    }
    const n = d.nights;
    const pick = (p, main) => `<a class="stay-pick${main ? " main" : ""}" href="${esc(safeUrl(p.link))}" target="_blank" rel="noopener">
        ${p.image && main ? `<img src="${esc(p.image)}" alt="" loading="lazy">` : ""}
        <span class="stay-info"><span class="stay-tag">${esc(p.pick || "")}</span>
          <b>${esc(p.name)}</b>
          <span class="stay-sub">${p.rating ? `★ ${esc(p.rating)}${p.reviews ? ` (${Number(p.reviews).toLocaleString()})` : ""} · ` : ""}${money(p.per_night)}/night · ${money(p.total)} for ${n} nights</span></span>
        <span class="stay-pp">${money(stayPP(p.total))}<small>/person</small></span></a>`;
    const total = d.price + stayPP(s.picks[0].total);
    return `<div class="stay"><div class="stay-head">Where to stay <span>${party === 1 ? "solo room" : `${rooms()} room${rooms() > 1 ? "s" : ""} for ${party}`}</span></div>
      ${s.picks.map((p, i) => pick(p, i === 0)).join("")}
      <div class="trip-total">Flight + ${n} nights ≈ <b>${money(total)}</b> per person${party > 1 ? ` · ${money(total * party)} for ${party}` : ""}</div>
      ${stayLinks(d)}</div>`;
  }

  function bookLabel(d) {
    if (d.source !== "Travelpayouts") return "Read deal";
    if (d.verified) return "Book on Google Flights";
    return "Check price";
  }

  function card(d) {
    const isRss = d.source !== "Travelpayouts";
    const tl = [];
    if (d.origin_kind === "drive") tl.push(`<span class="badge drive">🚗 Worth a drive · ${esc(DATA.meta.origins[d.origin]?.drive_hours ?? "")}h</span>`);
    const dates = d.depart
      ? (d.trip === "RT" ? `${fmtDate(d.depart)} → ${fmtDate(d.return)} · ${d.nights} night${d.nights === 1 ? "" : "s"}` : `One way · ${fmtDateY(d.depart)}`)
      : (isRss ? "Various dates" : "");
    const facts = [
      d.airline_name && `<span class="badge">${esc(d.airline_name)}</span>`,
      stopsTxt(d.stops) && `<span class="badge">${esc(stopsTxt(d.stops))}</span>`,
      d.per_1000mi && `<span class="badge" title="Price per 1,000 miles flown">${money(d.per_1000mi)}/1k mi</span>`,
      `<span class="badge">${esc(d.trip === "RT" ? "Round trip" : "One way")}</span>`,
    ].filter(Boolean).join("");
    const compare = d.baseline && d.pct_below != null
      ? `Usually about <b>${money(d.baseline)}</b> · ${esc(d.baseline_source)}${d.cached_price && d.verified && d.cached_price !== d.price ? ` · cached quote was ${money(d.cached_price)}` : ""}`
      : (isRss ? "" : `Not enough history yet to judge this route`);
    return `<article class="card${d.label === "mistake" ? " is-mistake" : ""}">
      <div class="card-media">${media(d)}
        <div class="tl">${badges(d)}${tl.join("")}</div>
        <div class="overlay"><div><div class="city">${esc(d.city)}</div><div class="country">${esc(d.country || d.dest_text || "")}</div></div>
          <div class="price"><strong>${money(d.price)}</strong><span>${d.trip === "RT" ? "round trip" : "one way"}${party > 1 ? ` · ${money(d.price * party)} for ${party}` : " /person"}</span></div></div>
      </div>
      <div class="card-body">
        <div class="route">${esc(d.origin === "HUB" ? (d.origin_text || "Nearby hub") : d.origin)} <span class="arrow">→</span> ${esc(d.dest || d.dest_city || d.city)}
          <span class="badge" style="margin-left:auto">${esc(d.source)}</span></div>
        ${isRss && d.headline ? `<div class="headline">${esc(d.headline)}</div>` : ""}
        ${dates ? `<div class="dates">${esc(dates)}${d.duration_min && !isRss ? ` · ${esc(dur(d.duration_min))} out` : ""}</div>` : ""}
        <div class="facts">${facts}</div>
        ${compare ? `<div class="compare">${compare}</div>` : ""}
        ${stayBlock(d)}
        <div class="card-foot"><div class="photo-credit">${credit(d)}</div>
          <a class="btn" href="${esc(safeUrl(d.link))}" target="_blank" rel="noopener">${bookLabel(d)} ↗</a></div>
      </div></article>`;
  }

  // ---- hero ----
  function renderHero(list) {
    const pool = list.filter((d) => d.source === "Travelpayouts");
    // Prefer an international deal with a photo for the cover ("Japan for $500" energy)
    const intl = (x) => x.region !== "USA & Canada";
    // ...and a live-verified one first, since cached quotes are often already gone.
    const good = (x) => x.photo && x.label !== "fare";
    const d = pool.find((x) => good(x) && x.verified && intl(x)) || pool.find((x) => good(x) && x.verified)
      || pool.find((x) => good(x) && intl(x)) || pool.find(good) || pool.find((x) => x.photo) || pool[0];
    const hero = $("#hero");
    if (!d) { hero.innerHTML = `<div class="hero-skeleton">No fares yet. Check back after the next run.</div>`; return; }
    const pct = d.pct_below != null && d.pct_below > 0 ? `${Math.round(d.pct_below * 100)}% below normal` : "";
    hero.innerHTML = `${d.photo ? `<img class="hero-img" src="${esc(d.photo.url)}" alt="${esc(d.photo.alt)}" fetchpriority="high">` : ""}
      ${d.photo ? `<div class="credit">${credit(d)}</div>` : ""}
      <div class="hero-body wrap">
        <div class="kicker"><span class="dot"></span>Today's best find${d.origin_kind === "drive" ? " · worth the drive" : ""}</div>
        <h1>${esc(d.city)} <em>for ${money(d.price)}</em></h1>
        <div class="hero-meta">
          <span>${esc(d.origin)} → ${esc(d.dest)} · ${d.trip === "RT" ? `${fmtDate(d.depart)}–${fmtDate(d.return)}` : `one way ${fmtDate(d.depart)}`}</span>
          ${d.stay && d.stay.picks && d.stay.picks.length ? `<span>Flight + ${d.nights} nights ≈ <b>${money(d.price + stayPP(d.stay.picks[0].total))}</b>/person</span>` : ""}
          ${d.airline_name ? `<span>${esc(d.airline_name)}</span>` : ""}${stopsTxt(d.stops) ? `<span>${esc(stopsTxt(d.stops))}</span>` : ""}
        </div>
        <div class="hero-cta">${badges(d, true)}${pct ? "" : ""}
          <a class="btn" href="${esc(safeUrl(d.link))}" target="_blank" rel="noopener">${bookLabel(d)} ↗</a>
          <a class="btn ghost" href="#deals-section" id="hero-more">See all deals</a></div>
      </div>`;
    $("#hero-more").addEventListener("click", (e) => { e.preventDefault(); $("#deals-section").scrollIntoView({ behavior: "smooth" }); });
  }

  // ---- filters ----
  function nightsOk(d) {
    if (!state.len) return true;
    if (d.trip !== "RT" || d.nights == null) return false;
    const [a, b] = state.len.split("-").map(Number);
    return d.nights >= a && d.nights <= b;
  }
  function matches(d) {
    if (state.origins.size && !state.origins.has(d.origin)) return false;
    if (state.region && d.region !== state.region) return false;
    if (state.month && (d.depart || "").slice(0, 7) !== state.month) return false;
    if (state.trip && d.trip !== state.trip) return false;
    if (state.max < 1500 && d.price > state.max) return false;
    if (state.nonstop && d.stops !== 0) return false;
    if (state.dealsOnly && !(d.label === "deal" || d.label === "mistake")) return false;
    return nightsOk(d);
  }
  const SORTS = {
    score: (a, b) => b.score - a.score,
    price: (a, b) => a.price - b.price,
    pct: (a, b) => (b.pct_below ?? -9) - (a.pct_below ?? -9),
    mile: (a, b) => (a.per_1000mi ?? 1e9) - (b.per_1000mi ?? 1e9),
    date: (a, b) => (a.depart || "9").localeCompare(b.depart || "9"),
  };

  function buildFilters() {
    const o = DATA.meta.origins;
    const counts = {};
    DATA.deals.forEach((d) => { counts[d.origin] = (counts[d.origin] || 0) + 1; });
    $("#f-origin").innerHTML = `<button type="button" class="chip" data-o="" aria-pressed="true">All airports</button>` +
      Object.keys(o).map((k) => `<button type="button" class="chip" data-o="${k}" aria-pressed="false">${k}${o[k].kind === "drive" ? " 🚗" : ""} <small>${counts[k] || 0}</small></button>`).join("");
    $("#f-origin").addEventListener("click", (e) => {
      const btn = e.target.closest(".chip"); if (!btn) return;
      const k = btn.dataset.o;
      if (!k) state.origins.clear(); else state.origins.has(k) ? state.origins.delete(k) : state.origins.add(k);
      [...$("#f-origin").children].forEach((c) => c.setAttribute("aria-pressed", c.dataset.o ? String(state.origins.has(c.dataset.o)) : String(!state.origins.size)));
      update();
    });
    const regions = [...new Set(DATA.deals.map((d) => d.region).filter((r) => r && r !== "Other"))].sort();
    $("#f-region").insertAdjacentHTML("beforeend", regions.map((r) => `<option>${esc(r)}</option>`).join(""));
    const months = [...new Set(DATA.deals.map((d) => (d.depart || "").slice(0, 7)).filter(Boolean))].sort();
    $("#f-month").insertAdjacentHTML("beforeend", months.map((m) => `<option value="${m}">${new Date(m + "-15").toLocaleDateString("en-US", { month: "long", year: "numeric" })}</option>`).join(""));
    const bind = (id, key, ev = "change", get = (el) => el.value) => $(id).addEventListener(ev, (e) => { state[key] = get(e.target); update(); });
    bind("#f-region", "region"); bind("#f-month", "month"); bind("#f-trip", "trip"); bind("#f-len", "len"); bind("#f-sort", "sort");
    bind("#f-nonstop", "nonstop", "change", (el) => el.checked); bind("#f-deals", "dealsOnly", "change", (el) => el.checked);
    $("#f-max").addEventListener("input", (e) => { state.max = +e.target.value; $("#f-max-out").textContent = state.max >= 1500 ? "any" : money(state.max); update(); });
    $("#f-reset").addEventListener("click", () => {
      Object.assign(state, { region: "", month: "", trip: "", len: "", sort: "score", max: 1500, nonstop: false, dealsOnly: false });
      state.origins.clear(); $("#filters").reset(); $("#f-max-out").textContent = "any";
      [...$("#f-origin").children].forEach((c) => c.setAttribute("aria-pressed", String(!c.dataset.o)));
      update();
    });
  }

  function activeCount() {
    return [state.region, state.month, state.trip, state.len, state.sort !== "score", state.max < 1500, state.nonstop, state.dealsOnly].filter(Boolean).length;
  }
  $("#f-toggle").addEventListener("click", (e) => {
    const open = $("#f-row").classList.toggle("open");
    e.currentTarget.setAttribute("aria-expanded", String(open));
  });

  // ---- render ----
  function update(resetPage = true) {
    if (resetPage) shown = PAGE;
    const n = activeCount();
    $("#f-active").textContent = n ? `${n} active` : "";
    const fares = DATA.deals.filter((d) => d.source === "Travelpayouts");
    const list = fares.filter(matches).sort(SORTS[state.sort]);
    $("#deals").innerHTML = list.length ? list.slice(0, shown).map(card).join("")
      : `<div class="empty">Nothing matches those filters right now. Try a wider price or any month.</div>`;
    $("#count").textContent = `${list.length} fare${list.length === 1 ? "" : "s"} · prices per person in USD`;
    $("#more").hidden = list.length <= shown;

    const mistakes = DATA.deals.filter((d) => d.label === "mistake");
    $("#mistakes-section").hidden = !mistakes.length;
    $("#mistakes").innerHTML = mistakes.map(card).join("");

    const rss = DATA.deals.filter((d) => d.source !== "Travelpayouts" && matchesRss(d));
    $("#rss-section").hidden = !rss.length;
    $("#rss").innerHTML = rss.sort((a, b) => a.price - b.price).map(card).join("");
    drawMap(list.concat(rss));
  }
  function matchesRss(d) {
    if (state.origins.size && !state.origins.has(d.origin)) return false;
    if (state.region && d.region !== state.region) return false;
    if (state.max < 1500 && d.price > state.max) return false;
    return true;
  }

  function drawMap(list) {
    if (!window.L) return;
    if (!map) {
      map = L.map("map", { scrollWheelZoom: false, worldCopyJump: true, tap: true }).setView([35, -40], 2);
      // Standard OpenStreetMap tiles (light use, attribution required). Dark mode is a CSS filter.
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 8, className: "osm-tiles",
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      }).addTo(map);
      markers = L.layerGroup().addTo(map);
      L.marker([44.88, -93.21], { icon: L.divIcon({ className: "", html: `<span class="pin home">MSP</span>`, iconSize: [0, 0] }) }).addTo(map);
    }
    markers.clearLayers();
    const best = {};
    list.forEach((d) => {
      if (d.lat == null) return;
      const k = d.dest_city || d.city;
      if (!best[k] || d.price < best[k].price) best[k] = d;
    });
    const ranked = Object.values(best).sort((a, b) => b.score - a.score);
    ranked.forEach((d, i) => {
      // Price tags for deals and the top 20; small dots for the rest so the map stays readable
      const tag = d.label !== "fare" || i < 20;
      const icon = L.divIcon({ className: "", html: tag ? `<span class="pin ${d.label}">${money(d.price)}</span>` : `<span class="dot-pin"></span>`, iconSize: [0, 0] });
      L.marker([d.lat, d.lon], { icon, riseOnHover: true, zIndexOffset: d.label === "fare" ? 0 : 500 })
        .bindPopup(`<b>${esc(d.city)}</b> · ${esc(d.country || "")}<br>${esc(d.origin)} → ${esc(d.dest || d.dest_city || "")} · ${money(d.price)} ${d.trip === "RT" ? "round trip" : "one way"}
          ${d.depart ? `<br>${fmtDate(d.depart)}${d.return ? " – " + fmtDate(d.return) : ""}` : ""}
          ${d.pct_below != null && d.pct_below > 0 ? `<br><b style="color:#12a463">${Math.round(d.pct_below * 100)}% below normal</b>` : ""}
          <br><a href="${esc(safeUrl(d.link))}" target="_blank" rel="noopener">${bookLabel(d)} ↗</a>`)
        .addTo(markers);
    });
  }

  function renderStatus() {
    const m = DATA.meta;
    const when = new Date(m.generated_at);
    const abs = when.toLocaleString("en-US", { weekday: "short", hour: "numeric", minute: "2-digit", timeZoneName: "short" });
    $("#status").innerHTML = `<span>Last updated <b>${esc(ago(m.generated_at))}</b> (${esc(abs)})</span>
      <span><b>${m.counts.deals}</b> deals · <b>${m.counts.mistakes}</b> mistake fares · <b>${m.counts.verified}</b> live-checked</span>
      <span>Sources: Travelpayouts (${m.counts.travelpayouts_fares} fares), Google Flights via SerpApi, deal-site RSS</span>`;
    $("#footer-meta").textContent = `Tracking ${m.routes_tracked} routes · ${m.history_days} day${m.history_days === 1 ? "" : "s"} of price history so far · SerpApi searches used this month: ${m.serpapi?.used ?? 0}/250.`;
  }

  // ---- party toggle ----
  function bindParty() {
    const btns = document.querySelectorAll(".party button");
    const sync = () => btns.forEach((b) => b.setAttribute("aria-pressed", String(+b.dataset.n === party)));
    btns.forEach((b) => b.addEventListener("click", () => { party = +b.dataset.n; store.set("party", party); sync(); renderHero(DATA.deals); update(false); }));
    sync();
  }

  $("#more").addEventListener("click", () => { shown += PAGE; update(false); });

  fetch("data/deals.json", { cache: "no-cache" })
    .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then((data) => {
      DATA = data;
      renderStatus(); buildFilters(); bindParty(); renderHero(DATA.deals); update();
      toTop();
    })
    .catch((e) => {
      $("#hero").innerHTML = `<div class="hero-skeleton">Couldn't load deals (${esc(e.message)}). Try reloading.</div>`;
    });
})();
