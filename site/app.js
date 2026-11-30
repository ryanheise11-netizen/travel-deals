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
  const state = { origins: new Set(), region: "", month: "", trip: "", len: "", sort: "score", max: 1500, nonstop: false, dealsOnly: false, savedOnly: false, intl: false, live: false, fitsBreaks: false, weekend: false };
  // Saved trips live on this device only: { key: {price, city, origin, dest, trip, depart, return, saved_at} }
  let saved = store.get("saved", {});
  // Settings: include a hotel in the price, and which level
  const opts = Object.assign({ hotel: false, tier: "mid" }, store.get("opts", {}));
  // ---- my breaks (Winona State 2026–27, from winona.edu; editable in Settings) ----
  // Season end: Feb 21 if no conference tournament, else the day after the NSIC final
  // (2027 dates not posted yet; Mar 2 follows the usual Saturday–Tuesday pattern).
  const SEASON_END = { feb21: "2027-02-21", tourney: "2027-03-02" };
  const addDays = (iso, n) => { const t = new Date(iso + "T12:00:00Z"); t.setUTCDate(t.getUTCDate() + n); return t.toISOString().slice(0, 10); };
  const WSU_BREAKS = () => [
    { id: "winter", name: "Winter break", start: "2026-12-11", end: "2027-01-10", on: false, note: "Off: basketball season" },
    { id: "season", name: "After basketball", start: addDays(SEASON_END[breakOpts.season], 1), end: "2027-03-14", on: true, early: 0, note: "Through spring break (Mar 8–12)" },
    { id: "springday", name: "Spring break day", start: "2027-04-09", end: "2027-04-11", on: true, note: "No classes Fri Apr 9" },
    { id: "summer", name: "Summer break", start: "2027-05-07", end: "2027-08-22", on: true, note: "After finals; fall start is an estimate" },
  ];
  const breakOpts = Object.assign({ season: "tourney" }, store.get("breakOpts", {}));
  let breaks = store.get("breaks", null) || WSU_BREAKS();
  const saveBreaks = () => { store.set("breaks", breaks); store.set("breakOpts", breakOpts); };
  // The break this trip fits in, or null
  function fitBreak(d) {
    if (!d.depart) return null;
    const ret = d.trip === "RT" ? d.return : d.depart;
    if (!ret) return null;
    return breaks.find((b) => b.on && b.start && b.end && d.depart >= addDays(b.start, -(b.early ?? 1)) && ret <= b.end) || null;
  }
  // Leave Thursday or Friday, back Sunday or Monday, 2–4 nights
  function weekendTrip(d) {
    if (d.trip !== "RT" || !d.depart || !d.return || d.nights < 2 || d.nights > 4) return false;
    const dow = (s) => new Date(s + "T12:00:00Z").getUTCDay();
    return [4, 5].includes(dow(d.depart)) && [0, 1].includes(dow(d.return));
  }

  const dkey = (d) => d.source === "Travelpayouts"
    ? [d.origin, d.dest_city || d.city, d.trip, d.depart || "", d.return || ""].join("_")
    : "rss_" + d.id;
  const byKey = (k) => DATA.deals.find((d) => dkey(d) === k);

  // ---- formatting ----
  const money = (n) => "$" + Math.round(n).toLocaleString("en-US");
  const fmtDate = (s) => s ? new Date(s + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "";
  const fmtDateY = (s) => s ? new Date(s + "T12:00:00").toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", year: "numeric" }) : "";
  const fmtTime = (t) => { if (!t) return ""; const [h, m] = t.split(":").map(Number); return `${(h % 12) || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`; };
  const stopsTxt = (n) => n == null ? null : n === 0 ? "Nonstop" : n === 1 ? "1 stop" : `${n} stops`;
  const dur = (m) => m ? `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m` : null;
  const ago = (iso) => {
    const s = (Date.now() - new Date(iso).getTime()) / 1000;
    if (s < 90) return "just now";
    if (s < 5400) return `${Math.round(s / 60)} min ago`;
    if (s < 129600) { const h = Math.round(s / 3600); return `${h} hour${h === 1 ? "" : "s"} ago`; }
    return `${Math.round(s / 86400)} days ago`;
  };
  // How old the shown price is: a live check's time, or when the cached price was found
  const ageTxt = (t) => ago(new Date(t * 1000).toISOString());
  const priceAge = (d) => {
    if (d.source !== "Travelpayouts") return null;
    if (d.verified && d.verified_at) return { cls: "fresh", txt: `✓ Live, checked ${ageTxt(d.verified_at)}` };
    if (!d.price_seen) return null;
    const days = (Date.now() / 1000 - d.price_seen) / 86400;
    return { cls: days > 7 ? "old" : days > 4 ? "stale" : "", txt: `Seen ${ageTxt(d.price_seen)}` };
  };
  const priceLine = (d) => {
    const pp = money(d.price);
    return party > 1 ? `${pp}<span> /person · ${money(d.price * party)} for ${party}</span>` : `${pp}<span> /person</span>`;
  };

  // ---- verdicts (Google-style "low / typical / high", in plain English) ----
  function verdict(d) {
    const p = d.pct_below;
    if (d.label === "mistake") return { cls: "v-mistake", txt: "Possible mistake fare" };
    if (p == null) return d.source === "Travelpayouts" ? { cls: "v-new", txt: "New route · still learning its normal price" } : { cls: "v-new", txt: "Spotted by a deal site" };
    if (p >= 0.30) return { cls: "v-great", txt: "Great deal" };
    if (p >= 0.12) return { cls: "v-good", txt: "Good price" };
    if (p >= -0.08) return { cls: "v-typical", txt: "Typical price" };
    return { cls: "v-high", txt: "Higher than usual" };
  }
  const tripWord = (d) => d.trip === "RT" ? "Round trips" : "One-way flights";
  function why(d) {
    if (d.source !== "Travelpayouts") return "A deal blog found this fare. Blog deals usually work on many dates, so open the post for the calendar of dates that still work.";
    const route = `${tripWord(d)} from ${d.origin_name || d.origin} to ${d.city}`;
    if (!d.baseline || d.pct_below == null) return `We haven't watched ${route.toLowerCase().replace(/^\w/, (c) => c.toUpperCase())} long enough to know the normal price yet, so there's no % off. ${d.per_1000mi ? `At ${money(d.per_1000mi)} per 1,000 miles it ${d.per_1000mi <= 60 ? "is cheap for the distance" : "is not especially cheap for the distance"}.` : ""}`;
    const diff = d.baseline - d.price;
    const src = d.baseline_source || "";
    const basis = src.startsWith("Google") && d.typical_range ? `Google Flights says this route usually costs ${money(d.typical_range[0])}–${money(d.typical_range[1])}`
      : src.includes("history") && !src.includes("early") ? `Over ${src.replace(" price history", "")} of tracking, this route has usually cost about ${money(d.baseline)}`
      : `${route} usually cost about ${money(d.baseline)} (the middle of the cheapest fare in each upcoming month)`;
    const delta = diff > 0 ? `This one is ${money(d.price)}, about <b>${money(diff)} less</b> (${Math.round(d.pct_below * 100)}% below).`
      : `This one is ${money(d.price)}, about ${money(-diff)} more than usual. It's here because it's still cheap for the distance or nonstop.`;
    const g = d.price_level ? ` Google rates today's prices for these dates as <b>${esc(d.price_level)}</b>.` : "";
    return `${basis}. ${delta}${g}`;
  }

  function badges(d, inHero = false) {
    const b = [];
    if (d.label === "mistake") b.push(`<span class="badge mistake">⚡ Possible mistake fare</span>`);
    if (d.pct_below != null && d.pct_below >= 0.05) b.push(`<span class="badge pct">${Math.round(d.pct_below * 100)}% below normal</span>`);
    const fb = fitBreak(d);
    if (fb) b.push(`<span class="badge brk">🎒 ${esc(fb.name)}</span>`);
    if (!inHero) {
      if (d.verified) b.push(`<span class="badge live">✓ Live price</span>`);
      else if (d.source === "Travelpayouts") b.push(`<span class="badge" title="From recent searches; may have changed">Cached</span>`);
      const sv = saved[dkey(d)];
      if (sv && sv.price !== d.price) b.push(`<span class="badge ${d.price < sv.price ? "pct" : "up"}">${d.price < sv.price ? "↓" : "↑"} ${money(Math.abs(d.price - sv.price))} since you saved</span>`);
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
  const tierPick = () => (opts.tier === "budget" ? "Budget pick" : "Mid-range pick");
  const tierName = () => (opts.tier === "budget" ? "budget" : "mid-range");
  // Room price for the whole stay at the chosen level: the trip's own search if it has one, else the city's rate
  function hotelFor(d) {
    if (d.trip !== "RT" || !d.nights) return null;
    const p = d.stay && d.stay.picks && d.stay.picks.find((x) => x.pick === tierPick());
    if (p) return { room: p.total, night: p.per_night, src: "live", name: p.name };
    const h = d.hotel_night; if (!h) return null;
    const night = opts.tier === "budget" ? h.budget : h.mid;
    return { room: night * d.nights, night, src: h.src };
  }
  const withHotel = (d) => opts.hotel && !!hotelFor(d);
  const hotelPP = (d) => { const h = hotelFor(d); return h ? stayPP(h.room) : 0; };
  const total = (d) => d.price + (withHotel(d) ? hotelPP(d) : 0);
  const srcTxt = { live: "live price for your dates", city: "from recent searches there", estimate: "estimate" };
  function hotelLine(d) {
    if (!opts.hotel) return "";
    if (!withHotel(d)) return `<div class="combo muted">${d.trip === "RT" ? "No hotel price yet. Flight only" : "One way, so flight only"}</div>`;
    const h = hotelFor(d);
    return `<div class="combo">✈️ ${money(d.price)} flight + 🏨 ${money(hotelPP(d))} hotel <span>${d.nights} night${d.nights === 1 ? "" : "s"} · ${tierName()} ~${money(h.night)}/night · ${srcTxt[h.src]}</span></div>`;
  }
  function stayLinks(d) {
    if (!d.depart || !d.return) return "";
    const place = `${d.city}${d.country ? ", " + d.country : ""}`;
    const q = encodeURIComponent(place);
    const booking = `https://www.booking.com/searchresults.html?ss=${q}&checkin=${d.depart}&checkout=${d.return}&group_adults=${party}&no_rooms=${rooms()}&group_children=0`;
    const airbnb = `https://www.airbnb.com/s/${encodeURIComponent(place.replace(/, /g, "--"))}/homes?checkin=${d.depart}&checkout=${d.return}&adults=${party}`;
    const google = `https://www.google.com/travel/search?q=${encodeURIComponent("hotels in " + place)}&checkin=${d.depart}&checkout=${d.return}&adults=${party}&hl=en&gl=us&curr=USD`;
    return `<div class="stay-links">Find stays: <a href="${esc(booking)}" target="_blank" rel="noopener">Booking.com</a> · <a href="${esc(airbnb)}" target="_blank" rel="noopener">Airbnb</a> · <a href="${esc(google)}" target="_blank" rel="noopener">Google Hotels</a></div>`;
  }
  const ratingWord = (r) => r >= 4.7 ? "Exceptional" : r >= 4.5 ? "Excellent" : r >= 4.2 ? "Very good" : r >= 4.0 ? "Good" : "";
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
          <b>${esc(p.name)}${p.stars ? ` <span class="stars" aria-label="${esc(p.stars)}-star">${"★".repeat(Math.min(5, +p.stars || 0))}</span>` : ""}</b>
          ${p.rating ? `<span class="score"><span class="score-box">${esc(Number(p.rating).toFixed(1))}</span> ${ratingWord(p.rating)}${p.reviews ? ` · ${Number(p.reviews).toLocaleString()} reviews` : ""}${p.location_rating ? ` · Location ${esc(Number(p.location_rating).toFixed(1))}` : ""}</span>` : ""}
          ${(p.perks && p.perks.length) || p.deal ? `<span class="perks">${p.deal ? `<span class="perk deal">${esc(p.deal)}</span>` : ""}${(p.perks || []).map((x) => `<span class="perk">${esc(x)}</span>`).join("")}</span>` : ""}
          <span class="stay-sub">${money(p.per_night)}/night · ${money(p.total)} for ${n} nights</span></span>
        <span class="stay-pp">${money(stayPP(p.total))}<small>/person</small></span></a>`;
    const tp = s.picks.find((x) => x.pick === tierPick()) || s.picks[0];
    const total = d.price + stayPP(tp.total);
    return `<div class="stay"><div class="stay-head">Where to stay <span>${party === 1 ? "solo room" : `${rooms()} room${rooms() > 1 ? "s" : ""} for ${party}`}</span></div>
      ${s.picks.map((p, i) => pick(p, i === 0)).join("")}
      <div class="trip-total">Flight + ${n} nights (${esc(tp.pick.replace(" pick", "").toLowerCase())}) ≈ <b>${money(total)}</b> per person${party > 1 ? ` · ${money(total * party)} for ${party}` : ""}</div>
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
    const dates = d.depart
      ? (d.trip === "RT" ? `${fmtDate(d.depart)}${d.depart_time ? " " + fmtTime(d.depart_time) : ""} → ${fmtDate(d.return)}${d.return_time ? " " + fmtTime(d.return_time) : ""} · ${d.nights} night${d.nights === 1 ? "" : "s"}`
        : `One way · ${fmtDateY(d.depart)}${d.depart_time ? " · " + fmtTime(d.depart_time) : ""}`)
      : (isRss ? "Various dates" : "");
    const facts = [
      d.airline_name && `<span class="badge">${esc(d.airline_name)}</span>`,
      stopsTxt(d.stops) && `<span class="badge">${esc(stopsTxt(d.stops))}</span>`,
      d.per_1000mi && `<span class="badge" title="Price per 1,000 miles flown">${money(d.per_1000mi)}/1k mi</span>`,
      `<span class="badge">${esc(d.trip === "RT" ? "Round trip" : "One way")}</span>`,
    ].filter(Boolean).join("");
    const v = verdict(d);
    const compare = d.baseline && d.pct_below != null
      ? `<span class="vtag ${v.cls}">${v.txt}</span> Usually about <b>${money(d.baseline)}</b> · ${esc(d.baseline_source)}${d.cached_price && d.verified && d.cached_price !== d.price ? ` · cached quote was ${money(d.cached_price)}` : ""}`
      : (isRss ? "" : `Not enough history yet to judge this route`);
    const k = esc(dkey(d)), isSaved = !!saved[dkey(d)];
    return `<article class="card${d.label === "mistake" ? " is-mistake" : ""}">
      <div class="card-media" data-open="${k}" role="button" tabindex="0" aria-label="Details for ${esc(d.city)}">${media(d)}
        <button type="button" class="save-btn" data-save="${k}" aria-pressed="${isSaved}" aria-label="${isSaved ? "Unsave" : "Save"} this trip">${isSaved ? "★" : "☆"}</button>
        <div class="tl">${badges(d)}${tl.join("")}</div>
        <div class="overlay"><div><div class="city">${esc(d.city)}</div><div class="country">${esc(d.country || d.dest_text || "")}</div></div>
          <div class="price">${d.baseline && d.pct_below >= 0.05 ? `<s aria-label="usually">${money(d.baseline + (withHotel(d) ? hotelPP(d) : 0))}</s>` : ""}<strong>${money(total(d))}</strong><span>${withHotel(d) ? "flight + hotel" : d.trip === "RT" ? "round trip" : "one way"}${party > 1 ? ` · ${money(total(d) * party)} for ${party}` : " /person"}</span></div></div>
      </div>
      <div class="card-body">
        ${hotelLine(d)}
        <div class="route">${esc(d.origin)} <span class="arrow">→</span> ${esc(d.dest || d.dest_city || d.city)}
          <span class="badge" style="margin-left:auto">${esc(d.source)}</span></div>
        ${isRss && d.headline ? `<div class="headline">${esc(d.headline)}</div>` : ""}
        ${dates ? `<div class="dates">${esc(dates)}${d.duration_min && !isRss ? ` · ${esc(dur(d.duration_min))} out` : ""}</div>` : ""}
        ${priceAge(d) ? `<div class="age ${priceAge(d).cls}" title="${d.verified ? "Re-checked live on Google Flights" : "When this cached price was found. Older prices are more likely to be gone."}">${esc(priceAge(d).txt)}</div>` : ""}
        <div class="facts">${facts}</div>
        ${compare ? `<div class="compare">${compare}</div>` : ""}
        ${stayBlock(d)}
        <div class="card-foot">
          <button type="button" class="btn soft" data-open="${k}">Why it's a deal</button>
          <a class="btn" href="${esc(safeUrl(d.link))}" target="_blank" rel="noopener">${bookLabel(d)} ↗</a></div>
        ${d.photo ? `<div class="photo-credit">${credit(d)}</div>` : ""}
      </div></article>`;
  }

  // ---- hero ----
  function renderHero(list) {
    const all = list.filter((d) => d.source === "Travelpayouts").sort((a, b) => b.score - a.score);
    // Prefer trips a student would actually take (3–10 nights, 0–1 stops each way, under 20 h out)
    const fits = all.filter((x) => x.student_fit);
    const pool = fits.some((x) => x.photo && x.label !== "fare") ? fits : all;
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
        <div class="kicker"><span class="dot"></span>Best find this update</div>
        <h1>${esc(d.city)} <em>for ${money(total(d))}</em></h1>
        ${withHotel(d) ? `<p class="hero-why">${money(d.price)} flight + ${money(hotelPP(d))} ${tierName()} hotel, per person</p>` : ""}
        <div class="hero-meta">
          <span>${esc(d.origin)} → ${esc(d.dest)} · ${d.trip === "RT" ? `${fmtDate(d.depart)}–${fmtDate(d.return)}` : `one way ${fmtDate(d.depart)}`}</span>
          ${!opts.hotel && d.stay && d.stay.picks && d.stay.picks.length ? `<span>Flight + ${d.nights} nights ≈ <b>${money(d.price + stayPP(d.stay.picks[0].total))}</b>/person</span>` : ""}
          ${d.airline_name ? `<span>${esc(d.airline_name)}</span>` : ""}${stopsTxt(d.stops) ? `<span>${esc(stopsTxt(d.stops))}</span>` : ""}
        </div>
        ${d.baseline && d.pct_below > 0 ? `<p class="hero-why">Usually about ${money(d.baseline)}. You save around ${money(d.baseline - d.price)} per person.</p>` : ""}
        <div class="hero-cta">${badges(d, true)}${d.verified ? `<span class="badge">✓ Live price</span>` : ""}
          <a class="btn" href="${esc(safeUrl(d.link))}" target="_blank" rel="noopener">${bookLabel(d)} ↗</a>
          <button type="button" class="btn ghost" data-open="${esc(dkey(d))}">Why it's a deal</button>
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
    if (state.max < 1500 && total(d) > state.max) return false;
    if (state.nonstop && d.stops !== 0) return false;
    if (state.dealsOnly && !(d.label === "deal" || d.label === "mistake")) return false;
    if (state.savedOnly && !saved[dkey(d)]) return false;
    if (state.intl && d.region === "USA & Canada") return false;
    if (state.live && !d.verified) return false;
    if (state.fitsBreaks && !fitBreak(d)) return false;
    if (state.weekend && !weekendTrip(d)) return false;
    return nightsOk(d);
  }
  const SORTS = {
    score: (a, b) => b.score - a.score,
    price: (a, b) => total(a) - total(b),
    pct: (a, b) => (b.pct_below ?? -9) - (a.pct_below ?? -9),
    mile: (a, b) => (a.per_1000mi ?? 1e9) - (b.per_1000mi ?? 1e9),
    fast: (a, b) => (a.duration_min ?? 1e9) - (b.duration_min ?? 1e9),
    date: (a, b) => (a.depart || "9").localeCompare(b.depart || "9"),
  };

  function buildFilters() {
    const o = DATA.meta.origins;
    const counts = {};
    DATA.deals.forEach((d) => { counts[d.origin] = (counts[d.origin] || 0) + 1; });
    $("#f-origin").innerHTML = `<button type="button" class="chip" data-o="" aria-pressed="true">All airports</button>` +
      Object.keys(o).map((k) => `<button type="button" class="chip" data-o="${k}" aria-pressed="false">${k} <small>${counts[k] || 0}</small></button>`).join("") +
      `<button type="button" class="chip saved-chip" id="f-saved" aria-pressed="false">★ Saved <small id="saved-n">0</small></button>` +
      `<button type="button" class="chip" id="f-hotel" aria-pressed="${opts.hotel}" title="Include a hotel in the price (Settings ⚙︎)">🏨 + Hotel</button>`;
    $("#f-origin").addEventListener("click", (e) => {
      if (e.target.closest("#f-hotel")) {
        opts.hotel = !opts.hotel; applyOpts();
        if (opts.hotel) toast(`Prices now include a ${tierName()} hotel. Change the level in Settings ⚙︎`);
        return;
      }
      if (e.target.closest("#f-saved")) {
        state.savedOnly = !state.savedOnly; $("#f-saved").setAttribute("aria-pressed", String(state.savedOnly)); update(); return;
      }
      const btn = e.target.closest(".chip"); if (!btn) return;
      const k = btn.dataset.o;
      if (!k) state.origins.clear(); else state.origins.has(k) ? state.origins.delete(k) : state.origins.add(k);
      [...$("#f-origin").querySelectorAll("[data-o]")].forEach((c) => c.setAttribute("aria-pressed", c.dataset.o ? String(state.origins.has(c.dataset.o)) : String(!state.origins.size)));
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
      Object.assign(state, { region: "", month: "", trip: "", len: "", sort: "score", max: 1500, nonstop: false, dealsOnly: false, savedOnly: false, intl: false, live: false, fitsBreaks: false, weekend: false });
      state.origins.clear(); $("#filters").reset(); $("#f-max-out").textContent = "any";
      [...$("#f-origin").querySelectorAll("[data-o]")].forEach((c) => c.setAttribute("aria-pressed", String(!c.dataset.o)));
      $("#f-saved").setAttribute("aria-pressed", "false");
      update();
    });
  }

  function activeCount() {
    return [state.region, state.month, state.trip, state.len, state.sort !== "score", state.max < 1500, state.nonstop, state.dealsOnly, state.fitsBreaks, state.weekend].filter(Boolean).length;
  }

  // ---- popular filters: one-tap chips with live counts (Booking.com-style) ----
  const QUICK = [
    { id: "nonstop", label: "Nonstop", on: () => state.nonstop, set: (v) => { state.nonstop = v; $("#f-nonstop").checked = v; }, test: (d) => d.stops === 0 },
    { id: "breaks", label: "🎒 Fits my breaks", on: () => state.fitsBreaks, set: (v) => { state.fitsBreaks = v; }, test: (d) => !!fitBreak(d) },
    { id: "weekend", label: "Weekend trip", on: () => state.weekend, set: (v) => { state.weekend = v; }, test: weekendTrip },
    { id: "cheap", label: "Under $300", on: () => state.max === 300, set: (v) => { state.max = v ? 300 : 1500; $("#f-max").value = state.max; $("#f-max-out").textContent = v ? money(300) : "any"; }, test: (d) => total(d) <= 300 },
    { id: "deals", label: "Great deals", on: () => state.dealsOnly, set: (v) => { state.dealsOnly = v; $("#f-deals").checked = v; }, test: (d) => d.label === "deal" || d.label === "mistake" },
    { id: "intl", label: "International", on: () => state.intl, set: (v) => { state.intl = v; }, test: (d) => d.region !== "USA & Canada" },
    { id: "live", label: "✓ Live prices", on: () => state.live, set: (v) => { state.live = v; }, test: (d) => !!d.verified },
  ];
  function renderQuick(fares, list) {
    $("#f-quick").innerHTML = QUICK.map((q) => {
      const n = q.on() ? list.length : list.filter(q.test).length;
      return `<button type="button" class="chip" data-q="${q.id}" aria-pressed="${q.on()}"${!n && !q.on() ? " disabled" : ""}>${q.label} <small>${n}</small></button>`;
    }).join("");
  }
  $("#f-quick").addEventListener("click", (e) => {
    const b = e.target.closest("[data-q]"); if (!b) return;
    const q = QUICK.find((x) => x.id === b.dataset.q); q.set(!q.on()); update();
  });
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
    $("#saved-n").textContent = Object.keys(saved).length;
    renderQuick(fares, list);
    const emptyMsg = state.savedOnly
      ? "No saved trips here yet. Tap ☆ on any deal to keep an eye on it. You'll see if the price moves next time you visit."
      : "Nothing matches those filters right now. Try a wider price or any month.";
    $("#deals").innerHTML = (list.length ? list.slice(0, shown).map(card).join("") : `<div class="empty">${emptyMsg}</div>`) + (state.savedOnly ? goneSaved() : "");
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
  // Saved trips that aren't in this update any more (sold out or price went up)
  function goneSaved() {
    const live = new Set(DATA.deals.map(dkey));
    const gone = Object.entries(saved).filter(([k]) => !live.has(k));
    if (!gone.length) return "";
    return `<div class="gone"><h3>No longer listed</h3><p>These saved trips dropped off since you saved them. The fare probably sold out or went up. Tap one to check today's price.</p>
      ${gone.map(([k, s]) => `<div class="gone-row"><a href="${esc(gfSearch(s))}" target="_blank" rel="noopener"><b>${esc(s.origin)} → ${esc(s.city)}</b>
        <span>${esc(s.depart ? fmtDate(s.depart) + (s.return ? " – " + fmtDate(s.return) : "") : "")} · was ${money(s.price)}</span></a>
        <button type="button" class="link-btn" data-save="${esc(k)}">Remove</button></div>`).join("")}</div>`;
  }
  const gfSearch = (s) => `https://www.google.com/travel/flights?q=${encodeURIComponent(`Flights from ${s.origin} to ${s.dest || s.city}${s.depart ? " on " + s.depart : ""}${s.return ? " through " + s.return : (s.trip === "OW" ? " one way" : "")}`)}&curr=USD&hl=en&gl=us`;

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
      if (!best[k] || total(d) < total(best[k])) best[k] = d;
    });
    const ranked = Object.values(best).sort((a, b) => b.score - a.score);
    ranked.forEach((d, i) => {
      // Price tags for deals and the top 20; small dots for the rest so the map stays readable
      const tag = d.label !== "fare" || i < 20;
      const icon = L.divIcon({ className: "", html: tag ? `<span class="pin ${d.label}">${money(total(d))}</span>` : `<span class="dot-pin"></span>`, iconSize: [0, 0] });
      L.marker([d.lat, d.lon], { icon, riseOnHover: true, zIndexOffset: d.label === "fare" ? 0 : 500 })
        .bindPopup(`<b>${esc(d.city)}</b> · ${esc(d.country || "")}<br>${esc(d.origin)} → ${esc(d.dest || d.dest_city || "")} · ${money(total(d))} ${withHotel(d) ? "flight + hotel" : d.trip === "RT" ? "round trip" : "one way"}
          ${d.depart ? `<br>${fmtDate(d.depart)}${d.return ? " – " + fmtDate(d.return) : ""}` : ""}
          ${d.pct_below != null && d.pct_below > 0 ? `<br><b style="color:#12a463">${Math.round(d.pct_below * 100)}% below normal</b>` : ""}
          <br><a href="#" data-open="${esc(dkey(d))}">Details</a> · <a href="${esc(safeUrl(d.link))}" target="_blank" rel="noopener">${bookLabel(d)} ↗</a>`)
        .addTo(markers);
    });
  }

  // Workflow cron: 12:17 UTC on odd days of the month (GitHub can start a little late)
  function nextRun() {
    const now = new Date();
    for (let i = 0; i < 4; i++) {
      const c = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + i, 12, 17));
      if (c > now && c.getUTCDate() % 2 === 1) return c;
    }
    return new Date(now.getTime() + 2 * 864e5);
  }

  function renderStatus() {
    const m = DATA.meta;
    const when = new Date(m.generated_at);
    const abs = when.toLocaleString("en-US", { weekday: "short", hour: "numeric", minute: "2-digit", timeZoneName: "short" });
    const nx = nextRun().toLocaleString("en-US", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    $("#status").innerHTML = `<span>Last updated <b>${esc(ago(m.generated_at))}</b> (${esc(abs)})</span>
      <span>Updates every 2 days · next about <b>${esc(nx)}</b></span>
      <span><b>${m.counts.deals}</b> deals · <b>${m.counts.mistakes}</b> mistake fares · <b>${m.counts.verified}</b> live-checked</span>
      <span>Sources: Travelpayouts (${m.counts.travelpayouts_fares} fares), Google Flights via SerpApi, deal-site RSS</span>`;
    $("#footer-meta").textContent = `Tracking ${m.routes_tracked} routes · ${m.history_days} day${m.history_days === 1 ? "" : "s"} of price history so far · SerpApi searches used this month: ${m.serpapi?.used ?? 0}/250.`;
  }

  // ---- party toggle ----
  function bindParty() {
    const btns = document.querySelectorAll(".party button");
    const sync = () => btns.forEach((b) => b.setAttribute("aria-pressed", String(+b.dataset.n === party)));
    btns.forEach((b) => b.addEventListener("click", () => { party = +b.dataset.n; store.set("party", party); sync(); renderHero(DATA.deals); update(false); renderCruises(); if (openKey) openDetail(openKey); }));
    sync();
  }

  // ---- charts (plain SVG/HTML, no libraries) ----
  function gauge(d) {
    const tr = d.typical_range && d.typical_range[0] && d.typical_range[1] ? d.typical_range : null;
    const lo = tr ? tr[0] : d.baseline * 0.85, hi = tr ? tr[1] : d.baseline * 1.15;
    if (!lo || !hi) return "";
    const min = Math.min(d.price, lo) * 0.8, max = Math.max(d.price, hi) * 1.12;
    const pos = (v) => ((v - min) / (max - min)) * 100;
    return `<div class="gauge" aria-label="Price compared with the usual range">
      <div class="g-track"><div class="g-band" style="left:${pos(lo)}%;width:${pos(hi) - pos(lo)}%"></div>
        <div class="g-mark ${d.price < lo ? "low" : d.price > hi ? "high" : ""}" style="left:${pos(d.price)}%"><span>${money(d.price)}</span></div></div>
      <div class="g-legend"><span>Cheaper</span><span>${tr ? "Google's typical range" : "Usual price"}: ${money(lo)}–${money(hi)}</span><span>Pricier</span></div></div>`;
  }
  function monthBars(d) {
    const bm = d.by_month; if (!bm) return "";
    const entries = Object.entries(bm);
    const max = Math.max(...entries.map(([, v]) => v)), min = Math.min(...entries.map(([, v]) => v));
    const mine = (d.depart || "").slice(0, 7);
    const cheapest = entries.find(([, v]) => v === min);
    const mName = (m, style = "short") => new Date(m + "-15T12:00:00").toLocaleDateString("en-US", { month: style });
    return `<h4>Cheapest month to go</h4>
      <div class="bars">${entries.map(([m, v]) => `<div class="bar${m === mine ? " mine" : ""}${v === min ? " min" : ""}" title="${mName(m, "long")}: ${money(v)}">
        <span class="bar-v">${money(v)}</span><span class="bar-fill" style="height:${Math.max(8, (v / max) * 100)}%"></span><span class="bar-m">${mName(m)}</span></div>`).join("")}</div>
      <p class="chart-note">Cheapest ${d.trip === "RT" ? "round trip" : "one-way fare"} seen for each month. ${cheapest[0] === mine ? "<b>Your dates are in the cheapest month.</b>" : `${mName(cheapest[0], "long")} is cheapest at <b>${money(min)}</b>.`} From recent searches, so treat it as a guide.</p>`;
  }
  function spark(d) {
    const h = d.history; if (!h || h.length < 2) return "";
    const vals = h.map((x) => x[1]), min = Math.min(...vals), max = Math.max(...vals), W = 320, H = 70, pad = 6;
    const x = (i) => pad + (i / (h.length - 1)) * (W - pad * 2), y = (v) => H - pad - ((v - min) / ((max - min) || 1)) * (H - pad * 2);
    const pts = h.map((p, i) => `${x(i).toFixed(1)},${y(p[1]).toFixed(1)}`).join(" ");
    return `<h4>Price we've tracked</h4>
      <svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Lowest fare per update, ${money(min)} to ${money(max)}">
        <polyline points="${pts}" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>
        <circle cx="${x(h.length - 1)}" cy="${y(vals[vals.length - 1])}" r="4" fill="currentColor"/></svg>
      <p class="chart-note">Lowest fare on this route at each update since ${fmtDate(h[0][0])}: ${money(min)} to ${money(max)}.</p>`;
  }

  // ---- how to book (tailored to the kind of fare) ----
  function howToBook(d) {
    if (d.source !== "Travelpayouts") return `<ol class="steps"><li>Open the post. It lists the dates that still work and the booking site to use.</li>
      <li>Search those dates from ${esc(d.origin)}. Blog fares often show on Google Flights too.</li>${rule24}</ol>`;
    const s = [];
    if (d.verified) s.push(`Tap <b>Book on Google Flights</b>. It opens this exact search, checked live ${d.verified_at ? esc(ago(new Date(d.verified_at * 1000).toISOString())) : "recently"}.`);
    else s.push(`This price came from someone's search in the last few days, so it may have moved. Tap <b>Check price</b> to see today's fare. If it's gone, try a few days either side${d.by_month ? " or the cheapest month above" : ""}.`);
    s.push(`When you can, pick <b>"Book with ${esc(d.airline_name || "the airline")}"</b> instead of a third-party site. Changes and refunds are much easier.`);
    if (d.label === "mistake") s.push(`<b>It's a possible mistake fare:</b> book it fast, then wait about a week before booking hotels or anything non-refundable. Airlines sometimes cancel these.`);
    s.push(`The cheapest fares are often <b>Basic Economy</b>: no seat choice and sometimes no carry-on bag. Check before you pay.`);
    if (party > 1) s.push(`Booking for ${party}? Search for all ${party} at once. If the total jumps, the cheapest seats ran out, so book what's left at the low price and the rest next.`);
    return `<ol class="steps">${s.map((x) => `<li>${x}</li>`).join("")}${rule24}</ol>`;
  }
  const rule24 = `<li><b>The 24-hour rule:</b> if you book directly with the airline a week or more before departure, US rules let you cancel within 24 hours without a fee (or hold the fare). That's time to check with friends.</li>`;

  // ---- detail sheet ----
  function detail(d) {
    const v = verdict(d), k = dkey(d), isSaved = !!saved[k];
    const rows = [
      ["Route", `${esc(d.origin_name || d.origin)} (${esc(d.origin)}) → ${esc(d.city)}${d.dest ? ` (${esc(d.dest)})` : ""}`],
      d.depart && ["Dates", d.trip === "RT" ? `${esc(fmtDateY(d.depart))} → ${esc(fmtDateY(d.return))} · ${d.nights} nights` : `One way · ${esc(fmtDateY(d.depart))}`],
      d.airline_name && ["Airline", esc(d.airline_name)],
      stopsTxt(d.stops) && ["Stops", esc(stopsTxt(d.stops)) + (d.duration_min ? ` · ${esc(dur(d.duration_min))} outbound` : "")],
      d.miles && ["Distance", `${Math.round(d.miles).toLocaleString()} miles each way${d.per_1000mi ? ` · ${money(d.per_1000mi)} per 1,000 mi` : ""}`],
      withHotel(d) && ["Hotel", `${money(hotelPP(d))} per person · ${tierName()} ~${money(hotelFor(d).night)}/night × ${d.nights} · ${rooms()} room${rooms() > 1 ? "s" : ""} for ${party} · ${srcTxt[hotelFor(d).src]}`],
      withHotel(d) && ["Total", `<b>${money(total(d))} per person</b>${party > 1 ? ` · ${money(total(d) * party)} for ${party}` : ""}`],
      ["Flight", `${money(d.price)} per person${party > 1 ? ` · ${money(d.price * party)} for ${party}` : ""}${d.verified ? " · ✓ live Google Flights price" : d.source === "Travelpayouts" ? " · cached from recent searches" : ""}${priceAge(d) ? ` · ${esc(priceAge(d).txt.replace("✓ Live, c", "c").replace(/^Seen/, "seen"))}` : ""}`],
    ].filter(Boolean);
    return `<div class="sheet-hero">${media(d, true)}
        <button type="button" class="sheet-close" data-close aria-label="Close">✕</button>
        <div class="overlay"><div><div class="city">${esc(d.city)}</div><div class="country">${esc(d.country || d.dest_text || "")}</div></div>
          <div class="price">${d.baseline && d.pct_below >= 0.05 ? `<s aria-label="usually">${money(d.baseline + (withHotel(d) ? hotelPP(d) : 0))}</s>` : ""}<strong>${money(total(d))}</strong><span>${withHotel(d) ? "flight + hotel" : d.trip === "RT" ? "round trip" : "one way"} /person</span></div></div></div>
      <div class="sheet-body">
        <div class="verdict ${v.cls}">${v.txt}${d.pct_below != null && d.pct_below > 0.04 ? ` · ${Math.round(d.pct_below * 100)}% below normal` : ""}</div>
        <p class="why">${why(d)}</p>
        ${d.baseline ? gauge(d) : ""}
        <div class="sheet-actions">
          <a class="btn" href="${esc(safeUrl(d.link))}" target="_blank" rel="noopener">${bookLabel(d)} ↗</a>
          <button type="button" class="btn soft" data-save="${esc(k)}" aria-pressed="${isSaved}">${isSaved ? "★ Saved" : "☆ Save"}</button>
          <button type="button" class="btn soft" data-share="${esc(k)}">Share</button></div>
        <h4>The trip</h4><dl class="facts-list">${rows.map(([a, b]) => `<div><dt>${a}</dt><dd>${b}</dd></div>`).join("")}</dl>
        ${monthBars(d)}${spark(d)}
        ${stayBlock(d)}
        <h4>How to book this</h4>${howToBook(d)}
        <p class="chart-note">${d.photo ? credit(d) + " · " : ""}Source: ${esc(d.source)}${d.baseline_source ? ` · normal price from ${esc(d.baseline_source)}` : ""}</p>
      </div>`;
  }
  let openKey = null;
  function openDetail(k) {
    const d = byKey(k); if (!d) return;
    openKey = k;
    const dlg = $("#sheet");
    $("#sheet-body").innerHTML = detail(d);
    $("#sheet-body").scrollTop = 0;
    if (!dlg.open) { dlg.showModal(); document.documentElement.classList.add("sheet-open"); }
    history.replaceState(null, "", `${location.pathname}?trip=${encodeURIComponent(k)}`);
  }
  function closeDetail() {
    const dlg = $("#sheet"); if (dlg.open) dlg.close();
  }
  $("#sheet").addEventListener("close", () => {
    openKey = null; document.documentElement.classList.remove("sheet-open");
    history.replaceState(null, "", location.pathname);
  });
  $("#sheet").addEventListener("click", (e) => { if (e.target === e.currentTarget) closeDetail(); }); // tap the backdrop

  function toggleSave(k) {
    if (saved[k]) delete saved[k];
    else {
      const d = byKey(k); if (!d) return;
      saved[k] = { price: d.price, city: d.city, origin: d.origin, dest: d.dest || d.dest_city, trip: d.trip, depart: d.depart, return: d.return, saved_at: Date.now() };
      toast(`Saved. Next visit, you'll see if ${d.city} gets cheaper or pricier.`);
    }
    store.set("saved", saved);
    update(false);
    if (openKey) openDetail(openKey);
  }
  async function share(k) {
    const d = byKey(k); if (!d) return;
    const url = `${location.origin}${location.pathname}?trip=${encodeURIComponent(k)}`;
    const text = `${d.city} for ${money(d.price)} ${d.trip === "RT" ? "round trip" : "one way"} from ${d.origin}${d.depart ? ` (${fmtDate(d.depart)}${d.return ? "–" + fmtDate(d.return) : ""})` : ""}`;
    try {
      if (navigator.share) await navigator.share({ title: "MSP Deals", text, url });
      else { await navigator.clipboard.writeText(`${text} ${url}`); toast("Link copied"); }
    } catch { /* user closed the share sheet */ }
  }
  let toastT;
  function toast(msg) {
    const t = $("#toast"); t.textContent = msg; t.hidden = false;
    clearTimeout(toastT); toastT = setTimeout(() => { t.hidden = true; }, 3800);
  }

  // One listener for every open / save / share / close button, wherever it is (cards, hero, map, sheet)
  document.addEventListener("click", (e) => {
    const sv = e.target.closest("[data-save]"); if (sv) { e.preventDefault(); e.stopPropagation(); toggleSave(sv.dataset.save); return; }
    const sh = e.target.closest("[data-share]"); if (sh) { e.preventDefault(); share(sh.dataset.share); return; }
    if (e.target.closest("[data-close]")) { closeDetail(); return; }
    const op = e.target.closest("[data-open]"); if (op) { e.preventDefault(); openDetail(op.dataset.open); }
  });
  document.addEventListener("keydown", (e) => {
    const op = e.target.closest && e.target.closest(".card-media[data-open]");
    if (op && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); openDetail(op.dataset.open); }
  });

  // ---- Royal Caribbean cruises (site/data/cruises.json) ----
  let CRUISES = null;
  const cState = { view: "fits" };
  const shipSlug = (n) => n.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  const fmtDay = (s) => new Date(s + "T12:00:00Z").toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
  const monthName = (m) => new Date(m + "-15T12:00:00Z").toLocaleDateString("en-US", { month: "long", timeZone: "UTC" });
  // Which of your breaks a sailing fits, and the departure days that work
  function cruiseFit(c) {
    const first = c.date || c.from, last = c.date || c.to;
    for (const b of breaks) {
      if (!b.on || !b.start || !b.end) continue;
      const lo = [first, addDays(b.start, -(b.early ?? 1))].sort()[1];
      const hi = [last, addDays(b.end, -c.nights)].sort()[0];
      if (lo <= hi) return { brk: b, lo, hi };
    }
    return null;
  }
  // Cheapest round trip from Minnesota in the month you'd sail; otherwise the nearest month we know
  function cruiseFlight(c, month) {
    const by = (CRUISES.flights || {})[c.port_city] || {};
    if (by[month]) return { ...by[month], month, exact: true };
    const ms = Object.keys(by); if (!ms.length) return null;
    const near = ms.sort((a, b) => Math.abs(new Date(a + "-15") - new Date(month + "-15")) - Math.abs(new Date(b + "-15") - new Date(month + "-15")))[0];
    return { ...by[near], month: near, exact: false };
  }
  function cruiseCalc(c) {
    const fit = cruiseFit(c);
    const leave = c.date || (fit ? fit.lo : [c.from, new Date().toISOString().slice(0, 10)].sort()[1]);
    const fl = cruiseFlight(c, leave.slice(0, 7));
    const h = (CRUISES.hotels || {})[c.port_city];
    const night = h ? (opts.tier === "budget" ? h.budget : h.mid) : null;
    const hotelPP = night ? stayPP(night) : 0;
    const total = c.price ? c.price + (fl ? fl.p : 0) + hotelPP : null;
    return { fit, leave, fl, night, hotelPP, total };
  }
  function cruiseCard(c) {
    const k = cruiseCalc(c);
    const tint = c.itinerary.includes("Alaska") ? ["#16425b", "#5b8fa8"] : ["#0b4f6c", "#21a0a0"];
    const media = c.photo ? `<img src="${esc(c.photo.thumb)}" alt="${esc(c.photo.alt || c.ship)}" loading="lazy" decoding="async" style="background:${esc(c.photo.color)}">`
      : `<div class="fallback wave" style="background:linear-gradient(135deg,${tint[0]},${tint[1]})">🛳️</div>`;
    const when = c.date ? `${fmtDay(c.date)} → ${fmtDay(addDays(c.date, c.nights))}`
      : `Sails ${fmtDate(c.from)} – ${fmtDate(c.to)}${k.fit ? ` · <b>look for one leaving ${fmtDate(k.fit.lo)}${k.fit.hi !== k.fit.lo ? `–${fmtDate(k.fit.hi)}` : ""}</b>` : ""}`;
    const rows = [
      `<li><span>🛳️ Cruise</span><b>${c.price ? `from ${money(c.price)}` : "check price"}</b></li>`,
      k.fl ? `<li><span>✈️ Flight ${esc(k.fl.o)} → ${esc(c.port_city)}${k.fl.exact ? ` in ${monthName(k.fl.month)}` : ` (${monthName(k.fl.month)} price)`}</span><b>~${money(k.fl.p)}</b></li>`
        : `<li><span>✈️ Flight to ${esc(c.airport_city)}</span><b>check</b></li>`,
      k.night ? `<li><span>🏨 Hotel the night before${party > 1 ? ", shared" : ""}</span><b>~${money(k.hotelPP)}</b></li>` : "",
    ].join("");
    const flyOut = c.date ? addDays(c.date, -1) : (k.fit ? addDays(k.fit.lo, -1) : "");
    const flyBack = c.date ? addDays(c.date, c.nights) : (k.fit ? addDays(k.fit.lo, c.nights) : "");
    const gf = `https://www.google.com/travel/flights?q=${encodeURIComponent(`Flights from MSP to ${c.airport_city}${flyOut ? ` on ${flyOut} through ${flyBack}` : ""}`)}&curr=USD&hl=en&gl=us`;
    const rc = c.rc_url || `https://www.royalcaribbean.com/cruise-ships/${shipSlug(c.ship)}`;
    return `<article class="card cruise">
      <div class="card-media">${media}
        <div class="tl">${k.fit ? `<span class="badge brk">🎒 ${esc(k.fit.brk.name)}</span>` : ""}${c.confirmed ? "" : `<span class="badge" title="Seen only in a summary of a long listing page">Unconfirmed</span>`}</div>
        <div class="overlay"><div><div class="city">${esc(c.ship.replace(" of the Seas", ""))}<small> of the Seas</small></div><div class="country">${c.nights} nights · from ${esc(c.port)}</div></div>
          <div class="price">${k.total ? `<strong>${money(k.total)}</strong><span>whole trip /person</span>` : c.price ? `<strong>${money(c.price)}</strong><span>cruise from</span>` : `<strong class="sm">See price</strong>`}</div></div>
      </div>
      <div class="card-body">
        <div class="route">${esc(c.itinerary)}</div>
        <div class="dates">${when}</div>
        ${c.note ? `<div class="age">${esc(c.note)}</div>` : ""}
        <ul class="breakdown">${rows}${k.total ? `<li class="sum"><span>≈ Whole trip per person</span><b>${money(k.total)}</b></li>` : ""}</ul>
        <div class="card-foot">
          <a class="btn soft" href="${esc(safeUrl(gf))}" target="_blank" rel="noopener">Flights ↗</a>
          <a class="btn" href="${esc(safeUrl(rc))}" target="_blank" rel="noopener">See on Royal Caribbean ↗</a></div>
        <div class="photo-credit">Price from <a href="${esc(safeUrl(c.source_url))}" target="_blank" rel="noopener">${esc(c.source)}</a>${CRUISES.checked ? `, checked ${esc(fmtDate(CRUISES.checked))}` : ""}${c.photo ? ` · ${credit(c)}` : ""}</div>
      </div></article>`;
  }
  const C_VIEWS = [
    { id: "fits", label: "🎒 Fits my breaks", test: (c) => !!cruiseFit(c) },
    { id: "carib", label: "Caribbean & Bahamas", test: (c) => !c.itinerary.includes("Alaska") },
    { id: "alaska", label: "Alaska", test: (c) => c.itinerary.includes("Alaska") },
    { id: "all", label: "All sailings", test: () => true },
  ];
  function renderCruises() {
    if (!CRUISES) return;
    const all = CRUISES.sailings || [];
    const v = C_VIEWS.find((x) => x.id === cState.view) || C_VIEWS[0];
    $("#c-filters").innerHTML = C_VIEWS.map((x) => `<button type="button" class="chip" data-cv="${x.id}" aria-pressed="${x.id === v.id}">${x.label} <small>${all.filter(x.test).length}</small></button>`).join("");
    const list = all.filter(v.test).sort((a, b) => (!!cruiseFit(b) - !!cruiseFit(a)) || ((cruiseCalc(a).total ?? 9e9) - (cruiseCalc(b).total ?? 9e9)));
    $("#cruise-grid").scrollLeft = 0;
    $("#cruise-grid").innerHTML = list.length ? list.map(cruiseCard).join("")
      : `<div class="empty">No sailings here fit your breaks yet. Tap <b>All sailings</b>, or change your breaks in Settings ⚙︎.</div>`;
    $("#cruise-meta").textContent = `${all.length} sailings, checked by hand ${CRUISES.checked ? "on " + fmtDateY(CRUISES.checked) : ""}. Flights and hotels update with every site update. Prices change daily.`;
  }
  $("#c-filters").addEventListener("click", (e) => { const b = e.target.closest("[data-cv]"); if (!b) return; cState.view = b.dataset.cv; renderCruises(); });
  fetch("data/cruises.json", { cache: "no-cache" }).then((r) => r.ok ? r.json() : null).then((d) => { if (d) { CRUISES = d; renderCruises(); } else $("#cruise-grid").innerHTML = `<div class="empty">Cruises will show after the next update.</div>`; })
    .catch(() => { $("#cruise-grid").innerHTML = `<div class="empty">Couldn't load cruises. Try reloading.</div>`; });

  // ---- section tabs: highlight the one in view ----
  if ("IntersectionObserver" in window) {
    const tabs = [...document.querySelectorAll(".tabs a")];
    const io = new IntersectionObserver((ents) => ents.forEach((en) => {
      if (en.isIntersecting) tabs.forEach((t) => t.classList.toggle("on", t.dataset.tab === en.target.id));
    }), { rootMargin: "-45% 0px -50% 0px" });
    tabs.forEach((t) => { const el = document.getElementById(t.dataset.tab); if (el) io.observe(el); });
  }

  // ---- settings ----
  function applyOpts(rerender = true) {
    store.set("opts", opts);
    $("#opt-hotel").checked = opts.hotel;
    document.querySelectorAll('input[name="tier"]').forEach((r) => { r.checked = r.value === opts.tier; });
    $("#opt-tier-set").disabled = !opts.hotel;
    const chip = $("#f-hotel"); if (chip) chip.setAttribute("aria-pressed", String(opts.hotel));
    $(".range span").firstChild.textContent = opts.hotel ? "Max flight + hotel " : "Max price ";
    if (rerender && DATA) { renderHero(DATA.deals); update(false); renderCruises(); if (openKey) openDetail(openKey); }
  }
  function renderBreaks() {
    document.querySelectorAll('input[name="season"]').forEach((r) => { r.checked = r.value === breakOpts.season; });
    $("#breaks-list").innerHTML = breaks.map((b, i) => `<div class="break-row${b.on ? "" : " off"}" data-i="${i}">
        <label class="break-on"><input type="checkbox" data-f="on" ${b.on ? "checked" : ""} aria-label="Use ${esc(b.name)}"></label>
        <div class="break-fields">
          <input type="text" data-f="name" value="${esc(b.name)}" aria-label="Break name" maxlength="40">
          <div class="break-dates"><input type="date" data-f="start" value="${esc(b.start)}" aria-label="${esc(b.name)} starts"><span>to</span><input type="date" data-f="end" value="${esc(b.end)}" aria-label="${esc(b.name)} ends"></div>
          ${b.note ? `<small>${esc(b.note)}</small>` : ""}
        </div>
        <button type="button" class="link-btn" data-del="${i}" aria-label="Remove ${esc(b.name)}">✕</button></div>`).join("");
  }
  function breaksChanged() { saveBreaks(); renderCruises(); if (DATA) { renderHero(DATA.deals); update(false); } }
  $("#breaks-list").addEventListener("change", (e) => {
    const row = e.target.closest("[data-i]"); const f = e.target.dataset.f; if (!row || !f) return;
    const b = breaks[+row.dataset.i];
    b[f] = f === "on" ? e.target.checked : e.target.value.trim();
    if (f !== "name") b.note = "";
    row.classList.toggle("off", !b.on);
    breaksChanged();
  });
  $("#breaks-list").addEventListener("click", (e) => {
    const del = e.target.closest("[data-del]"); if (!del) return;
    breaks.splice(+del.dataset.del, 1); renderBreaks(); breaksChanged();
  });
  $("#break-add").addEventListener("click", () => {
    breaks.push({ id: "b" + Date.now(), name: "My break", start: "", end: "", on: true }); renderBreaks();
    const rows = document.querySelectorAll(".break-row"); rows[rows.length - 1].querySelector('[data-f="name"]').select();
  });
  $("#break-reset").addEventListener("click", () => { breaks = WSU_BREAKS(); renderBreaks(); breaksChanged(); toast("Breaks reset to Winona State's 2026–27 calendar"); });
  document.querySelectorAll('input[name="season"]').forEach((r) => r.addEventListener("change", () => {
    breakOpts.season = r.value;
    const s = breaks.find((b) => b.id === "season");
    if (s) s.start = addDays(SEASON_END[breakOpts.season], 1);
    renderBreaks(); breaksChanged();
  }));
  renderBreaks();
  $("#open-settings").addEventListener("click", () => $("#settings").showModal());
  $("#settings").addEventListener("click", (e) => { if (e.target === e.currentTarget) $("#settings").close(); });
  $("#opt-hotel").addEventListener("change", (e) => { opts.hotel = e.target.checked; applyOpts(); });
  document.querySelectorAll('input[name="tier"]').forEach((r) => r.addEventListener("change", () => { opts.tier = r.value; applyOpts(); }));

  $("#more").addEventListener("click", () => { shown += PAGE; update(false); });

  // Offline cache + "Add to Home Screen" app mode (see sw.js)
  if ("serviceWorker" in navigator && location.protocol !== "file:") {
    window.addEventListener("load", () => navigator.serviceWorker.register("sw.js").catch(() => {}));
  }

  fetch("data/deals.json", { cache: "no-cache" })
    .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then((data) => {
      DATA = data;
      renderStatus(); buildFilters(); bindParty(); applyOpts(false); renderHero(DATA.deals); update();
      toTop();
      const shared = new URLSearchParams(location.search).get("trip");
      if (shared) { if (byKey(shared)) openDetail(shared); else toast("That trip isn't listed any more. Fares change fast. Here's what's cheap now."); }
      else if (navigator.onLine === false) toast(`You're offline. Showing deals from the update ${ago(DATA.meta.generated_at)}.`);
    })
    .catch((e) => {
      $("#hero").innerHTML = `<div class="hero-skeleton">Couldn't load deals (${esc(e.message)}). Try reloading.</div>`;
    });
})();
