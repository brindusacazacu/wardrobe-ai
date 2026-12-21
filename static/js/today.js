import { api, apiWeather, esc, h, nav, registerSW, toast } from "./common.js";
import { outfitCard } from "./outfit-card.js";

nav("today");
registerSW();

const $ = (id) => document.getElementById(id);
const iso = (d) => d.toLocaleDateString("sv-SE"); // local YYYY-MM-DD
const addDays = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return iso(d); };
const today = iso(new Date());
const PLAN_AHEAD = 15; // the forecast covers today + 15 days (same limit as the server)
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
};

const PRESETS = [
  ["Office", "09:00-17:00"], ["Meeting", "10:00-11:00"], ["Errands", "12:00-14:00"],
  ["Walk", "18:00-19:00"], ["Gym", "18:00-19:30"], ["Dinner out", "20:00-22:00"],
];

let loc = store.get("loc", null); // {lat, lon, label} or {city}
let day = today; // the day being planned (YYYY-MM-DD)
let slots = [];
let anchor = null; // the wardrobe piece every outfit must contain: {id, ...item}
const anchorId = new URLSearchParams(location.search).get("item");

// itinerary and outfits are kept per day; outfits built around a piece are kept apart from the day's own
const outfitsKey = () => "outfits:" + day + (anchor ? ":" + anchor.id : "");
const tipKey = () => "tip:" + day + (anchor ? ":" + anchor.id : "");
const pickKey = () => "pick:" + day; // the outfit picked for that day, whichever list it came from

// ---------- which day ----------
const dateOf = (d) => new Date(d + "T12:00:00"); // noon: safe from DST edges
const isToday = () => day === today;
function dayName(d, style = "long") {
  if (d === today) return "Today";
  if (d === addDays(1)) return "Tomorrow";
  return dateOf(d).toLocaleDateString("en-GB", { weekday: style, ...(style === "short" ? { day: "numeric" } : {}) });
}

function setDay(d) {
  if (!d || d < today || d > addDays(PLAN_AHEAD)) {
    $("pick").value = day;
    return toast(`Pick a day from today to ${PLAN_AHEAD} days ahead`, true);
  }
  day = d;
  $("title").textContent = dayName(d);
  document.title = "Dulap · " + dayName(d);
  $("date").textContent = dateOf(d).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
  $("dayHead").textContent = isToday() ? "Your day" : `Your plans for ${dayName(d)}`;
  const off = [0, 1].find((n) => addDays(n) === d);
  $("days").querySelectorAll("[data-off]").forEach((b) => b.classList.toggle("on", Number(b.dataset.off) === off));
  $("pickChip").classList.toggle("on", off === undefined);
  $("pickLabel").textContent = off === undefined
    ? dateOf(d).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" }) : "Another day";
  $("pick").value = d;
  slots = store.get("slots:" + d, null) ?? [];
  renderSlots();
  showSaved();
  loadWeather();
}

$("pick").min = today;
$("pick").max = addDays(PLAN_AHEAD);
$("days").querySelectorAll("[data-off]").forEach((b) => b.addEventListener("click", () => setDay(addDays(Number(b.dataset.off)))));
$("pick").addEventListener("change", () => setDay($("pick").value || today));
$("pick").addEventListener("click", () => { try { $("pick").showPicker(); } catch {} }); // desktop browsers

// ---------- the chosen piece ----------
async function loadAnchor() {
  if (!anchorId) return;
  try {
    const items = await api("/api/items");
    anchor = items.find((i) => i.id === anchorId) || null;
  } catch (e) { return toast(e.message, true); }
  if (!anchor) { clearAnchor(); return toast("This item is no longer in your wardrobe", true); }
  $("anchorImg").src = anchor.cutout_url;
  $("anchorName").textContent = [anchor.color, anchor.subcategory || anchor.category].filter(Boolean).join(" ");
  $("anchor").classList.remove("hidden");
  $("gen").innerHTML = GEN_LABEL();
  if (!anchor.is_clean) toast("This piece is in the laundry. Mark it as washed in your wardrobe first.", true);
  showSaved();
}

function clearAnchor() {
  anchor = null;
  $("anchor").classList.add("hidden");
  history.replaceState(null, "", location.pathname);
  $("gen").innerHTML = GEN_LABEL();
  showSaved();
}
$("anchorClear").addEventListener("click", clearAnchor);

const GEN_LABEL = () => (anchor ? "✨ Outfits with this piece" : "✨ Suggest outfits");

// ---------- location + weather ----------
function locBody() {
  if (!loc) return null;
  return loc.lat != null ? { lat: loc.lat, lon: loc.lon } : { city: loc.city };
}

async function loadWeather() {
  const where = locBody();
  if (!where) return;
  const box = $("wx"), forDay = day;
  box.classList.remove("hidden");
  box.innerHTML = `<div class="row"><div class="spinner"></div><span class="muted">Loading weather…</span></div>`;
  try {
    const w = await apiWeather("/api/weather", { ...where, ...(isToday() ? {} : { day }) });
    if (forDay !== day) return; // the user picked another day meanwhile
    if (loc.city) { loc = { lat: w.lat, lon: w.lon, label: w.label }; store.set("loc", loc); }
    renderWeather(w);
  } catch (e) {
    if (forDay === day) box.innerHTML = `<p class="muted">${esc(e.message)}</p>`;
  }
}

// After the first look-up only the coordinates are sent, so the server can't name the place: use the name
// saved with them (the city found, or "My location" for GPS).
const placeName = (w) => (loc?.label && loc.lat === w.lat && loc.lon === w.lon ? loc.label : w.label);

function renderWeather(w) {
  const s = w.summary || {};
  // today: the weather now; another day: its warmest moment and the usual sky
  const nowH = isToday() ? new Date().getHours() : -1;
  const cur = nowH >= 0 ? (w.hours.find((r) => r.hour >= nowH) || w.hours[0] || {}) : {};
  $("wx").innerHTML = `
    <div class="wx-head">
      <span class="wx-temp">${Math.round(cur.temp ?? s.temp_max)}°</span>
      <span>${esc(cur.desc || s.conditions || "")}</span>
      <span class="muted small">· ${esc(placeName(w))} · ${Math.round(s.temp_min)}° / ${Math.round(s.temp_max)}°${s.precip_prob_max >= 30 ? ` · rain ${s.precip_prob_max}%` : ""}</span>
    </div>
    <div class="hours">${w.hours.map((r) => `
      <div class="hour"><span class="muted">${r.hour}:00</span><b>${Math.round(r.temp)}°</b>
      <span class="${r.precip_prob >= 40 ? "rain" : "muted"}">${r.precip_prob >= 20 ? r.precip_prob + "%" : "·"}</span></div>`).join("")}
    </div>`;
}

$("gps").addEventListener("click", () => {
  if (!navigator.geolocation) return toast("Location is not available on this device", true);
  $("gps").disabled = true;
  navigator.geolocation.getCurrentPosition(
    (p) => {
      $("gps").disabled = false;
      loc = { lat: +p.coords.latitude.toFixed(4), lon: +p.coords.longitude.toFixed(4), label: "My location" };
      store.set("loc", loc);
      loadWeather();
    },
    (err) => { $("gps").disabled = false; toast("Could not get location: " + err.message, true); },
    { enableHighAccuracy: false, timeout: 10000, maximumAge: 30 * 60 * 1000 },
  );
});

$("cityForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const c = $("city").value.trim();
  if (!c) return;
  loc = { city: c };
  loadWeather();
});

// ---------- itinerary ----------
// Phone number pads have no ":" or "-", so accept "16.00,20.00", "16 20", "1600-2000"... and tidy to "16:00-20:00".
// Same rules as weather.parse_times on the server. Anything else is left as typed.
function tidyTime(text) {
  const parts = text.trim().split(/\s*(?:-|–|—|,|;|\/|\bto\b|\s)\s*/i).filter(Boolean);
  if (parts.length < 1 || parts.length > 2) return text;
  const out = [];
  for (const p of parts) {
    const m = p.match(/^(\d{1,2})(?:[:.h]?(\d{2}))?$/i);
    if (!m) return text;
    const hh = +m[1], mm = +(m[2] || 0);
    if (hh > 24 || mm > 59 || (hh === 24 && mm)) return text;
    out.push(`${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`);
  }
  return out.join("-");
}

function saveSlots() { store.set("slots:" + day, slots); }

function renderSlots() {
  const box = $("slots");
  box.innerHTML = "";
  if (!slots.length) box.append(h(`<p class="muted small" style="margin:0 0 8px">Add what you're doing ${isToday() ? "today" : day === addDays(1) ? "tomorrow" : "on " + dayName(day)}. Tap a suggestion or + Add.</p>`));
  slots.forEach((s, i) => {
    const row = h(`<div class="slot">
      <input value="${esc(s.time)}" placeholder="09:00-17:00" inputmode="numeric" aria-label="Time">
      <input value="${esc(s.activity)}" placeholder="office, park, dinner…" aria-label="Activity">
      <button class="icon-btn" aria-label="Remove">×</button></div>`);
    const [t, a, x] = row.children;
    t.addEventListener("input", () => { s.time = t.value; saveSlots(); });
    t.addEventListener("change", () => { t.value = s.time = tidyTime(t.value); saveSlots(); });
    a.addEventListener("input", () => { s.activity = a.value; saveSlots(); });
    x.addEventListener("click", () => { slots.splice(i, 1); saveSlots(); renderSlots(); });
    box.append(row);
  });
}

function renderPresets() {
  const box = $("presets");
  PRESETS.forEach(([name, time]) => {
    const b = h(`<button class="chip" type="button">+ ${name}</button>`);
    b.addEventListener("click", () => { slots.push({ time, activity: name.toLowerCase() }); saveSlots(); renderSlots(); });
    box.append(b);
  });
  const add = h(`<button class="chip" type="button">+ Add</button>`);
  add.addEventListener("click", () => { slots.push({ time: "", activity: "" }); saveSlots(); renderSlots(); });
  box.append(add);
}

// ---------- outfits ----------
async function generate() {
  if (!loc) return toast("Set your location first (GPS or city)", true);
  const forDay = day, key = outfitsKey(), tKey = tipKey();
  const btns = [$("gen"), $("regen")];
  btns.forEach((b) => (b.disabled = true));
  $("gen").innerHTML = `<div class="spinner"></div> Thinking…`;
  try {
    const body = {
      ...locBody(),
      slots: slots.filter((s) => s.time || s.activity),
      note: $("note").value.trim(),
      ...(isToday() ? {} : { day }),
      ...(anchor ? { anchor_item_id: anchor.id } : {}),
    };
    const res = await apiWeather("/api/outfits/generate", body);
    store.set(key, res.outfits);
    store.set(tKey, res.tip);
    if (forDay !== day || key !== outfitsKey()) return toast(`Outfits for ${dayName(forDay)} are ready`);
    renderWeather(res.weather);
    renderOutfits(res.outfits);
    $("results").scrollIntoView({ behavior: "smooth" });
  } catch (e) {
    toast(e.message, true);
  } finally {
    btns.forEach((b) => (b.disabled = false));
    $("gen").innerHTML = GEN_LABEL();
  }
}

function renderOutfits(outfits) {
  $("results").classList.remove("hidden");
  const tip = store.get(tipKey(), null);
  $("tip").textContent = tip ? "🧥 " + tip : "";
  $("tip").classList.toggle("hidden", !tip);
  const cards = $("cards");
  cards.innerHTML = "";
  const key = outfitsKey(), pKey = pickKey(), when = dayName(day, "short");
  const pick = store.get(pKey, null);
  // the picked outfit comes first, even after Regenerate or when it was found with a chosen piece
  const list = pick ? [pick, ...outfits.filter((o) => o.id !== pick.id)] : outfits;
  const save = () => {
    store.set(key, outfits);
    if (pick) store.set(pKey, list[0]); // e.g. it was worn
  };
  list.forEach((o) => {
    const opts = { kicker: o.id === pick?.id ? "⭐ Your pick" : "", onChange: save, editable: true };
    if (!isToday()) {
      opts.pick = {
        picked: o.id === pick?.id, label: `📌 Pick for ${when}`, pickedLabel: `✓ Picked for ${when}`,
        onToggle: () => {
          const on = store.get(pKey, null)?.id !== o.id;
          store.set(pKey, on ? o : null);
          toast(on ? `“${o.name}” is your outfit for ${when.replace(/^Tomorrow$/, "tomorrow")}` : "Pick removed");
          renderOutfits(outfits); // move it first and mark it
          return on;
        },
      };
    }
    cards.append(outfitCard(o, opts));
  });
  cards.scrollLeft = 0;

  const dots = $("dots");
  dots.innerHTML = list.map((_, i) => `<span class="${i === 0 ? "on" : ""}"></span>`).join("");
  cards.onscroll = () => {
    const idx = Math.round(cards.scrollLeft / (cards.firstElementChild?.offsetWidth + 12 || 1));
    [...dots.children].forEach((d, i) => d.classList.toggle("on", i === idx));
  };
}

$("gen").addEventListener("click", generate);
$("regen").addEventListener("click", generate);

function showSaved() {
  const saved = store.get(outfitsKey(), null) ?? [];
  if (saved.length || store.get(pickKey(), null)) renderOutfits(saved);
  else $("results").classList.add("hidden");
}

renderPresets();
setDay(today);
loadAnchor();
