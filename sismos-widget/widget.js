// Quakes in Mexico: EMSC (relays SSN/UNAM), USGS as backup.
// Shown: only quakes of M5.0 or more in Mexico and its coasts. Distance is from Mexico City.
const LAT = 19.43, LON = -99.13, MIN_MAG = 5;
const EMSC = "https://www.seismicportal.eu/fdsnws/event/1/query?format=json&minlat=14&maxlat=33&minlon=-119&maxlon=-86&minmag=5&limit=50&orderby=time";
const USGS = "https://earthquake.usgs.gov/fdsnws/event/1/query?format=geojson&minlatitude=14&maxlatitude=33&minlongitude=-119&maxlongitude=-86&minmagnitude=5&limit=50&orderby=time";
// The box also holds parts of the US and Central America: keep only regions that name Mexico or its waters.
const inMexico = s => /mexico|gulf of california|revilla gigedo/i.test(String(s || ""));
const FULL = { maxWidth: "infinity", maxHeight: "infinity" };
const system = ({ ground = { light: "#FFFFFF", dark: "#1F1F1F" }, well = { light: "#F4F4F4", dark: "#2C2C2C" }, ink = { light: "#1A1A1A", dark: "#EFEFEF" }, gray = { light: "#1A1A1AB3", dark: "#EFEFEFB3" }, accent = ink, muted = { light: "#1A1A1A9E", dark: "#EFEFEF8C" } } = {}) => {
  const t = (s, font, weight, o = {}) => Text(String(s), { font, weight, color: ink, lineLimit: 1, ...o }), pill = (label, color, { icon, font = 15, ...o }) => HStack({ spacing: 6, clip: "capsule", ...o }, icon ? Icon(icon, { font: 17, weight: "semibold", color }) : null, t(label, font, "semibold", { color, padding: { trailing: icon ? 4 : 0 } }));
  return { ground, well, ink, gray, accent, muted, t, second: (s, font = 15, o = {}) => t(s, font, "regular", { color: gray, ...o }),
    round: (icon, label, action, args, o = {}) => Button({ action, args }, Icon(icon, { label, font: 17, color: gray, width: 32, height: 32, ...o })),
    chip: (value, font = 15, o = {}) => t(value, font, "bold", { color: ground, background: accent, cornerRadius: 10, height: 36, padding: { horizontal: 8 }, ...o }),
    root: { containerBackground: { linear: [ground, ground] }, tint: accent, color: ink, lineGap: 3, padding: 4, ...FULL } }; };
const { ground, well, ink, accent, muted, t, second, round, chip, root } = system({ ground: { light: "#0A3323", dark: "#0A3323" }, well: { light: "#11563A", dark: "#11563A" }, ink: { light: "#FFFFFF", dark: "#FFFFFF" }, gray: { light: "#FFFFFFC7", dark: "#FFFFFFC7" }, accent: { light: "#CE1126", dark: "#CE1126" }, muted: { light: "#FFFFFFBF", dark: "#FFFFFFBF" } });   // the Mexican flag, dark: deep green, white, red
const LEFT = { textAlign: "leading", maxWidth: "infinity", frameAlign: "leading" };

const NAMES = { "DISTRITO FEDERAL": "Mexico City", "CIUDAD DE MEXICO": "Mexico City", "ESTADO DE MEXICO": "State of Mexico" };
const region = s => { const r = String(s || "").replace(/,\s*mexico$/i, "").trim(); return NAMES[r.toUpperCase()] || r.toLowerCase().replace(/(^|[\s-])\S/g, c => c.toUpperCase()).replace(/ (Of|De|Del|The) /g, s => s.toLowerCase()) || "Mexico"; };
const kmFrom = (lat, lon) => { const R = Math.PI / 180, a = Math.sin((lat - LAT) * R / 2) ** 2 + Math.cos(LAT * R) * Math.cos(lat * R) * Math.sin((lon - LON) * R / 2) ** 2; return 12742 * Math.asin(Math.sqrt(a)); };
const getJSON = async (url, name) => { const r = await fetch(url); if (!r.ok) throw new Error("HTTP " + r.status + " for " + name + ": " + (await r.text()).slice(0, 200)); return r.json(); };
const fromEmsc = f => { const p = f.properties || {}; return { id: String(f.id || p.unid), mag: +p.mag, at: Date.parse(p.time), place: region(p.flynn_region), km: kmFrom(+p.lat, +p.lon), depth: +p.depth, url: "https://www.seismicportal.eu/eventdetails.html?unid=" + encodeURIComponent(f.id || p.unid) }; };
const fromUsgs = f => { const p = f.properties || {}, c = (f.geometry || {}).coordinates || []; return { id: String(f.id), mag: +p.mag, at: +p.time, place: region(p.place), km: kmFrom(+c[1], +c[0]), depth: +c[2], url: /^https:\/\//.test(p.url || "") ? p.url : "https://earthquake.usgs.gov/earthquakes/eventpage/" + f.id }; };

const mag = q => "M" + (isFinite(q.mag) ? q.mag.toFixed(1) : "?");
const dist = (q, ctx) => { const us = ctx.units && ctx.units.system !== "metric"; const v = us ? q.km / 1.609 : q.km; return Math.round(v) + (us ? " mi" : " km"); };
// from start.js, as they are
const DAY = 86400000;
const dayAt = (year, month, day) => Date.UTC(year, month - 1, day) / DAY;
const FORMATS = new Map(), formatOf = (locale, options) => { const key = locale + JSON.stringify(options); if (!FORMATS.has(key)) FORMATS.set(key, new Intl.DateTimeFormat(locale, options)); return FORMATS.get(key); };
const dayOf = (when, zone) => {
  if (typeof when === "string" && /^\d{4}-\d{2}-\d{2}([T ][\d:.]+)?$/.test(when)) return dayAt(+when.slice(0, 4), +when.slice(5, 7), +when.slice(8, 10));
  if (typeof when === "number" && Math.abs(when) < 1e7) return when;
  const date = new Date(typeof when === "number" && when >= 1e9 && when < 4e9 ? when * 1000 : when ?? NaN), p = {};
  if (isNaN(date)) return NaN;
  for (const { type, value } of formatOf("en-US", { timeZone: zone, year: "numeric", month: "numeric", day: "numeric" }).formatToParts(date)) p[type] = +value;
  return dayAt(p.year, p.month, p.day);
};
const daysUntil = (when, now, zone) => dayOf(when, zone) - dayOf(now, zone);
const sayIn = n => (n === 0 ? "today" : n === 1 ? "tomorrow" : n === -1 ? "yesterday" : n > 0 ? "in " + n + " days" : -n + " days ago");
// Under a day: minutes or hours. Then calendar days, then months and years.
const ago = (when, now, zone) => { const m = Math.max(0, Math.round((now - when) / 60000)); if (m < 1) return "just now"; if (m < 60) return m + " min ago"; const d = -daysUntil(when, now, zone); if (d === 0 || m < 720) { const h = Math.round(m / 60); return h + (h === 1 ? " hour ago" : " hours ago"); } if (d < 60) return sayIn(-d); const mo = Math.round(d / 30.44); if (mo < 24) return mo + " months ago"; return Math.round(d / 365.25) + " years ago"; };
const short = (when, now, zone) => { const m = Math.max(0, Math.round((now - when) / 60000)), d = -daysUntil(when, now, zone); return (m < 60 ? m + "m" : d === 0 || m < 720 ? Math.round(m / 60) + "h" : d < 60 ? d + "d" : d < 730 ? Math.round(d / 30.44) + "mo" : Math.round(d / 365.25) + "y") + " ago"; };
const when = (q, ctx) => new Intl.DateTimeFormat(ctx.locale, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: ctx.timeZone }).format(new Date(q.at));

widget = {
  layout: 2,
  initialState: { quakes: [], loadedAt: 0 },
  refreshMinutes: 15,
  async load(ctx) {
    let list;
    try {
      const e = await getJSON(EMSC, "EMSC");
      list = (e.features || []).filter(f => inMexico((f.properties || {}).flynn_region)).map(fromEmsc).filter(q => q.id && isFinite(q.at));
    } catch (e) {
      const u = await getJSON(USGS, "USGS");
      list = (u.features || []).filter(f => inMexico((f.properties || {}).place)).map(fromUsgs).filter(q => isFinite(q.at));
    }
    if (!Array.isArray(list)) throw new Error("No quakes in the reply");
    ctx.state.quakes = list.filter(q => q.mag >= MIN_MAG).sort((a, b) => b.at - a.at).slice(0, 20);
    ctx.state.loadedAt = ctx.now;
  },
  leftOut: { small: ["refresh"] },
  actions: { async refresh(ctx) { await widget.load(ctx); } },
  render(ctx) {
    const W = ctx.width, H = ctx.height, f = ctx.family, w = W - 40, list = ctx.state.quakes, top = list[0];
    const xl = f === "extraLarge", wide = f === "extraWide", tall = f === "large" || xl || wide;
    const base = { ...root, spacing: 0, align: "leading" }, headed = { ...base, padding: { horizontal: 4, bottom: 4 } };
    if (!top) return VStack(base, Icon("wave-sine", { font: tall ? 40 : 28, style: "bold", color: accent, label: "Seismic wave" }), Spacer(),
      t(ctx.loadError ? "No quake data now" : "Quakes in Mexico", f === "small" ? 17 : 20, "semibold", { lineLimit: 2, ...LEFT }), second(ctx.loadError ? "Retrying soon" : "Loading", 15, { padding: { top: 4 } }));
    // The motif: the magnitude on a tag. The latest quake has the solid one.
    const tag = (q, o = {}) => chip(mag(q), 15, { color: ink, background: q === top ? accent : well, width: 56, padding: 0, monospacedDigit: true, ...o });
    const day = q => new Intl.DateTimeFormat(ctx.locale, { month: "short", day: "numeric", timeZone: ctx.timeZone }).format(new Date(q.at));
    const meta = q => ago(q.at, ctx.now, ctx.timeZone) + " · " + day(q);
    const again = round("arrow-clockwise", "Refresh", "refresh", {}, { frameAlign: "trailing" });
    const title = s => t(s, 17, "semibold", { minScale: 0.8, ...LEFT });
    const row = (q, h, size = 13) => Link(q.url, HStack({ spacing: 12, height: h, maxWidth: "infinity" }, tag(q, { height: 32 }),
      VStack({ align: "leading", spacing: 4, maxWidth: "infinity" }, t(q.place, size, "semibold", LEFT), second(meta(q), size, LEFT))));
    if (f === "small") { const h = H - 68;
      return VStack(headed, List({ id: "quakes", spacing: 0 }, Header({ height: 32 }, t("Quakes", 15, "semibold", LEFT)), list.map(q =>
        VStack({ align: "leading", spacing: 4, height: h, maxWidth: "infinity" }, HStack({ spacing: 8, height: 32 }, Link(q.url, tag(q, { height: 32, width: 52 })), second(short(q.at, ctx.now, ctx.timeZone), 13, LEFT)),
          Spacer({ minLength: 0 }), t(q.place, 15, "semibold", { lineLimit: 2, ...LEFT }))))); }
    if (f === "medium") return ZStack({ ...headed, align: "topTrailing" }, List({ id: "quakes", spacing: 0 },
      Header({ height: 32, padding: { trailing: 32 } }, t("M5+ quakes in Mexico", 15, "semibold", { minScale: 0.8, ...LEFT })), list.map(q => row(q, (H - 68) / 2))), again);
    // Tall families: the latest quake as the hero, then the earlier ones.
    const detail = xl || wide;
    const lead = Link(top.url, VStack({ align: "leading", spacing: 2, maxWidth: "infinity" },
      second("Latest M5+ quake in Mexico", 15, LEFT),
      HStack({ spacing: 16, height: 44 }, t(mag(top), 34, "bold", { color: ink, accentable: true, contentTransition: "numericText", fixedSize: true }),
        VStack({ align: "leading", spacing: 6, maxWidth: "infinity" }, t(top.place, 17, "semibold", { minScale: 0.8, ...LEFT }), second(ago(top.at, ctx.now, ctx.timeZone) + " · " + when(top, ctx), 15, { minScale: 0.8, ...LEFT }))),
      detail ? second(dist(top, ctx) + " from CDMX" + (isFinite(top.depth) ? " · " + dist({ km: Math.abs(top.depth) }, ctx) + " deep" : ""), 15, { color: muted, padding: { top: 4 }, ...LEFT }) : null));
    const leadH = 18 + 2 + 44 + (detail ? 24 : 0);
    // A new block: magnitudes of the recent quakes, oldest at the left, the latest in the accent.
    const bars = (bw, bh) => { const recent = list.slice(0, 12).reverse(), n = recent.length, gap = 6, cw = (bw - gap * (n - 1)) / n;
      return VStack({ align: "leading", spacing: 6 }, second("Last " + n + " quakes by magnitude", 13, LEFT),
        HStack({ align: "bottom", spacing: gap, height: bh, label: "Magnitudes of the last " + n + " quakes" }, recent.map(q =>
          Capsule({ fill: q === top ? accent : { color: "#FFFFFF", opacity: 0.35 }, width: cw, height: Math.max(cw, Math.min(1, Math.max(0, (q.mag - 4.5) / 3)) * bh), accentable: q === top })))); };
    const more = (h, n) => ZStack({ align: "topTrailing" }, List({ id: "quakes", spacing: 0 }, Header({ height: 32, padding: { trailing: 32 } }, title("Earlier")),
      list.slice(1).map(q => row(q, Math.floor(h / n)))), again);
    if (wide) { const cw = (W - 40 - 32) / 2;
      return HStack({ ...base, align: "top", spacing: 32, padding: { horizontal: 4, top: 4 } },
        VStack({ align: "leading", spacing: 16, width: cw, maxHeight: "infinity" }, lead, Spacer({ minLength: 0 }), bars(cw, 80)),
        VStack({ width: cw, maxHeight: "infinity" }, more(H - 76, 5))); }
    const barsH = xl ? 80 + 22 + 16 : 0, rest = H - 40 - leadH - 16 - barsH - 32 - 4, n = Math.max(1, Math.floor(rest / 48));
    return VStack({ ...base, spacing: 16, padding: { horizontal: 4, top: 4 } }, lead, xl ? bars(w, 80) : null, more(rest, n));
  },
  lockScreen: {
    circular: ctx => { const q = ctx.state.quakes[0]; return VStack({ spacing: 0 }, Text("Quake", { font: 13, color: "secondary" }), Text(q ? mag(q) : "–", { font: 20, weight: "bold", lineLimit: 1, minScale: 0.6 })); },
    rectangular: ctx => { const q = ctx.state.quakes[0];
      return VStack({ align: "leading", spacing: 0, maxWidth: "infinity", frameAlign: "leading" }, Text(q ? "Quake " + mag(q) : "Quakes in Mexico", { font: 15, weight: "semibold", lineLimit: 1 }),
        Text(q ? q.place : "Loading", { font: 15, lineLimit: 1, minScale: 0.6 }), q ? Text(ago(q.at, ctx.now, ctx.timeZone), { font: 15, color: "secondary", lineLimit: 1, minScale: 0.6 }) : null); },
    inline: ctx => { const q = ctx.state.quakes[0]; return Text(q ? "Quake " + mag(q) + " " + ago(q.at, ctx.now, ctx.timeZone).replace(" ago", "") : "Quakes in Mexico", { lineLimit: 1 }); },
  },
  extraWide: ctx => widget.render(ctx),
};
