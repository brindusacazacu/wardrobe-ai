import { api, esc, h, nav, registerSW, toast } from "./common.js";
import { outfitCard } from "./outfit-card.js";

nav("today");
registerSW();

const $ = (id) => document.getElementById(id);
const today = new Date().toLocaleDateString("sv-SE"); // local YYYY-MM-DD
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
};

const PRESETS = [
  ["Office", "09:00-17:00"], ["Meeting", "10:00-11:00"], ["Errands", "12:00-14:00"],
  ["Walk", "18:00-19:00"], ["Gym", "18:00-19:30"], ["Dinner out", "20:00-22:00"],
];

let loc = store.get("loc", null); // {lat, lon, label} or {city}
let slots = store.get("slots:" + today, null) ?? [];

$("date").textContent = new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });

// ---------- location + weather ----------
function locQuery() {
  if (!loc) return null;
  return loc.lat != null ? `lat=${loc.lat}&lon=${loc.lon}` : `city=${encodeURIComponent(loc.city)}`;
}

async function loadWeather() {
  const q = locQuery();
  if (!q) return;
  const box = $("wx");
  box.classList.remove("hidden");
  box.innerHTML = `<div class="row"><div class="spinner"></div><span class="muted">Loading weather…</span></div>`;
  try {
    const w = await api("/api/weather?" + q);
    if (loc.city) { loc = { lat: w.lat, lon: w.lon, label: w.label }; store.set("loc", loc); }
    renderWeather(w);
  } catch (e) {
    box.innerHTML = `<p class="muted">${esc(e.message)}</p>`;
  }
}

function renderWeather(w) {
  const s = w.summary || {};
  const nowH = new Date().getHours();
  const cur = w.hours.find((r) => r.hour >= nowH) || w.hours[0] || {};
  $("wx").innerHTML = `
    <div class="wx-head">
      <span class="wx-temp">${Math.round(cur.temp ?? s.temp_max)}°</span>
      <span>${esc(cur.desc || s.conditions || "")}</span>
      <span class="muted small">· ${esc(w.label)} · ${Math.round(s.temp_min)}° / ${Math.round(s.temp_max)}°${s.precip_prob_max >= 30 ? ` · rain ${s.precip_prob_max}%` : ""}</span>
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

function saveSlots() { store.set("slots:" + today, slots); }

function renderSlots() {
  const box = $("slots");
  box.innerHTML = "";
  if (!slots.length) box.append(h(`<p class="muted small" style="margin:0 0 8px">Add what you're doing today. Tap a suggestion or + Add.</p>`));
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
  const btns = [$("gen"), $("regen")];
  btns.forEach((b) => (b.disabled = true));
  $("gen").innerHTML = `<div class="spinner"></div> Thinking…`;
  try {
    const body = {
      ...(loc.lat != null ? { lat: loc.lat, lon: loc.lon } : { city: loc.city }),
      slots: slots.filter((s) => s.time || s.activity),
      note: $("note").value.trim(),
    };
    const res = await api("/api/outfits/generate", { json: body });
    renderWeather(res.weather);
    store.set("outfits:" + today, res.outfits);
    store.set("tip:" + today, res.tip);
    renderOutfits(res.outfits);
    $("results").scrollIntoView({ behavior: "smooth" });
  } catch (e) {
    toast(e.message, true);
  } finally {
    btns.forEach((b) => (b.disabled = false));
    $("gen").innerHTML = "✨ Suggest outfits";
  }
}

function renderOutfits(outfits) {
  $("results").classList.remove("hidden");
  const tip = store.get("tip:" + today, null);
  $("tip").textContent = tip ? "🧥 " + tip : "";
  $("tip").classList.toggle("hidden", !tip);
  const cards = $("cards");
  cards.innerHTML = "";
  outfits.forEach((o) => cards.append(outfitCard(o, { onChange: () => store.set("outfits:" + today, outfits) })));

  const dots = $("dots");
  dots.innerHTML = outfits.map((_, i) => `<span class="${i === 0 ? "on" : ""}"></span>`).join("");
  cards.onscroll = () => {
    const idx = Math.round(cards.scrollLeft / (cards.firstElementChild?.offsetWidth + 12 || 1));
    [...dots.children].forEach((d, i) => d.classList.toggle("on", i === idx));
  };
}

$("gen").addEventListener("click", generate);
$("regen").addEventListener("click", generate);

renderPresets();
renderSlots();
if (loc) loadWeather();
const saved = store.get("outfits:" + today, null);
if (saved?.length) renderOutfits(saved);
